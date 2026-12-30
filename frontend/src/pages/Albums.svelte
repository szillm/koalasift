<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Albums (Organize, step 2): virtual albums, stored by picture content. Nothing is moved.
  // List of albums; with ?id= the album (rename, delete, remove pictures). Pictures are added
  // from an event ("Create album") or with "Add to album" on a selection (folder view, event).
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api, thumbUrl } from '../lib/api.js'
  import { app, confirmDialog, toast } from '../lib/state.svelte.js'
  import { num } from '../lib/format.js'
  import { go, route } from '../lib/router.svelte.js'
  import Icon from '../components/Icon.svelte'
  import ActionBar from '../components/ActionBar.svelte'
  import JustifiedGrid from '../components/JustifiedGrid.svelte'
  import Lightbox from '../components/Lightbox.svelte'

  const id = $derived(route.params.id ? Number(route.params.id) : null)
  let list = $state(null)
  let album = $state(null)
  let open = $state(-1)
  let name = $state('')
  let editing = $state(false)
  const selected = new SvelteSet()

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
        <button class="btn danger" onclick={remove} data-testid="album-delete"><Icon name="close" size={18} />{t('albums.delete')}</button>
      </div>
      <ActionBar count={selected.size} onclear={() => selected.clear()}>
        <button class="btn" onclick={() => takeOut([...selected])} data-testid="album-take-out"><Icon name="close" size={18} />{t('albums.take_out')}</button>
      </ActionBar>
      {#if !album.items.length}
        <div class="empty"><Icon name="album" size={48} /><h2>{t('albums.empty_album')}</h2><p>{t('albums.empty_album_hint')}</p></div>
      {:else}
        <JustifiedGrid items={album.items} {selected} onopen={(i) => (open = i)} testid="album-tile" />
      {/if}
    {/if}
  </div>
  {#if album && open >= 0 && album.items[open]}
    <Lightbox items={album.items} bind:index={open} onclose={() => (open = -1)} />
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
    <section class="card later" data-testid="albums-export-soon">
      <Icon name="info" size={20} />
      <div class="small">{t(app.me?.nextcloud ? 'albums.export_soon' : 'albums.export_soon_plain')} <span class="tag">{t('nav.soon')}</span></div>
    </section>
  </div>
{/if}

<style>
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 14px; }
  .acard { display: flex; flex-direction: column; overflow: hidden; padding: 0; color: var(--text); }
  .acard:hover { text-decoration: none; border-color: var(--ks-muted); }
  .cover { aspect-ratio: 4 / 3; background: var(--surface-2); display: grid; place-items: center; color: var(--muted); }
  .cover img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .body { padding: 10px 12px 12px; }
  .title { font-weight: 600; }
  .back { display: inline-flex; align-items: center; gap: 4px; margin-bottom: 8px; }
  .edit input { flex: 1; min-width: 200px; font-size: 1.2rem; }
  .new { gap: 8px; }
  .later { display: flex; gap: 12px; align-items: center; margin-top: 18px; max-width: 760px; color: var(--text-2); }
  .tag { font-size: .75rem; background: var(--surface-3); color: var(--muted); padding: 1px 8px; border-radius: 999px; margin-left: 6px; }
</style>
