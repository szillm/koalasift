<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Events (Organize, step 1): pictures taken close together, with place, scene and persons.
  // List of event cards; with ?id= the detail view (rename, suggested additions of undated
  // pictures, album, folder structure for this event). Events are built only on request.
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api, thumbUrl } from '../lib/api.js'
  import { app, confirmDialog, jobBusyReason, toast } from '../lib/state.svelte.js'
  import { dateLong, num } from '../lib/format.js'
  import { go, route } from '../lib/router.svelte.js'
  import Icon from '../components/Icon.svelte'
  import Why from '../components/Why.svelte'
  import Term from '../components/Term.svelte'
  import JobBox from '../components/JobBox.svelte'
  import ActionBar from '../components/ActionBar.svelte'
  import AlbumPick from '../components/AlbumPick.svelte'
  import JustifiedGrid from '../components/JustifiedGrid.svelte'
  import Lightbox from '../components/Lightbox.svelte'

  const id = $derived(route.params.id ? Number(route.params.id) : null)
  let status = $state(null)
  let list = $state(null)
  let ev = $state(null)
  let open = $state(-1)
  let editing = $state(false)
  let title = $state('')
  const selected = new SvelteSet()
  const job = $derived(app.job)
  const busy = $derived(job && ['queued', 'running', 'paused'].includes(job.status))

  $effect(() => { app.dataVersion; api.get('/api/events/status').then((r) => (status = r)).catch(() => {}) })
  $effect(() => {
    app.dataVersion
    if (id) api.get(`/api/events/${id}`).then((r) => (ev = r)).catch(() => (ev = false))
    else api.get('/api/events').then((r) => (list = r.items))
  })

  const buildWhy = $derived.by(() => {
    if (!status) return null
    if (busy) return { text: jobBusyReason(t) }
    if (!status.folders_selected) return { text: t('why.no_folders'), href: '#/folders', link: t('why.to_folders') }
    return null
  })

  function range(e) {
    const a = dateLong(e.start), b = dateLong(e.end)
    return a === b ? a : `${a} – ${b}`
  }
  async function build() {
    try { await api.post('/api/events/build'); toast(t('events.build_started'), { kind: 'info' }) }
    catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function loadGeo() {
    const ok = await confirmDialog(t('events.geo_title'), t('events.geo_confirm', { url: status.geonames_url }),
      { okLabel: t('events.geo_load') })
    if (!ok) return
    try { await api.post('/api/events/geonames') } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function saveTitle() {
    try {
      await api.put(`/api/events/${id}`, { title })
      editing = false
      toast(t(title.trim() ? 'events.renamed' : 'events.title_reset'), { kind: 'success' })
      app.dataVersion++
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function decide(s, decision) {
    try {
      await api.post(`/api/events/${id}/suggestions`, { sha: s.sha256, decision })
      toast(t(decision === 'confirm' ? 'events.confirmed' : 'events.rejected'), { kind: 'success' })
      app.dataVersion++
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function makeAlbum() {
    try {
      const r = await api.post('/api/albums', { name: ev.title, event_id: ev.id })
      toast(t('albums.created', { name: ev.title }), { kind: 'success', action: { label: t('albums.open'), run: () => go('albums', { id: r.id }) } })
      app.dataVersion++
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  const why = (w) => t(w[0], w[1] || {})
</script>

{#if id}
  <div class="page" data-testid="event-page">
    <a class="back small" href="#/events" data-testid="event-back"><Icon name="left" size={16} />{t('events.all')}</a>
    {#if ev === null}
      <div class="empty">{t('common.loading')}</div>
    {:else if ev === false}
      <div class="empty"><h2>{t('events.gone')}</h2><p>{t('events.gone_hint')}</p></div>
    {:else}
      <div class="page-head">
        <div class="grow">
          {#if editing}
            <div class="row edit">
              <input type="text" bind:value={title} placeholder={ev.auto_title} onkeydown={(e) => e.key === 'Enter' && saveTitle()}
                data-testid="event-title-input" />
              <button class="btn primary" onclick={saveTitle} data-testid="event-title-save">{t('common.save')}</button>
              <button class="btn" onclick={() => (editing = false)}>{t('common.cancel')}</button>
            </div>
            <div class="small muted">{t('events.rename_hint')}</div>
          {:else}
            <h1 data-testid="event-title">{ev.title}
              <button class="icon-btn" onclick={() => { title = ev.user_title || ''; editing = true }} title={t('events.rename')}
                aria-label={t('events.rename')} data-testid="event-rename"><Icon name="edit" size={18} /></button></h1>
          {/if}
          <div class="sub" data-testid="event-meta">{range(ev)} · {t('events.n', { n: num(ev.n) })}{#if ev.place} · {ev.place}{/if}{#if ev.scene_label} · {ev.scene_label}{/if}</div>
          {#if ev.persons.length}
            <div class="persons">{#each ev.persons as p}<a class="badge neutral" href={`#/person?id=${p.id}`}>{p.name || t('people.unnamed')}</a>{/each}</div>
          {/if}
        </div>
        <div class="row acts">
          <button class="btn" onclick={makeAlbum} data-testid="event-album"><Icon name="album" size={18} />{t('events.make_album')}</button>
          <a class="btn primary" href={`#/structure?event=${ev.id}`} data-testid="event-organize"><Icon name="tree" size={18} />{t('events.organize')}</a>
        </div>
      </div>

      {#if ev.suggested.length}
        <section class="card sugg" data-testid="event-suggestions">
          <h2>{t('events.suggested', { n: ev.suggested.length })} <Term term="event_suggested" /></h2>
          <div class="small muted">{t('events.suggested_hint')}</div>
          {#each ev.suggested as s (s.sha256)}
            <div class="srow" data-testid="suggestion">
              {#if thumbUrl(s)}<img src={thumbUrl(s)} alt="" loading="lazy" />{:else}<div class="ph"></div>{/if}
              <div class="grow">
                <div class="path small">{s.name}</div>
                <div class="small"><b data-testid="suggestion-conf">{t('events.conf', { p: Math.round(s.conf * 100) })}</b> · {s.why.map(why).join(' · ')}</div>
              </div>
              <button class="btn success small" onclick={() => decide(s, 'confirm')} data-testid="suggestion-confirm"><Icon name="check" size={16} />{t('events.confirm')}</button>
              <button class="btn small" onclick={() => decide(s, 'reject')} data-testid="suggestion-reject"><Icon name="close" size={16} />{t('events.reject')}</button>
            </div>
          {/each}
        </section>
      {/if}

      <ActionBar count={selected.size} onclear={() => selected.clear()}>
        <AlbumPick ids={[...selected]} ondone={() => selected.clear()} />
      </ActionBar>
      <JustifiedGrid items={ev.items} {selected} onopen={(i) => (open = i)} testid="event-tile" />
    {/if}
  </div>
  {#if ev && open >= 0 && ev.items[open]}
    <Lightbox items={ev.items} bind:index={open} onclose={() => (open = -1)} />
  {/if}
{:else}
  <div class="page" data-testid="events-page">
    <div class="page-head">
      <div class="grow"><h1>{t('nav.events')}</h1><div class="sub">{t('events.sub')}</div></div>
    </div>
    <div class="layout">
      <div class="leftcol">
        {#if list === null}
          <div class="empty">{t('common.loading')}</div>
        {:else if !list.length}
          <div class="empty" data-testid="events-empty"><Icon name="calendar" size={48} />
            <h2>{status?.built ? t('events.none') : t('events.not_built')}</h2>
            <p>{status?.built ? t('events.none_hint') : t('events.not_built_hint')}</p>
          </div>
        {:else}
          <div class="grid" data-testid="events-grid">
            {#each list as e (e.id)}
              <a class="ecard card" href={`#/events?id=${e.id}`} data-testid="event-card">
                <div class="cover">{#if e.cover_thumb}<img src={thumbUrl({ thumb: e.cover_thumb, sha256: e.cover })} alt="" loading="lazy" />{/if}
                  {#if e.suggestions}<span class="badge sug" data-testid="event-card-suggestions">{t('events.n_suggested', { n: e.suggestions })}</span>{/if}</div>
                <div class="body">
                  <div class="title" data-testid="event-card-title">{e.title}</div>
                  <div class="small muted">{range(e)} · {t('events.n', { n: num(e.n) })}</div>
                  {#if e.place || e.persons.length}
                    <div class="small muted ell">{[e.place, ...e.persons.map((p) => p.name).filter(Boolean)].filter(Boolean).join(' · ')}</div>
                  {/if}
                </div>
              </a>
            {/each}
          </div>
        {/if}
      </div>
      <aside class="card side">
        <h2>{t('events.build_title')}</h2>
        {#if status}
          <div class="kv"><span>{t('events.count')}</span><b data-testid="events-count">{num(status.events)}</b></div>
          <div class="kv"><span>{t('events.undated')} <Term term="undated" /></span><b>{num(status.undated)}</b></div>
          <div class="kv"><span>{t('events.places')}</span><b data-testid="events-geo">{status.geonames ? t('events.geo_ok') : t('events.geo_missing')}</b></div>
          <div class="kv"><span>{t('events.scenes')}</span><b>{status.clip ? t('events.clip_ok') : t('events.clip_missing')}</b></div>
          <JobBox kinds={['events', 'geonames']} />
          <button class="btn primary big" onclick={build} disabled={!!buildWhy} data-testid="events-build">
            <Icon name="play" size={18} />{status.built ? t('events.rebuild') : t('events.build')}</button>
          {#if buildWhy}<Why {...buildWhy} testid="events-why" />{/if}
          {#if !status.geonames}
            <button class="btn" onclick={loadGeo} disabled={busy} title={busy ? jobBusyReason(t) : ''} data-testid="events-geo-load">
              <Icon name="download" size={18} />{t('events.geo_load')}</button>
            <div class="small muted">{t('events.geo_note')}</div>
          {/if}
          {#if !status.clip}<div class="small muted">{t('events.clip_note')}</div>{/if}
          <div class="small muted">{t('events.rules')}</div>
        {/if}
      </aside>
    </div>
  </div>
{/if}

<style>
  .layout { display: grid; grid-template-columns: 1fr 320px; gap: 18px; align-items: start; }
  .leftcol { min-width: 0; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 14px; }
  .ecard { display: flex; flex-direction: column; overflow: hidden; padding: 0; color: var(--text); }
  .ecard:hover { text-decoration: none; border-color: var(--ks-muted); }
  .cover { position: relative; aspect-ratio: 4 / 3; background: var(--surface-2); }
  .cover img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .cover .sug { position: absolute; top: 8px; right: 8px; background: var(--surface); }
  .body { padding: 10px 12px 12px; display: flex; flex-direction: column; gap: 2px; }
  .title { font-weight: 600; }
  .ell { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .side { position: sticky; top: 12px; display: flex; flex-direction: column; gap: 10px; }
  .side h2 { font-size: 1.05rem; margin: 0; }
  .kv { display: flex; justify-content: space-between; gap: 10px; font-size: .92rem; color: var(--text-2); }
  .kv b { color: var(--text); }
  .back { display: inline-flex; align-items: center; gap: 4px; margin-bottom: 8px; }
  .edit input { flex: 1; min-width: 200px; font-size: 1.2rem; }
  .persons { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
  .acts { gap: 8px; flex-wrap: wrap; }
  .sugg { margin-bottom: 16px; display: flex; flex-direction: column; gap: 8px; }
  .sugg h2 { font-size: 1.05rem; margin: 0; }
  .srow { display: flex; align-items: center; gap: 12px; padding: 6px 0; border-top: 1px solid var(--border); }
  .srow img, .srow .ph { width: 72px; height: 54px; object-fit: cover; border-radius: 6px; background: var(--surface-2); flex: none; }
  .srow .grow { min-width: 0; }
  @media (max-width: 900px) { .layout { grid-template-columns: 1fr; } .side { position: static; } }
</style>
