<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // "People" section of the info panel: faces found in this image with their person.
  // Loaded once per image id (cached until data changes); the section keeps its height while
  // loading, so nothing below it jumps, and it never disappears.
  import { untrack } from 'svelte'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app } from '../lib/state.svelte.js'

  let { file } = $props()
  const id = $derived(file?.id)          // a new list object with the same id does not reload
  let data = $state(null)
  let h = $state(0)                       // last rendered height, kept for the placeholder
  let reserved = $state(0)

  const cache = new Map()
  let cacheVersion = -1
  $effect(() => {
    const fid = id
    const v = app.dataVersion
    untrack(() => {
      if (v !== cacheVersion) { cache.clear(); cacheVersion = v }
      if (!fid) { data = null; return }
      const hit = cache.get(fid)
      if (hit) { data = hit; return }
      reserved = h
      data = null
      api.get(`/api/file/${fid}/faces`).then((r) => {
        cache.set(fid, r)
        if (id === fid) data = r
      }).catch(() => { if (id === fid) data = { scanned: false, items: [] } })
    })
  })
</script>

<div class="fi" data-testid="faces-info" bind:clientHeight={h} style={data ? '' : `min-height:${Math.max(reserved, 58)}px`}>
  <div class="h small muted">{t('people.in_image')}</div>
  {#if !data}
    <div class="ph" data-testid="faces-loading"><span></span><span></span></div>
  {:else if !data.scanned}
    <div class="small muted">{t('people.not_scanned')}</div>
  {:else if !data.items.length}
    <div class="small muted">{t('people.no_faces')}</div>
  {:else}
    <div class="list">
      {#each data.items as f (f.id)}
        {#if f.person_id}
          <a class="p" href={`#/person?id=${f.person_id}`}><img src={`/api/face/${f.id}.webp`} alt="" />
            <span>{f.name || t('people.unnamed')}</span>{#if f.mark === 'keep'}<span class="badge green">{t('people.mark.keep')}</span>{/if}</a>
        {:else}
          <span class="p muted"><img src={`/api/face/${f.id}.webp`} alt="" /><span>?</span></span>
        {/if}
      {/each}
    </div>
  {/if}
</div>

<style>
  .fi { margin-top: 14px; display: flex; flex-direction: column; gap: 8px; }
  .list { display: flex; flex-direction: column; gap: 6px; }
  .p { display: flex; align-items: center; gap: 8px; color: var(--text); font-size: .9rem; }
  .p img { width: 30px; height: 30px; border-radius: 50%; object-fit: cover; background: var(--surface-2); }
  .ph { display: flex; flex-direction: column; gap: 6px; }
  .ph span { display: block; height: 30px; border-radius: 15px; background: var(--surface-2); opacity: .6; }
  .ph span + span { width: 60%; }
</style>
