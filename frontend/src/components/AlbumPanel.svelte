<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Tab "Alben" of the right sidebar (review mode, Organize): every album with cover, number
  // and its shortcut (1-9, freely assignable), search, "+ New album", rename in place. Pictures
  // go into an album by click (the current picture or the selection), by drag and drop (pictures,
  // a selection or a whole event) or by the shortcut. A short note offers undo. Sorted-out
  // pictures are not put into albums (the note says how many were left out). Below, suggested
  // albums from events, places and persons: created only on "Anlegen" or when something is
  // dropped onto them.
  import { t } from '../lib/i18n.js'
  import { api, thumbUrl } from '../lib/api.js'
  import { app, toast } from '../lib/state.svelte.js'
  import { num } from '../lib/format.js'
  import Icon from './Icon.svelte'
  import { DRAG_EVENT, DRAG_TYPE, albumsTick, draggedEvent, draggedIds, addToAlbum, rememberAlbum } from '../lib/albums.svelte.js'

  let { ids = () => [], testid = 'album-panel' } = $props()

  let list = $state([])
  let proposals = $state([])
  let q = $state('')
  let creating = $state(false)
  let newName = $state('')
  let editing = $state(null)
  let editName = $state('')
  let over = $state(null)

  async function load() {
    try {
      list = (await api.get('/api/albums')).items
      proposals = (await api.get('/api/albums/proposals')).items
    } catch { /* not logged in or offline: the panel stays empty */ }
  }
  $effect(() => { app.dataVersion; albumsTick.v; load() })

  const shown = $derived(list.filter((a) => !q.trim() || a.name.toLowerCase().includes(q.trim().toLowerCase())))
  const slotOf = (a) => a.keyslot || null

  async function add(a, which = ids()) {
    if (!which.length) return
    await addToAlbum(a, which)
    rememberAlbum(a)
    load()
  }
  async function create() {
    const name = newName.trim()
    if (!name) return
    try {
      const r = await api.post('/api/albums', { name })
      creating = false; newName = ''
      const a = { id: r.id, name }
      const which = ids()
      if (which.length) await add(a, which)
      else { toast(t('albums.created', { name }), { kind: 'success' }); albumsTick.v++ }
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  function startEdit(a) { editing = a.id; editName = a.name }
  async function rename(a) {
    const name = editName.trim()
    editing = null
    if (!name || name === a.name) return
    try { await api.put(`/api/albums/${a.id}`, { name }); toast(t('albums.renamed', { name }), { kind: 'success' }); albumsTick.v++ }
    catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function setSlot(a, v) {
    try { await api.put(`/api/albums/${a.id}`, { keyslot: v ? Number(v) : null }); albumsTick.v++ }
    catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function takeProposal(p, which = null) {
    try {
      const r = await api.post('/api/albums/proposal', { kind: p.kind, key: p.key, name: p.name, ids: which || undefined })
      const left = r.skipped_ids?.length ? ' ' + t('sidebar.skipped_left', { n: num(r.skipped_ids.length) }) : ''
      toast(t('sidebar.proposal_created', { name: p.name, n: num(r.n) }) + left, { kind: 'success',
        action: { label: t('common.undo'), run: async () => { await api.del(`/api/albums/${r.id}`); albumsTick.v++ } } })
      albumsTick.v++
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function drop(e, target) {
    e.preventDefault()
    over = null
    const eid = draggedEvent(e)
    if (eid) {                                   // a whole event
      if (target.kind) { const r = await api.get(`/api/events/${eid}`); takeProposal(target, r.items.filter((f) => !f.skipped).map((f) => f.id)) }
      else { await addToAlbum(target, [], eid); rememberAlbum(target) }
      return
    }
    const which = draggedIds(e)
    if (!which.length) return
    if (target.kind) takeProposal(target, which)
    else add(target, which)
  }
  function dragover(e, key) {
    const types = [...(e.dataTransfer?.types || [])]
    if (!types.includes(DRAG_TYPE) && !types.includes(DRAG_EVENT)) return
    e.preventDefault()
    e.dataTransfer.dropEffect = 'copy'
    over = key
  }
</script>

<div class="ap" data-testid={testid}>
  <div class="row top">
    <input type="search" bind:value={q} placeholder={t('sidebar.search')} data-testid="ap-search" />
    <button class="btn small" onclick={() => { creating = true; newName = q.trim() }} data-testid="ap-new">+ {t('sidebar.new_album')}</button>
  </div>
  {#if creating}
    <div class="row">
      <!-- svelte-ignore a11y_autofocus -->
      <input type="text" bind:value={newName} autofocus placeholder={t('albums.new_name')} data-testid="ap-new-name"
        onkeydown={(e) => { e.stopPropagation(); if (e.key === 'Enter') create(); if (e.key === 'Escape') creating = false }} />
      <button class="btn small primary" onclick={create} disabled={!newName.trim()} data-testid="ap-new-save">{t('common.save')}</button>
    </div>
  {/if}
  <ul class="list" data-testid="ap-list">
    {#each shown as a (a.id)}
      <li class="alb" class:over={over === 'a' + a.id} data-testid="ap-album" data-id={a.id}
        ondragover={(e) => dragover(e, 'a' + a.id)} ondragleave={() => (over = null)} ondrop={(e) => drop(e, a)}>
        <button class="cover" onclick={() => add(a)} title={t('sidebar.add_here')} data-testid="ap-add">
          {#if a.cover_thumb}<img src={thumbUrl({ thumb: a.cover_thumb, sha256: a.cover })} alt="" loading="lazy" draggable="false" />{:else}<Icon name="album" size={18} />{/if}
        </button>
        <div class="meta">
          {#if editing === a.id}
            <!-- svelte-ignore a11y_autofocus -->
            <input type="text" bind:value={editName} autofocus data-testid="ap-rename-input"
              onkeydown={(e) => { e.stopPropagation(); if (e.key === 'Enter') rename(a); if (e.key === 'Escape') editing = null }} onblur={() => rename(a)} />
          {:else}
            <button class="name" onclick={() => add(a)} ondblclick={() => startEdit(a)} title={t('sidebar.add_here')} data-testid="ap-name">
              {#if slotOf(a)}<span class="key" data-testid="ap-key">{slotOf(a)}</span>{/if}{a.name}</button>
          {/if}
          <span class="small muted" data-testid="ap-n">{t('albums.n', { n: num(a.n) })}</span>
        </div>
        <select class="slot" value={slotOf(a) || ''} onchange={(e) => setSlot(a, e.target.value)} title={t('sidebar.key')} aria-label={t('sidebar.key')} data-testid="ap-slot">
          <option value="">–</option>{#each [1, 2, 3, 4, 5, 6, 7, 8, 9] as k}<option value={k}>{k}</option>{/each}
        </select>
        <button class="icon-btn" onclick={() => startEdit(a)} title={t('albums.rename')} aria-label={t('albums.rename')} data-testid="ap-rename"><Icon name="edit" size={14} /></button>
      </li>
    {:else}
      <li class="small muted" data-testid="ap-empty">{list.length ? t('sidebar.no_match') : t('sidebar.no_albums')}</li>
    {/each}
  </ul>
  {#if proposals.length}
    <div class="sec small" data-testid="ap-proposals-title">{t('sidebar.proposals')}</div>
    <div class="small muted">{t('sidebar.proposals_hint')}</div>
    <ul class="list" data-testid="ap-proposals">
      {#each proposals as p (p.kind + p.key)}
        <li class="alb prop" class:over={over === p.kind + p.key} data-testid="ap-proposal" data-kind={p.kind}
          ondragover={(e) => dragover(e, p.kind + p.key)} ondragleave={() => (over = null)} ondrop={(e) => drop(e, p)}>
          <span class="cover"><Icon name={p.kind === 'event' ? 'calendar' : p.kind === 'place' ? 'folder' : 'people'} size={16} /></span>
          <div class="meta"><span class="name">{p.name}</span>
            <span class="small muted">{t('sidebar.kind_' + p.kind)} · {t('albums.n', { n: num(p.n) })}</span></div>
          <button class="btn small" onclick={() => takeProposal(p)} data-testid="ap-proposal-take">{t('sidebar.take')}</button>
        </li>
      {/each}
    </ul>
  {/if}
</div>

<style>
  .ap { display: flex; flex-direction: column; gap: 8px; }
  .row { display: flex; gap: 6px; align-items: center; }
  .top input { flex: 1; min-width: 0; }
  .list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
  .alb { display: flex; align-items: center; gap: 8px; padding: 4px; border-radius: 8px; border: 1px dashed transparent; }
  .alb:hover { background: var(--surface-2); }
  .alb.over { border-color: var(--accent, #4a8); background: rgba(60, 170, 90, .12); }
  .cover { width: 40px; height: 40px; flex-shrink: 0; border-radius: 6px; overflow: hidden; background: var(--surface-3); border: 0; padding: 0;
    display: grid; place-items: center; cursor: pointer; color: var(--text-2); }
  .cover img { width: 100%; height: 100%; object-fit: cover; }
  .meta { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .name { background: none; border: 0; padding: 0; color: var(--text); font: inherit; text-align: left; cursor: pointer;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .key { display: inline-block; min-width: 1.3em; margin-right: 6px; padding: 0 4px; border-radius: 4px; background: var(--surface-3);
    font-size: .78rem; text-align: center; font-weight: 600; }
  .slot { width: 3.2em; font-size: .8rem; }
  .sec { margin-top: 8px; font-weight: 600; text-transform: uppercase; letter-spacing: .04em; color: var(--text-2); }
  .prop .cover { cursor: default; }
</style>
