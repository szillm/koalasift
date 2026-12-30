<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // "Add to album" for a selection: pick an existing album or create a new one. Albums are
  // virtual (nothing is moved), see the Albums page.
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, toast } from '../lib/state.svelte.js'
  import { go } from '../lib/router.svelte.js'
  import Icon from './Icon.svelte'

  let { ids = [], ondone = null } = $props()
  let open = $state(false)
  let albums = $state([])
  let name = $state('')

  async function toggle() {
    open = !open
    if (open) albums = (await api.get('/api/albums')).items
  }
  function done(aid, label) {
    open = false
    name = ''
    toast(t('albums.added', { n: ids.length, name: label }), { kind: 'success',
      action: { label: t('albums.open'), run: () => go('albums', { id: aid }) } })
    app.dataVersion++
    ondone && ondone()
  }
  async function add(a) {
    try { await api.post(`/api/albums/${a.id}/items`, { add: ids }); done(a.id, a.name) }
    catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function create() {
    if (!name.trim()) return
    try { const r = await api.post('/api/albums', { name: name.trim(), ids }); done(r.id, name.trim()) }
    catch (e) { toast(e.message, { kind: 'error' }) }
  }
</script>

<div class="pick">
  <button class="btn" onclick={toggle} disabled={!ids.length} data-testid="album-pick"><Icon name="album" size={18} />{t('albums.add_to')}</button>
  {#if open}
    <div class="menu card" data-testid="album-pick-menu">
      {#each albums as a (a.id)}
        <button class="item" onclick={() => add(a)} data-testid="album-pick-item">{a.name} <span class="muted small">{a.n}</span></button>
      {/each}
      <div class="row new">
        <input type="text" bind:value={name} placeholder={t('albums.new_name')} onkeydown={(e) => e.key === 'Enter' && create()}
          data-testid="album-pick-new-name" />
        <button class="btn primary small" onclick={create} disabled={!name.trim()} data-testid="album-pick-new-save">{t('albums.create')}</button>
      </div>
    </div>
  {/if}
</div>

<style>
  .pick { position: relative; display: inline-block; }
  .menu { position: absolute; z-index: 30; top: calc(100% + 6px); right: 0; min-width: 260px; max-height: 340px; overflow-y: auto;
    display: flex; flex-direction: column; gap: 2px; padding: 8px; }
  .item { text-align: left; background: none; border: 0; color: var(--text); padding: 8px 10px; border-radius: 8px; cursor: pointer;
    display: flex; justify-content: space-between; gap: 10px; }
  .item:hover { background: var(--surface-2); }
  .new { gap: 6px; margin-top: 4px; }
  .new input { flex: 1; min-width: 0; }
</style>
