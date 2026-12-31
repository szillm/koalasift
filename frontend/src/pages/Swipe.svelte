<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Swipe view for the phone: one picture full screen. Right = keep/take over, left = sort
  // out/skip, up = choose an album (bottom sheet), tap = info, undo button. Decisions go into the
  // basket like on the PC - nothing is moved right away. Light on mobile data: phone-sized
  // previews, only the next three are loaded ahead.
  import { untrack } from 'svelte'
  import { t } from '../lib/i18n.js'
  import { api, originalUrl, previewUrl } from '../lib/api.js'
  import { app, toast } from '../lib/state.svelte.js'
  import { dateTime, num, camera } from '../lib/format.js'
  import { go, route } from '../lib/router.svelte.js'
  import { binKey } from '../lib/sources.svelte.js'
  import { storeSet, storeGet } from '../lib/storage.js'
  import { setView } from '../lib/mobile.js'
  import { addToAlbum } from '../lib/albums.svelte.js'
  import Icon from '../components/Icon.svelte'

  const FILTERS = ['inbox', 'all', 'image', 'video', 'noalbum']
  const PAGE = 40
  const AHEAD = 3
  const TH = 70                      // px a finger has to travel for a decision
  let filter = $state(FILTERS.includes(route.params.filter) ? route.params.filter : FILTERS.includes(storeGet('ks-swipe-filter')) ? storeGet('ks-swipe-filter') : 'all')
  let items = $state([])
  let total = $state(0)
  let index = $state(0)
  let loading = $state(false)
  let info = $state(false)
  let sheet = $state(false)
  let albums = $state([])
  let q = $state('')
  let history = $state([])           // undo: [{ f, kind: 'bin' | 'album', album }]
  let dx = $state(0), dy = $state(0), dragging = $state(false), leaving = $state('')
  let start = null

  const cur = $derived(items[index])
  const small = (f) => previewUrl(f) + (previewUrl(f).includes('?') ? '&' : '?') + 'size=m'

  function query(offset) {
    const p = new URLSearchParams({ unreviewed: '1', offset: String(offset), limit: String(PAGE) })
    if (filter === 'inbox') p.set('inbox', '1')
    if (filter === 'noalbum') p.set('noalbum', '1')
    if (filter === 'image' || filter === 'video') p.set('media', filter)
    return '/api/review?' + p
  }
  async function load() {
    loading = true
    try {
      const r = await api.get(query(0))
      items = r.items; total = r.total; index = 0; history = []
    } catch (e) { toast(e.message, { kind: 'error' }) } finally { loading = false }
  }
  $effect(() => { filter; storeSet('ks-swipe-filter', filter); untrack(load) })
  async function more() {
    if (items.length >= total) return
    const r = await api.get(query(items.length))
    const have = new Set(items.map((x) => x.id))
    items = [...items, ...r.items.filter((x) => !have.has(x.id))]
  }
  // load ahead: the next pictures in the browser cache, the next page of the list
  $effect(() => {
    const i = index, list = items       // also when a new list arrives
    untrack(() => {
      for (const f of list.slice(i + 1, i + 1 + AHEAD)) {
        const im = new Image(); im.decoding = 'async'; im.src = small(f)      // picture or video poster
      }
      if (items.length - i < 8) more().catch(() => {})
    })
  })

  async function decide(bin) {
    const f = cur
    if (!f) return
    leaving = bin === 'keep' ? 'right' : 'left'
    try {
      await api.post('/api/bins/put', { ids: [f.id], bin, source: 'review' })
      app.binsVersion++
      history = [...history.slice(-29), { f, kind: 'bin' }]
      setTimeout(() => { leaving = ''; dx = 0; dy = 0; index++ }, 160)
    } catch (e) { leaving = ''; dx = 0; toast(e.message, { kind: 'error' }) }
  }
  async function undo() {
    const h = history[history.length - 1]
    if (!h) return
    try {
      if (h.kind === 'bin') {
        await api.post('/api/bins/put', { ids: [h.f.id], bin: null, source: 'review' })
        app.binsVersion++
        const at = items.findIndex((x) => x.id === h.f.id)
        index = at >= 0 ? at : Math.max(0, index - 1)
      } else {
        await api.post(`/api/albums/${h.album.id}/items`, { remove: [h.f.id] })
      }
      history = history.slice(0, -1)
      toast(t('swipe.undone'))
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function openSheet() {
    sheet = true; q = ''
    try { albums = (await api.get('/api/albums')).items } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function pickAlbum(a) {
    const f = cur
    sheet = false
    const r = await addToAlbum(a, [f.id])
    if (r?.added) history = [...history.slice(-29), { f, kind: 'album', album: a }]
  }
  const shown = $derived(albums.filter((a) => !q || a.name.toLowerCase().includes(q.toLowerCase())))

  // swiping and tapping (pointer events: touch, pen and mouse)
  function down(e) {
    if (sheet || e.target.closest('button, a, input')) return
    const v = e.target.closest('video')                // a video: swipe anywhere but on its control bar
    if (v && e.clientY > v.getBoundingClientRect().bottom - 56) return
    start = { x: e.clientX, y: e.clientY, t: Date.now() }
    dragging = true
    e.currentTarget.setPointerCapture?.(e.pointerId)
  }
  function moveP(e) { if (start) { dx = e.clientX - start.x; dy = e.clientY - start.y } }
  function up() {
    if (!start) return
    const dt = Date.now() - start.t
    start = null; dragging = false
    if (Math.abs(dx) < 10 && Math.abs(dy) < 10 && dt < 400) { info = !info; dx = dy = 0; return }
    if (dx > TH && Math.abs(dx) > Math.abs(dy)) decide('keep')
    else if (dx < -TH && Math.abs(dx) > Math.abs(dy)) decide('remove')
    else if (dy < -TH && Math.abs(dy) > Math.abs(dx)) { dx = dy = 0; openSheet() }
    else { dx = 0; dy = 0 }
  }
  function key(e) {
    if (sheet) { if (e.key === 'Escape') sheet = false; return }
    if (e.target.closest?.('input')) return
    if (e.key === 'ArrowRight') decide('keep')
    else if (e.key === 'ArrowLeft') decide('remove')
    else if (e.key === 'ArrowUp') openSheet()
    else if (e.key === 'i') info = !info
    else if ((e.key === 'z' && (e.ctrlKey || e.metaKey)) || e.key === 'Backspace') undo()
  }
  function desktop() { setView('desktop'); go('review') }
  const hint = $derived(dx > 30 ? 'keep' : dx < -30 ? 'remove' : dy < -30 ? 'album' : '')
</script>

<svelte:window onkeydown={key} />
<div class="swipe" data-testid="swipe-page">
  <header class="bar">
    <button class="ib" onclick={() => go('overview')} aria-label={t('swipe.back')} data-testid="swipe-back"><Icon name="left" size={20} /></button>
    <div class="filters" data-testid="swipe-filters">
      {#each FILTERS as fl}
        <button class:active={filter === fl} onclick={() => (filter = fl)} data-testid={`swipe-filter-${fl}`}>{t('swipe.f_' + fl)}</button>
      {/each}
    </div>
    <button class="ib small" onclick={desktop} data-testid="swipe-desktop">{t('swipe.desktop')}</button>
  </header>

  <div class="stage" onpointerdown={down} onpointermove={moveP} onpointerup={up} onpointercancel={up} role="presentation" data-testid="swipe-stage">
    {#if loading && !items.length}
      <div class="empty">{t('common.loading')}</div>
    {:else if !cur}
      <div class="empty" data-testid="swipe-empty"><Icon name="check" size={48} /><h2>{t('swipe.done')}</h2>
        <p>{t('swipe.done_hint')}</p>
        <button class="btn primary" onclick={() => go('basket')} data-testid="swipe-basket">{t('swipe.to_basket')}</button></div>
    {:else}
      {#key cur.id}
        <div class="card" class:dragging class:left={leaving === 'left'} class:right={leaving === 'right'}
          style={leaving ? '' : `transform: translate(${dx}px, ${Math.min(0, dy)}px) rotate(${dx / 20}deg)`} data-testid="swipe-card" data-id={cur.id}>
          {#if cur.media === 'video'}
            <video src={originalUrl(cur)} poster={small(cur)} controls playsinline preload="metadata" data-testid="swipe-video"></video>
          {:else}
            <img src={small(cur)} alt={cur.name} draggable="false" data-testid="swipe-img" />
          {/if}
          {#if hint}<div class="stamp {hint}" data-testid="swipe-hint">{hint === 'album' ? t('swipe.album') : t(binKey(hint, 'to'))}</div>{/if}
        </div>
      {/key}
      {#if info}
        <div class="info" data-testid="swipe-info">
          <div class="name">{cur.name}</div>
          <div>{dateTime(cur.taken_at)}</div>
          {#if camera(cur)}<div>{camera(cur)}</div>{/if}
          <div class="muted">{cur.folder}</div>
          {#if cur.width}<div class="muted">{cur.width} × {cur.height}</div>{/if}
        </div>
      {/if}
    {/if}
  </div>

  <footer class="actions">
    <span class="count" data-testid="swipe-count">{cur ? t('swipe.pos', { i: num(index + 1), n: num(total) }) : ''}</span>
    <div class="btns">
      <button class="round" onclick={undo} disabled={!history.length} aria-label={t('common.undo')} data-testid="swipe-undo"><Icon name="undo" size={22} /></button>
      <button class="round big danger" onclick={() => decide('remove')} disabled={!cur} aria-label={t(binKey('remove', 'to'))} data-testid="swipe-remove"><Icon name="cleanup" size={26} /></button>
      <button class="round" onclick={openSheet} disabled={!cur} aria-label={t('swipe.album')} data-testid="swipe-album"><Icon name="album" size={22} /></button>
      <button class="round big success" onclick={() => decide('keep')} disabled={!cur} aria-label={t(binKey('keep', 'to'))} data-testid="swipe-keep"><Icon name="check" size={26} /></button>
      <button class="round" onclick={() => (info = !info)} disabled={!cur} aria-label={t('swipe.info')} data-testid="swipe-info-btn"><Icon name="info" size={22} /></button>
    </div>
    <span class="hintline small">{t('swipe.gestures')}</span>
  </footer>

  {#if sheet}
    <div class="sheetback" onclick={() => (sheet = false)} role="presentation" data-testid="swipe-sheet-back"></div>
    <div class="sheet" data-testid="swipe-sheet">
      <div class="grip"></div>
      <h3>{t('swipe.choose_album')}</h3>
      <input type="search" bind:value={q} placeholder={t('swipe.search')} data-testid="swipe-sheet-search" />
      <div class="alist">
        {#each shown as a (a.id)}
          <button class="arow" onclick={() => pickAlbum(a)} data-testid="swipe-sheet-album">{a.name} <span class="muted">{num(a.count ?? a.n ?? 0)}</span></button>
        {:else}
          <p class="muted small">{t('swipe.no_albums')}</p>
        {/each}
      </div>
    </div>
  {/if}
</div>

<style>
  /* toasts at the top here, so they never cover the buttons at the bottom */
  :global(body:has([data-testid="swipe-page"]) .toasts) { top: 58px; bottom: auto !important; left: 50%; right: auto; transform: translateX(-50%); }
  .swipe { position: fixed; inset: 0; z-index: 140; background: #0b0c0d; color: #eee; display: flex; flex-direction: column; touch-action: none; user-select: none; }
  .bar { display: flex; align-items: center; gap: 6px; padding: 8px; padding-top: max(8px, env(safe-area-inset-top)); }
  .filters { display: flex; gap: 4px; overflow-x: auto; flex: 1; scrollbar-width: none; }
  .filters button { flex: none; border: 1px solid #444; background: transparent; color: #ccc; border-radius: 999px; padding: 6px 12px; font: inherit; font-size: .85rem; }
  .filters button.active { background: #eee; color: #111; border-color: #eee; font-weight: 600; }
  .ib { background: transparent; border: 0; color: #ddd; padding: 6px; font: inherit; }
  .ib.small { font-size: .8rem; border: 1px solid #444; border-radius: 8px; }
  .stage { flex: 1; position: relative; overflow: hidden; display: grid; place-items: center; }
  .card { position: absolute; inset: 0; display: grid; place-items: center; transition: transform .16s ease-out, opacity .16s; }
  .card.dragging { transition: none; }
  .card.left { transform: translateX(-120%) rotate(-12deg); opacity: 0; }
  .card.right { transform: translateX(120%) rotate(12deg); opacity: 0; }
  .card img, .card video { max-width: 100%; max-height: 100%; object-fit: contain; pointer-events: none; }
  .card video { pointer-events: auto; }
  .stamp { position: absolute; top: 24px; padding: 6px 14px; border-radius: 10px; font-weight: 700; font-size: 1.1rem; border: 3px solid; background: rgba(0,0,0,.4); }
  .stamp.keep { left: 20px; color: #5fd38d; border-color: #5fd38d; }
  .stamp.remove { right: 20px; color: #ff7b72; border-color: #ff7b72; }
  .stamp.album { left: 50%; transform: translateX(-50%); color: #9ecbff; border-color: #9ecbff; }
  .info { position: absolute; left: 0; right: 0; bottom: 0; background: linear-gradient(transparent, rgba(0,0,0,.85)); padding: 40px 16px 12px; font-size: .9rem; display: flex; flex-direction: column; gap: 2px; }
  .info .name { font-weight: 600; word-break: break-all; }
  .muted { color: #aaa; }
  .empty { text-align: center; padding: 24px; color: #ccc; }
  .actions { padding: 8px 12px; padding-bottom: max(10px, env(safe-area-inset-bottom)); display: flex; flex-direction: column; align-items: center; gap: 6px; }
  .btns { display: flex; gap: 14px; align-items: center; }
  .round { width: 48px; height: 48px; border-radius: 50%; border: 1px solid #555; background: #1b1d1f; color: #eee; display: grid; place-items: center; }
  .round.big { width: 62px; height: 62px; }
  .round.success { border-color: #5fd38d; color: #5fd38d; }
  .round.danger { border-color: #ff7b72; color: #ff7b72; }
  .round:disabled { opacity: .35; }
  .count, .hintline { color: #aaa; font-size: .8rem; }
  .sheetback { position: fixed; inset: 0; background: rgba(0,0,0,.5); z-index: 141; }
  .sheet { position: fixed; left: 0; right: 0; bottom: 0; z-index: 142; background: #1b1d1f; border-radius: 16px 16px 0 0; padding: 10px 14px max(14px, env(safe-area-inset-bottom)); max-height: 70vh; display: flex; flex-direction: column; gap: 8px; }
  .grip { width: 40px; height: 4px; border-radius: 2px; background: #555; margin: 0 auto; }
  .sheet h3 { margin: 0; font-size: 1rem; }
  .sheet input { background: #0b0c0d; color: #eee; border: 1px solid #444; border-radius: 8px; padding: 8px; font: inherit; }
  .alist { overflow-y: auto; display: flex; flex-direction: column; }
  .arow { text-align: left; background: transparent; border: 0; border-bottom: 1px solid #2a2d30; color: #eee; padding: 12px 4px; font: inherit; display: flex; justify-content: space-between; }
</style>
