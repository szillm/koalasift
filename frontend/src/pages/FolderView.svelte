<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import { go } from '../lib/router.svelte.js'
  import { untrack } from 'svelte'
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, perform, sameJSON, toast } from '../lib/state.svelte.js'
  import { route } from '../lib/router.svelte.js'
  import { bytes, num } from '../lib/format.js'
  import JustifiedGrid from '../components/JustifiedGrid.svelte'
  import Lightbox from '../components/Lightbox.svelte'
  import ActionBar from '../components/ActionBar.svelte'
  import AlbumPick from '../components/AlbumPick.svelte'
  import Icon from '../components/Icon.svelte'
  import { personFilter, withPerson } from '../lib/person.svelte.js'

  const path = $derived(route.params.path || '')
  const q = $derived(route.params.q || '')
  let recursive = $state(false)
  let items = $state([])
  let total = $state(0)
  let loading = $state(true)
  let open = $state(-1)
  const selected = new SvelteSet()

  $effect(() => {
    app.dataVersion
    const url = q ? `/api/files?q=${encodeURIComponent(q)}` : `/api/files?folder=${encodeURIComponent(path)}&recursive=${recursive}`
    loading = true
    personFilter.id
    api.get(withPerson(url)).then((r) => { if (!sameJSON(untrack(() => items), r.items)) items = r.items; total = r.total; loading = false })
  })

  const crumbs = $derived(path ? path.split('/').map((p, i, a) => ({ name: p, path: a.slice(0, i + 1).join('/') })) : [])
  const size = $derived(items.reduce((s, f) => s + f.size, 0))

  async function remove(ids) {
    await perform((api) => api.post('/api/actions/remove', { ids, reason: '@manual', source: 'manual' }), {
      onDone: () => { ids.forEach((i) => selected.delete(i)) },
    })
  }
  async function keep(ids) {
    await api.post('/api/actions/flag', { ids, flag: 'reviewed' })
    toast(t('folderview.marked_reviewed', { n: ids.length }), { kind: 'success' })
    selected.clear()
  }
</script>

<div class="page">
  <div class="page-head">
    <div class="grow">
      <h1>{q ? t('folderview.search_q', { q }) : t('folderview.title')}</h1>
      {#if !q}
        <div class="crumbs path">
          <a href="#/folders"><Icon name="folder" size={16} /></a>
          {#each crumbs as c, i}<span>/</span><a href={`#/folder?path=${encodeURIComponent(c.path)}`}>{c.name}</a>{/each}
        </div>
      {/if}
      <div class="sub">{num(total)} {t('common.images')} · {bytes(size)}</div>
    </div>
    {#if !q}<label class="row small"><input type="checkbox" bind:checked={recursive} />{t('common.recursive')}</label>{/if}
  </div>

  <div class="sticky-head">
  <ActionBar count={selected.size} onclear={() => selected.clear()}>
    <button class="btn success" onclick={() => keep([...selected])}><Icon name="check" size={18} />{t('common.keep')}</button>
    <button class="btn danger" onclick={() => remove([...selected])}><Icon name="cleanup" size={18} />{t('common.remove')}</button>
    <AlbumPick ids={[...selected]} />
    <button class="btn" onclick={() => go('similar', { ids: [...selected].join(',') })} data-testid="sel-similar"><Icon name="search" size={18} />{t('similar.find')}</button>
  </ActionBar>
  </div>

  {#if loading}
    <div class="empty">{t('common.loading')}</div>
  {:else if !items.length}
    <div class="empty">{t('folderview.empty')}</div>
  {:else}
    <JustifiedGrid {items} {selected} onopen={(i) => (open = i)} />
  {/if}
</div>

{#if open >= 0 && items[open]}
  <Lightbox {items} bind:index={open} onclose={() => (open = -1)}
    onremove={(f) => remove([f.id])} onkeep={(f) => keep([f.id])} />
{/if}

<style>
  .crumbs { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; margin-top: 6px; }
  .crumbs a { color: var(--text-2); }
</style>
