<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Albums (Organize, step 2): virtual albums, stored by picture content. Nothing is moved.
  // List of albums with the export as folders; with ?id= the album (rename, delete, remove
  // pictures, sort / group, manual order by drag and drop, suggestions). Pictures are added from
  // review mode (keys 1-9 / A), an event ("Create album") or "Add to album" on a selection.
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api, thumbUrl } from '../lib/api.js'
  import { app, confirmDialog, toast } from '../lib/state.svelte.js'
  import { bytes, dateLong, num } from '../lib/format.js'
  import { go, route } from '../lib/router.svelte.js'
  import Icon from '../components/Icon.svelte'
  import ActionBar from '../components/ActionBar.svelte'
  import JustifiedGrid from '../components/JustifiedGrid.svelte'
  import Lightbox from '../components/Lightbox.svelte'
  import FolderBrowser from '../components/FolderBrowser.svelte'
  import MediaFilter from '../components/MediaFilter.svelte'
  import NamingEditor from '../components/NamingEditor.svelte'
  import ExportOptions from '../components/ExportOptions.svelte'
  import Filmstrip from '../components/Filmstrip.svelte'
  import { countMedia, media, mediaOk } from '../lib/media.svelte.js'
  import { storeSet } from '../lib/storage.js'

  const id = $derived(route.params.id ? Number(route.params.id) : null)
  let list = $state(null)
  let album = $state(null)
  let open = $state(-1)
  let name = $state('')
  let editing = $state(false)
  const selected = new SvelteSet()

  // ---- album view: sort, group, manual order
  const view = (() => { try { return JSON.parse(localStorage.getItem('ks-album-view') || '{}') } catch { return {} } })()
  let sort = $state(view.sort || 'manual')          // manual | date_asc | date_desc
  let group = $state(view.group || '')               // '' | day | year | event | place | person
  $effect(() => { storeSet('ks-album-view', JSON.stringify({ sort, group })) })
  const gkey = (f) => {
    if (group === 'day') return f.taken_at ? f.taken_at.slice(0, 10) : ''
    if (group === 'year') return f.taken_at ? f.taken_at.slice(0, 4) : ''
    if (group === 'event') return f.event || ''
    if (group === 'place') return f.place || ''
    if (group === 'person') return f.persons?.length ? f.persons.map((p) => p.name).sort().join(', ') : ''
    return ''
  }
  const glabel = (k) => {
    if (!k) return t(group === 'day' || group === 'year' ? 'common.no_date' : 'albums.group_none_' + group)
    return group === 'day' ? dateLong(k) : k
  }
  const shown = $derived.by(() => {
    if (!album?.items) return []
    let list = album.items.filter(mediaOk)
    const byDate = (a, b) => (a.taken_at || '').localeCompare(b.taken_at || '') || a.order - b.order
    if (sort === 'date_asc') list.sort(byDate)
    else if (sort === 'date_desc') list.sort((a, b) => byDate(b, a))
    if (group) {
      const pos = new Map()
      list.forEach((f) => { const k = gkey(f); if (!pos.has(k)) pos.set(k, pos.size) })
      list = list.map((f, i) => ({ f, i, g: gkey(f) }))
        .sort((a, b) => (a.g === '' ? 1e9 : pos.get(a.g)) - (b.g === '' ? 1e9 : pos.get(b.g)) || a.i - b.i).map((x) => x.f)
    }
    return list
  })
  // drag and drop only on the whole album (with a media type chosen, hidden pictures keep their place)
  const manual = $derived(sort === 'manual' && !group && media.value === 'all')
  let dragFrom = $state(-1)
  async function saveOrder(list) {
    album.items = list
    try { await api.put(`/api/albums/${id}/order`, { ids: list.map((f) => f.id) }) }
    catch (e) { toast(e.message, { kind: 'error' }); app.dataVersion++ }
  }
  function move(from, to) {
    if (from === to || from < 0 || to < 0 || to >= album.items.length) return
    const list = [...album.items]
    const [it] = list.splice(from, 1)
    list.splice(to, 0, it)
    saveOrder(list)
  }
  function drop(e, to) {
    e.preventDefault()
    const from = dragFrom >= 0 ? dragFrom : Number(e.dataTransfer?.getData('text/x-ks-pos') ?? -1)
    dragFrom = -1
    move(from, to)
  }
  async function takeSuggestion(sg) {
    try {
      const r = await api.post(`/api/albums/${id}/suggestion`, { kind: sg.kind, key: sg.key })
      toast(t('albums.added', { n: r.added, name: album.name }), { kind: 'success', action: r.added_ids?.length ? { label: t('common.undo'),
        run: async () => { await api.post(`/api/albums/${id}/items`, { remove: r.added_ids }); app.dataVersion++ } } : null })
      app.dataVersion++
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }

  // ---- export as folders
  let exp = $state(null)
  let ecfg = $state({ path: '', sub: '', prefix: false, target: 'folder', webdav_url: '', webdav_user: '', webdav_password: '' })
  let eplan = $state(null)
  let ebusy = $state(false)
  let eerr = $state('')
  $effect(() => {
    app.dataVersion
    if (id) return
    api.get('/api/album-export').then((r) => { exp = r; ecfg = { webdav_password: '', ...r.config } }).catch(() => {})
  })
  async function saveExport() {
    eerr = ''
    try { const r = await api.put('/api/album-export', ecfg); ecfg = { ...r }; exp = { ...exp, config: r }; eplan = null; toast(t('export.saved'), { kind: 'success' }) }
    catch (e) { eerr = e.message }
  }
  async function previewExport() {
    eerr = ''; ebusy = true
    try { eplan = await api.post('/api/album-export/preview', {}) } catch (e) { eerr = e.message }
    ebusy = false
  }
  async function runExport() {
    eerr = ''; ebusy = true
    try {
      const r = await api.post('/api/album-export/run', {})
      if (r.dry_run) { eplan = r.plan; toast(t('export.dry_only'), { kind: 'warn' }) }
      else {
        toast(t('export.done', { n: r.copied }) + (r.errors.length ? ' ' + t('export.errors', { n: r.errors.length }) : ''),
          { kind: r.errors.length ? 'warn' : 'success' })
        eplan = null
        app.dataVersion++
      }
    } catch (e) { eerr = e.message }
    ebusy = false
  }

  $effect(() => {
    app.dataVersion
    if (id) api.get(`/api/albums/${id}`).then((r) => (album = r)).catch(() => (album = false))
    else api.get('/api/albums').then((r) => (list = r.items))
  })

  async function create() {
    if (!name.trim()) return
    try {
      const r = await api.post('/api/albums', { name: name.trim() })
      name = ''
      go('albums', { id: r.id })
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function rename() {
    try { await api.put(`/api/albums/${id}`, { name }); editing = false; app.dataVersion++ }
    catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function remove() {
    const ok = await confirmDialog(t('albums.delete'), t('albums.delete_confirm', { name: album.name }), { danger: true, okLabel: t('albums.delete') })
    if (!ok) return
    await api.del(`/api/albums/${id}`)
    toast(t('albums.deleted', { name: album.name }), { kind: 'success' })
    go('albums')
  }
  // ---- file names of the exported copies of this album (saved with the album)
  let naming = $state(null)
  let namingInfo = $state(null)
  let eopts = $state(null)
  let eoptsInfo = $state(null)
  let lastOptsId = null
  $effect(() => {
    if (id && id !== lastOptsId) {
      lastOptsId = id; eopts = null
      api.get(`/api/albums/${id}/export-options`).then((r) => { eoptsInfo = r; eopts = { ...r.options } }).catch(() => {})
    }
  })
  async function saveOpts() {
    try {
      eoptsInfo = await api.put(`/api/albums/${id}/export-options`, { options: eopts })
      eopts = { ...eoptsInfo.options }
      toast(t('exportopts.saved'), { kind: 'success' })
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  let lastNamingId = null
  $effect(() => {
    if (id && id !== lastNamingId) {
      lastNamingId = id; naming = null
      api.get(`/api/albums/${id}/naming`).then((r) => { namingInfo = r; naming = { ...r.naming } }).catch(() => {})
    }
  })
  async function saveNaming() {
    try {
      namingInfo = await api.put(`/api/albums/${id}/naming`, { naming })
      toast(t('naming.saved'), { kind: 'success' })
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function newFolder() {
    const ok = await confirmDialog(t('naming.new_folder'), t('naming.new_folder_confirm'), { okLabel: t('naming.new_folder') })
    if (!ok) return
    const r = await api.post(`/api/albums/${id}/export-folder`, {})
    toast(t('naming.new_folder_done', { folder: r.folder }), { kind: 'success' })
    namingInfo = await api.get(`/api/albums/${id}/naming`)
  }

  async function takeOut(ids) {
    await api.post(`/api/albums/${id}/items`, { remove: ids })
    toast(t('albums.removed', { n: ids.length }), { kind: 'success' })
    selected.clear()
    app.dataVersion++
  }
</script>

{#if id}
  <div class="page" data-testid="album-page">
    <a class="back small" href="#/albums"><Icon name="left" size={16} />{t('albums.all')}</a>
    {#if album === null}
      <div class="empty">{t('common.loading')}</div>
    {:else if album === false}
      <div class="empty"><h2>{t('albums.gone')}</h2></div>
    {:else}
      <div class="page-head">
        <div class="grow">
          {#if editing}
            <div class="row edit">
              <input type="text" bind:value={name} onkeydown={(e) => e.key === 'Enter' && rename()} data-testid="album-name-input" />
              <button class="btn primary" onclick={rename} disabled={!name.trim()} data-testid="album-name-save">{t('common.save')}</button>
              <button class="btn" onclick={() => (editing = false)}>{t('common.cancel')}</button>
            </div>
          {:else}
            <h1 data-testid="album-title">{album.name}
              <button class="icon-btn" onclick={() => { name = album.name; editing = true }} title={t('albums.rename')}
                aria-label={t('albums.rename')} data-testid="album-rename"><Icon name="edit" size={18} /></button></h1>
          {/if}
          <div class="sub" data-testid="album-n">{t('albums.n', { n: num(album.total) })}</div>
        </div>
        <MediaFilter counts={countMedia(album.items)} />
        {#if album.items.length}<button class="btn primary" onclick={() => (open = 0)} data-testid="album-review"><Icon name="review" size={18} />{t('albums.review')}</button>{/if}
        <button class="btn danger" onclick={remove} data-testid="album-delete"><Icon name="close" size={18} />{t('albums.delete')}</button>
      </div>
      <ActionBar count={selected.size} onclear={() => selected.clear()}>
        <button class="btn" onclick={() => takeOut([...selected])} data-testid="album-take-out"><Icon name="close" size={18} />{t('albums.take_out')}</button>
        <button class="btn" onclick={() => go('similar', { ids: [...selected].join(',') })} data-testid="sel-similar"><Icon name="search" size={18} />{t('similar.find')}</button>
      </ActionBar>
      {#if album.suggestions?.length}
        <section class="card sugg" data-testid="album-suggestions">
          <div class="small muted">{t('albums.sugg_title')}</div>
          {#each album.suggestions as sg}
            <div class="row srow" data-testid="album-suggestion">
              <span class="grow">{t('albums.sugg_' + sg.kind, { name: sg.label, n: num(sg.n) })}</span>
              <button class="btn small" onclick={() => takeSuggestion(sg)} data-testid="album-suggestion-add">{t('albums.sugg_add', { n: num(sg.n) })}</button>
            </div>
          {/each}
        </section>
      {/if}
      {#if !album.items.length}
        <div class="empty"><Icon name="album" size={48} /><h2>{t('albums.empty_album')}</h2><p>{t('albums.empty_album_hint')}</p></div>
      {:else}
        <div class="row tools" data-testid="album-tools">
          <label class="field">{t('albums.sort')}
            <select bind:value={sort} data-testid="album-sort">
              {#each ['manual', 'date_asc', 'date_desc'] as o}<option value={o}>{t('albums.sort_' + o)}</option>{/each}
            </select>
          </label>
          <label class="field">{t('albums.group')}
            <select bind:value={group} data-testid="album-group">
              <option value="">{t('albums.group_off')}</option>
              {#each ['day', 'year', 'event', 'place', 'person'] as o}<option value={o}>{t('albums.group_' + o)}</option>{/each}
            </select>
          </label>
          <span class="small muted grow">{manual ? t('albums.drag_hint') : media.value !== 'all' && sort === 'manual' && !group ? t('albums.drag_off_media') : t('albums.drag_off')}</span>
        </div>
        {#if manual}
          <div class="mgrid" data-testid="album-manual">
            {#each album.items as f, i (f.id)}
              <div class="mtile" class:dragging={dragFrom === i} draggable="true" role="listitem"
                ondragstart={(e) => { dragFrom = i; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/x-ks-pos', String(i)) }}
                ondragend={() => (dragFrom = -1)} ondragover={(e) => e.preventDefault()} ondrop={(e) => drop(e, i)}
                data-testid="album-tile" data-id={f.id}>
                <button class="mimg" onclick={() => (open = i)} aria-label={f.name}>
                  {#if thumbUrl(f)}<img src={thumbUrl(f)} alt="" loading="lazy" draggable="false" />{:else}<Icon name="image" size={28} />{/if}
                </button>
                <div class="mbar small">
                  <span class="no">{i + 1}</span>
                  <button class="icon-btn" disabled={i === 0} onclick={() => move(i, i - 1)} title={t('albums.move_earlier')} aria-label={t('albums.move_earlier')} data-testid="album-move-earlier"><Icon name="left" size={14} /></button>
                  <button class="icon-btn" disabled={i === album.items.length - 1} onclick={() => move(i, i + 1)} title={t('albums.move_later')} aria-label={t('albums.move_later')} data-testid="album-move-later"><Icon name="right" size={14} /></button>
                  <input type="checkbox" checked={selected.has(f.id)} onchange={(e) => (e.target.checked ? selected.add(f.id) : selected.delete(f.id))} aria-label={t('common.select')} />
                </div>
              </div>
            {/each}
          </div>
        {:else}
          <JustifiedGrid items={shown} {selected} onopen={(i) => (open = i)} testid="album-tile"
            groupBy={group ? (f) => { const k = gkey(f); return { key: k || '~', label: glabel(k) } } : null} groupByDate={false} />
        {/if}
      {/if}
    {/if}
  </div>
  {#if album && naming}
    <div class="page">
      <section class="card namingcard" data-testid="album-naming">
        <h2>{t('naming.title')}</h2>
        <NamingEditor bind:value={naming} previewUrl={`/api/albums/${id}/naming/preview`} />
        <div class="row">
          <button class="btn primary" onclick={saveNaming} data-testid="naming-save">{t('common.save')}</button>
          {#if namingInfo?.changed}
            <span class="small" data-testid="naming-saved-changed">{t('naming.changed')}</span>
            <button class="btn" onclick={newFolder} data-testid="naming-new-folder">{t('naming.new_folder')}</button>
          {/if}
          {#if namingInfo?.folder}<span class="small muted">{t('naming.folder', { folder: namingInfo.folder })}</span>{/if}
        </div>
      </section>
      {#if eopts}
        <section class="card namingcard" data-testid="album-exportopts">
          <h2>{t('exportopts.title')}</h2>
          <ExportOptions bind:value={eopts} />
          <div class="row">
            <button class="btn primary" onclick={saveOpts} data-testid="eo-save">{t('common.save')}</button>
            {#if eoptsInfo?.changed}<span class="small" data-testid="eo-changed">{t('exportopts.changed')}</span>
              <button class="btn" onclick={newFolder} data-testid="eo-new-folder">{t('naming.new_folder')}</button>{/if}
          </div>
        </section>
      {/if}
    </div>
  {/if}
  {#if album && open >= 0 && (manual ? album.items : shown)[open]}
    <Lightbox items={manual ? album.items : shown} bind:index={open} onclose={() => (open = -1)} albums>
      {#snippet bottom()}<Filmstrip items={manual ? album.items : shown} index={open} onpick={(i) => (open = i)} />{/snippet}
    </Lightbox>
  {/if}
{:else}
  <div class="page" data-testid="albums-page">
    <div class="page-head">
      <div class="grow"><h1>{t('nav.albums')}</h1><div class="sub">{t('albums.sub')}</div></div>
      <div class="row new">
        <input type="text" bind:value={name} placeholder={t('albums.new_name')} onkeydown={(e) => e.key === 'Enter' && create()} data-testid="albums-new-name" />
        <button class="btn primary" onclick={create} disabled={!name.trim()} data-testid="albums-new"><Icon name="album" size={18} />{t('albums.create')}</button>
      </div>
    </div>
    {#if list === null}
      <div class="empty">{t('common.loading')}</div>
    {:else if !list.length}
      <div class="empty" data-testid="albums-empty"><Icon name="album" size={48} /><h2>{t('albums.none')}</h2><p>{t('albums.none_hint')}</p></div>
    {:else}
      <div class="grid" data-testid="albums-grid">
        {#each list as a (a.id)}
          <a class="acard card" href={`#/albums?id=${a.id}`} data-testid="album-card">
            <div class="cover">{#if a.cover_thumb}<img src={thumbUrl({ thumb: a.cover_thumb, sha256: a.cover })} alt="" loading="lazy" />{:else}<Icon name="album" size={40} />{/if}</div>
            <div class="body"><div class="title" data-testid="album-card-title">{a.name}</div>
              <div class="small muted">{t('albums.n', { n: num(a.n) })}</div></div>
          </a>
        {/each}
      </div>
    {/if}
    <section class="card export" data-testid="albums-export">
      <h2>{t('export.title')}</h2>
      <p class="small muted">{t('export.hint')}</p>
      <div class="ecols">
        <div class="col">
          <div class="small muted">{t('export.target')}</div>
          <div class="row" data-testid="export-target">
            <label class="row check"><input type="radio" bind:group={ecfg.target} value="folder" data-testid="export-target-folder" />{t('webdav.target_folder')}</label>
            <label class="row check"><input type="radio" bind:group={ecfg.target} value="webdav" data-testid="export-target-webdav" />{t('webdav.target_webdav')}</label>
          </div>
          {#if ecfg.target === 'webdav'}
            <label class="field">{t('webdav.url')}<input bind:value={ecfg.webdav_url} data-testid="export-webdav-url" /></label>
            <label class="field">{t('webdav.user')}<input bind:value={ecfg.webdav_user} autocomplete="off" data-testid="export-webdav-user" /></label>
            <label class="field">{ecfg.has_password ? t('webdav.password_new') : t('webdav.password')}<input type="password" bind:value={ecfg.webdav_password} autocomplete="new-password" data-testid="export-webdav-password" /></label>
            <div class="small muted">{t('webdav.export_hint')}</div>
          {:else}
          <FolderBrowser bind:value={ecfg.path} />
          <div class="small path" data-testid="export-path">{ecfg.path || '–'}</div>
          {/if}
        </div>
        <div class="col">
          <label class="field">{t('export.sub')}
            <select bind:value={ecfg.sub} data-testid="export-sub">
              {#each ['', 'year', 'event'] as o}<option value={o}>{t('export.sub_' + (o || 'none'))}</option>{/each}
            </select>
          </label>
          <label class="row check"><input type="checkbox" bind:checked={ecfg.prefix} data-testid="export-prefix" />{t('export.prefix')}</label>
          <div class="row"><button class="btn" onclick={saveExport} disabled={ecfg.target === 'webdav' ? !ecfg.webdav_url : !ecfg.path} data-testid="export-save">{t('common.save')}</button></div>
        </div>
      </div>
      {#if eerr}<div class="small err" data-testid="export-error">{eerr}</div>{/if}
      {#if exp?.config?.path}
        <div class="row">
          <button class="btn" onclick={previewExport} disabled={ebusy} data-testid="export-preview">{t('export.preview')}</button>
          <button class="btn primary" onclick={runExport} disabled={ebusy} data-testid="export-run">{app.me?.dry_run ? t('export.run_dry') : t('export.run')}</button>
          <span class="small muted">{t('export.copies', { n: num(exp.copies || 0) })}</span>
        </div>
        {#if app.me?.dry_run}<div class="small muted" data-testid="export-dry-note">{t('export.dry_note')}</div>{/if}
      {/if}
      {#if eplan}
        <div class="eplan" data-testid="export-plan">
          <div><b data-testid="export-plan-new">{num(eplan.counts.new)}</b> {t('export.p_new')} · <span data-testid="export-plan-bytes">{bytes(eplan.bytes)}</span>
            · {t('export.p_free')} <span data-testid="export-plan-free">{eplan.free == null ? '–' : bytes(eplan.free)}</span>
            · {t('export.p_unchanged', { n: num(eplan.counts.unchanged) })}
            {#if eplan.counts.deleted || eplan.counts.modified} · {t('export.p_respected', { d: num(eplan.counts.deleted), m: num(eplan.counts.modified) })}{/if}</div>
          {#if !eplan.enough_space}<div class="err small">{t('export.no_space')}</div>{/if}
          {#if eplan.counts.sensitive}<div class="small warn" data-testid="export-plan-sensitive">{t('sensitive.export_note', { n: num(eplan.counts.sensitive) })}
            <a href="#/suggestions?cat=sensitive">{t('sensitive.to_list')}</a></div>{/if}
          {#if eplan.counts.converted || eplan.counts.opts_skipped}<div class="small" data-testid="export-plan-converted">
            {t('exportopts.p_converted', { n: num(eplan.counts.converted) })}{#if eplan.counts.opts_skipped} · {t('exportopts.p_skipped', { n: num(eplan.counts.opts_skipped) })}{/if}</div>{/if}
          {#if eplan.counts.companions || eplan.counts.conflicts}<div class="small">
            {#if eplan.counts.companions}<span data-testid="export-plan-companions">{t('export.p_companions', { n: num(eplan.counts.companions) })}</span>{/if}
            {#if eplan.counts.conflicts} · <span data-testid="export-plan-conflicts">{t('export.p_conflicts', { n: num(eplan.counts.conflicts) })}</span>{/if}</div>{/if}
          <ul class="small" data-testid="export-plan-albums">
            {#each eplan.albums as a}<li>{a.folder}/ – {t('export.p_album', { n: num(a.pictures), new: num(a.new) })}
              {#if a.naming_changed}<span class="badge warn" data-testid="export-plan-naming-changed">{t('naming.changed_short')}</span>{/if}
              {#if a.options && a.options.preset !== 'original'}<span class="badge" data-testid="export-plan-options">{t('exportopts.preset_' + a.options.preset)}</span>{/if}
              {#if a.options_changed}<span class="badge warn" data-testid="export-plan-options-changed">{t('exportopts.changed_short')}</span>{/if}
              {#if a.names.length}<ul class="mono" data-testid="export-plan-names">{#each a.names as nm}<li class:conflict={nm.conflict}>{nm.rel.split('/').pop()}{#if nm.conflict} <span class="badge warn">{t('naming.conflict')}</span>{/if}</li>{/each}</ul>{/if}
            </li>{/each}
          </ul>
          {#if eplan.tree?.length}<div class="small muted">{t('export.p_tree')}</div>
            <ul class="small mono tree" data-testid="export-plan-tree">{#each eplan.tree as n}<li style={`padding-left:${(n.folder.split('/').length - 1) * 16}px`}>📁 {n.folder.split('/').pop()}/ <span class="muted">({num(n.n)})</span></li>{/each}</ul>{/if}
          {#if eplan.sample.length}<div class="small muted">{t('export.p_sample')}</div>
            <ul class="small mono" data-testid="export-plan-sample">{#each eplan.sample.slice(0, 8) as r}<li>{r}</li>{/each}</ul>{/if}
        </div>
      {/if}
    </section>
  </div>
{/if}

<style>
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(220px, 100%), 1fr)); gap: 14px; }
  .acard { display: flex; flex-direction: column; overflow: hidden; padding: 0; color: var(--text); }
  .acard:hover { text-decoration: none; border-color: var(--ks-muted); }
  .cover { aspect-ratio: 4 / 3; background: var(--surface-2); display: grid; place-items: center; color: var(--muted); }
  .cover img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .body { padding: 10px 12px 12px; }
  .title { font-weight: 600; }
  .back { display: inline-flex; align-items: center; gap: 4px; margin-bottom: 8px; }
  .edit input { flex: 1; min-width: 200px; font-size: 1.2rem; }
  .new { gap: 8px; }
  .export { margin-top: 18px; display: flex; flex-direction: column; gap: 10px; max-width: 980px; }
  .export h2 { margin: 0; }
  .namingcard { margin-top: 18px; display: flex; flex-direction: column; gap: 10px; max-width: 980px; }
  .namingcard h2 { margin: 0; }
  .tree { list-style: none; padding-left: 4px; }
  .conflict { color: var(--warn, #c80); }
  .ecols { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(280px, 100%), 1fr)); gap: 16px; }
  .col { display: flex; flex-direction: column; gap: 8px; }
  .check { gap: 8px; }
  .path { word-break: break-all; }
  .err { color: var(--danger, #e66); }
  .eplan { background: var(--surface-2); border-radius: 10px; padding: 12px 14px; display: flex; flex-direction: column; gap: 6px; }
  .eplan ul { margin: 0; padding-left: 18px; }
  .mono { font-family: ui-monospace, monospace; }
  .tools { gap: 14px; align-items: end; margin: 6px 0 12px; flex-wrap: wrap; }
  .sugg { display: flex; flex-direction: column; gap: 6px; padding: 12px 14px; margin-bottom: 12px; }
  .srow { gap: 10px; align-items: center; }
  .mgrid { display: grid; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); gap: 8px; }
  .mtile { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; cursor: grab; }
  .mtile.dragging { opacity: .45; }
  .mimg { display: grid; place-items: center; width: 100%; aspect-ratio: 4 / 3; background: var(--surface-2); border: 0; padding: 0; cursor: pointer; color: var(--muted); }
  .mimg img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .mbar { display: flex; align-items: center; gap: 2px; padding: 4px 6px; }
  .mbar .no { min-width: 26px; color: var(--muted); }
  .mbar input { margin-left: auto; }
</style>
