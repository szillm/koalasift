<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Map view (off by default). Switching it on shows a clear notice first: the map images come
  // from the internet (via KoalaSift's tile proxy, own User-Agent, cache); the photos and their
  // positions never leave the server. Leaflet is served by KoalaSift (no CDN). Clusters, a click
  // shows a preview, a drawn rectangle selects pictures for review or an album.
  import { onDestroy } from 'svelte'
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api, thumbUrl } from '../lib/api.js'
  import { app, confirmDialog, toast } from '../lib/state.svelte.js'
  import { num, tsToDateTime } from '../lib/format.js'
  import { go } from '../lib/router.svelte.js'
  import { dragIds } from '../lib/albums.svelte.js'
  import { media } from '../lib/media.svelte.js'
  import Icon from '../components/Icon.svelte'
  import AlbumPanel from '../components/AlbumPanel.svelte'
  import MediaFilter from '../components/MediaFilter.svelte'

  let cfg = $state(null)
  let provider = $state('osm')
  let tileUrl = $state('')
  let year = $state('')
  let kept = $state(false)
  let pts = $state(null)
  let el = $state()
  let loadingTiles = $state(0)
  let lastNet = $state(0)
  let boxMode = $state(false)
  let bbox = $state(null)
  const picked = new SvelteSet()
  let L = null, map = null, cluster = null, rect = null

  async function loadCfg() {
    cfg = await api.get('/api/map')
    provider = cfg.provider; tileUrl = cfg.tile_url
  }
  loadCfg().catch((e) => toast(e.message, { kind: 'error' }))

  const providerName = $derived(provider === 'custom' ? (tileUrl.replace(/^https?:\/\/([^/]+).*$/, '$1') || t('map.custom')) : 'OpenStreetMap')
  async function enable() {
    const ok = await confirmDialog(t('map.notice_title'), t('map.notice', { provider: providerName }), { okLabel: t('map.enable') })
    if (!ok) return
    try {
      cfg = await api.put('/api/map', { provider, tile_url: tileUrl, on: true, ack: true })
      if (app.me) app.me.map_on = true
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function disable() {
    cfg = await api.put('/api/map', { on: false })
    if (app.me) app.me.map_on = false
    destroy()
  }
  async function saveProvider() {
    try { cfg = await api.put('/api/map', { provider, tile_url: tileUrl }); toast(t('common.saved'), { kind: 'success' }); if (map) { destroy(); setup() } } catch (e) { toast(e.message, { kind: 'error' }) }
  }

  // stop running animations first: removing the map during a zoom animation throws inside Leaflet
  function destroy() { if (map) { try { map.stop(); map.off(); map.remove() } catch { /* already gone */ } map = null; cluster = null; rect = null; fitted = false } }
  onDestroy(destroy)

  let setting = false, fitted = false
  async function setup() {
    if (!el || map || setting) return
    setting = true
    try {
    L = (await import('leaflet')).default
    window.L = L
    await import('leaflet.markercluster')
    await import('leaflet/dist/leaflet.css')
    await import('leaflet.markercluster/dist/MarkerCluster.css')
    await import('leaflet.markercluster/dist/MarkerCluster.Default.css')
    if (!el || !el.isConnected || map || !cfg?.on) return     // page left while loading
    map = L.map(el, { zoomControl: true, worldCopyJump: true, boxZoom: false }).setView([50, 10], 4)
    const layer = L.tileLayer('/api/map/tile/{z}/{x}/{y}.png', { maxZoom: 19, attribution: cfg.attribution })
    layer.on('tileloadstart', () => { loadingTiles++ })
    layer.on('tileload tileerror', () => { loadingTiles = Math.max(0, loadingTiles - 1); lastNet = Date.now() })
    layer.addTo(map)
    cluster = L.markerClusterGroup({ showCoverageOnHover: false, maxClusterRadius: 50, animate: false })
    map.addLayer(cluster)
    map.on('mousedown', boxStart)
    draw()
    } finally { setting = false }
  }
  $effect(() => { if (cfg?.on && el && !map) setup() })
  $effect(() => {
    app.dataVersion; media.value; year; kept
    if (!cfg?.on) return
    const p = new URLSearchParams()
    if (media.value !== 'all') p.set('media', media.value)
    if (year) p.set('year', year)
    if (kept) p.set('kept', 'true')
    api.get('/api/map/points?' + p).then((r) => { pts = r; draw() }).catch((e) => toast(e.message, { kind: 'error' }))
  })

  function draw() {
    if (!map || !cluster || !pts) return
    cluster.clearLayers()
    const ms = pts.points.map(([id, lat, lon]) => {
      const m = L.circleMarker([lat, lon], { radius: 7, weight: 2, color: '#fff', fillColor: '#3fa37b', fillOpacity: 0.9 })
      m._ksid = id
      m.bindPopup(() => popup(id, lat, lon), { minWidth: 180 })
      return m
    })
    cluster.addLayers(ms)
    if (ms.length && !fitted) { map.fitBounds(cluster.getBounds(), { maxZoom: 13, padding: [30, 30], animate: false }); fitted = true }
  }
  function popup(id, lat, lon) {
    const div = document.createElement('div')
    div.className = 'kspop'
    div.dataset.testid = 'map-popup'
    div.innerHTML = `<div class="muted">${t('common.loading')}</div>`
    api.get(`/api/file/${id}`).then(async (f) => {
      const pl = await api.get(`/api/map/place?lat=${lat}&lon=${lon}`).catch(() => ({}))
      div.innerHTML = ''
      const img = document.createElement('img')
      img.src = thumbUrl(f) || ''
      img.alt = ''
      img.dataset.testid = 'map-popup-img'
      const cap = document.createElement('div')
      cap.className = 'cap'
      cap.textContent = [f.name, f.taken_at ? f.taken_at.replace('T', ' ').slice(0, 16) : '', pl.place || ''].filter(Boolean).join(' · ')
      const a = document.createElement('a')
      a.href = `#/folder?path=${encodeURIComponent(f.folder)}`
      a.textContent = t('map.open_folder')
      div.append(img, cap, a)
    }).catch(() => { div.textContent = t('map.no_preview') })
    return div
  }

  // rectangle selection (button "Select area", then drag on the map)
  let start = null
  function boxStart(e) {
    if (!boxMode) return
    start = e.latlng
    map.dragging.disable()
    if (rect) { rect.remove(); rect = null }
    map.on('mousemove', boxMove)
    map.once('mouseup', boxEnd)
  }
  function boxMove(e) {
    if (!start) return
    const b = L.latLngBounds(start, e.latlng)
    if (!rect) rect = L.rectangle(b, { color: '#e9a23b', weight: 2, fillOpacity: 0.1 }).addTo(map)
    else rect.setBounds(b)
  }
  function boxEnd(e) {
    map.off('mousemove', boxMove)
    map.dragging.enable()
    if (!start) return
    const b = L.latLngBounds(start, e.latlng)
    start = null
    boxMode = false
    selectBounds(b.getSouth(), b.getWest(), b.getNorth(), b.getEast())
  }
  function selectBounds(s, w, n, e) {
    bbox = [s, w, n, e].map((x) => +x.toFixed(6))
    picked.clear()
    for (const [id, lat, lon] of pts?.points || []) if (lat >= s && lat <= n && lon >= w && lon <= e) picked.add(id)
  }
  // for tests and keyboard users: select the visible area
  function selectVisible() { const b = map.getBounds(); selectBounds(b.getSouth(), b.getWest(), b.getNorth(), b.getEast()) }
  function clearSel() { picked.clear(); bbox = null; if (rect) { rect.remove(); rect = null } }
  const netActive = $derived(loadingTiles > 0)
</script>

<div class="page" data-testid="map-page">
  <div class="page-head">
    <div class="grow"><h1>{t('map.title')}</h1>
      <div class="sub" data-testid="map-sub">{#if cfg?.on && pts}{t('map.sub', { n: num(pts.total), m: num(pts.without_position) })}{:else}{t('map.sub_off')}{/if}</div></div>
    {#if cfg?.on && pts}<MediaFilter counts={null} keys={false} />{/if}
  </div>

  {#if cfg && !cfg.on}
    <div class="card off" data-testid="map-off">
      <Icon name="map" size={40} />
      <h2>{t('map.off_title')}</h2>
      <p>{t('map.off_text')}</p>
      <div class="row wrap">
        <label class="chk"><input type="radio" bind:group={provider} value="osm" data-testid="map-provider-osm" />OpenStreetMap</label>
        <label class="chk"><input type="radio" bind:group={provider} value="custom" data-testid="map-provider-custom" />{t('map.custom')}</label>
      </div>
      {#if provider === 'custom'}
        <label class="field">{t('map.tile_url')}<input bind:value={tileUrl} placeholder="https://tiles.example.org/{'{z}'}/{'{x}'}/{'{y}'}.png" data-testid="map-tile-url" /></label>
      {/if}
      <button class="btn primary" onclick={enable} data-testid="map-enable"><Icon name="map" size={18} />{t('map.enable')}</button>
      <p class="small muted">{t('map.policy_note')}</p>
    </div>
  {:else if cfg?.on}
    <div class="toolbar row wrap">
      <span class="net" class:active={netActive} data-testid="map-net" title={t('map.net_hint', { provider: cfg.provider === 'custom' ? cfg.host : 'OpenStreetMap' })}>
        <Icon name="cloud" size={16} />{netActive ? t('map.net_loading', { provider: cfg.provider === 'custom' ? cfg.host : 'OpenStreetMap' }) : t('map.net_on', { provider: cfg.provider === 'custom' ? cfg.host : 'OpenStreetMap' })}</span>
      <select bind:value={year} data-testid="map-year" aria-label={t('search.year')}>
        <option value="">{t('search.all_years')}</option>
        {#each pts?.years || [] as y}<option value={y}>{y}</option>{/each}
      </select>
      <label class="chk"><input type="checkbox" bind:checked={kept} data-testid="map-kept" />{t('search.kept')}</label>
      <button class="btn small" class:primary={boxMode} onclick={() => (boxMode = !boxMode)} data-testid="map-box">{t('map.box')}</button>
      <button class="btn small" onclick={selectVisible} data-testid="map-visible">{t('map.visible')}</button>
      <span class="spacer"></span>
      <button class="btn small danger" onclick={disable} data-testid="map-disable">{t('map.disable')}</button>
      <details class="prov"><summary>{t('map.settings')}</summary>
        <label class="chk"><input type="radio" bind:group={provider} value="osm" />OpenStreetMap</label>
        <label class="chk"><input type="radio" bind:group={provider} value="custom" />{t('map.custom')}</label>
        {#if provider === 'custom'}<input bind:value={tileUrl} data-testid="map-tile-url2" />{/if}
        <button class="btn small" onclick={saveProvider}>{t('common.save')}</button>
      </details>
    </div>
    <div class="mlayout">
      <div class="mapwrap"><div class="map" bind:this={el} class:boxing={boxMode} data-testid="map"></div></div>
      <aside class="card mside">
        {#if picked.size}
          <div data-testid="map-selection">
            <b>{t('map.selected', { n: num(picked.size) })}</b>
            <div class="row wrap">
              <button class="btn primary small" onclick={() => go('review', { bbox: bbox.join(','), recursive: 'true' })} data-testid="map-review"><Icon name="review" size={16} />{t('map.review')}</button>
              <span class="drag btn small" draggable="true" ondragstart={(e) => dragIds(e, [...picked])} role="button" tabindex="0" data-testid="map-drag">{t('map.drag')}</span>
              <button class="btn small" onclick={clearSel}>{t('map.clear')}</button>
            </div>
          </div>
        {:else}
          <p class="small muted">{t('map.select_hint')}</p>
        {/if}
        <AlbumPanel ids={() => [...picked]} />
      </aside>
    </div>
    <p class="small muted">{t('map.privacy_line')}</p>
  {/if}
</div>

<style>
  .off { max-width: 720px; padding: 20px; display: flex; flex-direction: column; gap: 10px; align-items: flex-start; }
  .toolbar { gap: 8px; align-items: center; margin-bottom: 8px; }
  .chk { display: inline-flex; gap: 6px; align-items: center; }
  .spacer { flex: 1; }
  .net { display: inline-flex; gap: 6px; align-items: center; font-size: .82rem; padding: 4px 10px; border-radius: 999px; background: var(--surface-2); color: var(--muted); border: 1px solid var(--border); }
  .net.active { color: var(--amber, #e9a23b); border-color: var(--amber, #e9a23b); }
  .mlayout { display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 14px; align-items: start; }
  .mapwrap { position: relative; }
  .map { height: calc(100vh - 230px); min-height: 380px; border-radius: 12px; overflow: hidden; background: #1c2023; }
  .map.boxing { cursor: crosshair; }
  .mside { position: sticky; top: 10px; padding: 12px; display: flex; flex-direction: column; gap: 10px; }
  .prov { display: inline-flex; gap: 6px; align-items: center; }
  .drag { cursor: grab; }
  :global(.kspop img) { width: 170px; height: 120px; object-fit: cover; border-radius: 6px; display: block; }
  :global(.kspop .cap) { font-size: .78rem; margin: 4px 0; color: #222; }
  @media (max-width: 900px) { .mlayout { grid-template-columns: 1fr; } }
</style>
