<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // "More like this": pictures whose CLIP vector is close to one picture, or to the mean of
  // several ("more of this kind"). Slider for the similarity; results can be dragged into albums,
  // added with "Zu Album hinzufügen…" or collected as junk (into the shared basket, nothing moves).
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api, thumbUrl } from '../lib/api.js'
  import { app, toast } from '../lib/state.svelte.js'
  import { num } from '../lib/format.js'
  import { go, route } from '../lib/router.svelte.js'
  import { dragIds } from '../lib/albums.svelte.js'
  import { media } from '../lib/media.svelte.js'
  import { storeSet } from '../lib/storage.js'
  import Icon from '../components/Icon.svelte'
  import JustifiedGrid from '../components/JustifiedGrid.svelte'
  import Lightbox from '../components/Lightbox.svelte'
  import AlbumPanel from '../components/AlbumPanel.svelte'
  import Sheet from '../components/Sheet.svelte'
  import AlbumPick from '../components/AlbumPick.svelte'
  import ActionBar from '../components/ActionBar.svelte'
  import MediaFilter from '../components/MediaFilter.svelte'

  const ids = $derived((route.params.ids || '').split(',').map((x) => parseInt(x, 10)).filter((x) => x > 0))
  let min = $state(Number(route.params.min || localStorage.getItem('ks-similar-min') || 0.8))
  let data = $state(null)
  let loading = $state(false)
  let open = $state(-1)
  const query = $derived(data?.query_items || [])
  const selected = new SvelteSet()
  let timer = null

  $effect(() => {
    const list = ids
    app.dataVersion; media.value
    const m = min
    if (!list.length) { data = null; return }
    clearTimeout(timer)
    timer = setTimeout(() => {          // the control: ask once it rests
      loading = true
      const p = new URLSearchParams({ ids: list.join(','), min_sim: String(m), limit: '500' })
      if (media.value !== 'all') p.set('media', media.value)
      api.get('/api/similar?' + p).then((r) => { data = r; selected.clear() })
        .catch((e) => toast(e.message, { kind: 'error' })).finally(() => (loading = false))
    }, 250)
  })
  $effect(() => { storeSet('ks-similar-min', String(min)) })
  function tileDrag(e, f) { dragIds(e, selected.has(f.id) ? [...selected] : [f.id]) }
  function moreOfSelection() { if (selected.size) go('similar', { ids: [...selected].join(','), min: String(min) }) }
  async function asJunk() {
    const list = [...selected]
    if (!list.length) return
    await api.post('/api/bins/put', { ids: list, bin: 'remove', source: 'similar' })
    toast(t('bins.put_remove', { n: list.length }), { kind: 'success', action: { label: t('bins.check'), run: () => go('basket') } })
    selected.clear()
    app.binsVersion++
    app.dataVersion++
  }
</script>

{#snippet badge(it)}
  <span class="score" data-testid="similar-score">{Math.round(it.score * 100)}</span>
{/snippet}

<div class="page" data-testid="similar-page">
  <div class="page-head">
    <div><h1>{t('similar.title')}</h1>
      <div class="sub" data-testid="similar-sub">
        {#if !ids.length}{t('similar.hint')}{:else if loading && !data}{t('common.loading')}{:else if data}{t('similar.sub', { n: num(data.total), q: num(data.query) })}{/if}
      </div></div>
    {#if data}<MediaFilter counts={null} keys={false} />{/if}
  </div>
  {#if ids.length}
    <div class="card qbar">
      <div class="qthumbs" data-testid="similar-query">
        {#each query as f (f.id)}{#if thumbUrl(f)}<img src={thumbUrl(f)} alt="" title={f.name} />{/if}{/each}
        {#if ids.length > query.length}<span class="small muted">+{ids.length - query.length}</span>{/if}
      </div>
      <label class="simctl">
        <span class="small">{t('similar.min')}: <b data-testid="similar-min-value">{Math.round(min * 100)} %</b></span>
        <input type="range" min="0.5" max="0.98" step="0.01" bind:value={min} data-testid="similar-min" />
        <span class="small muted">{t('similar.min_hint')}</span>
      </label>
    </div>
    {#if data?.missing}<div class="card info small" data-testid="similar-missing">{t('similar.missing', { n: num(data.missing) })}</div>{/if}
  {/if}
  {#if !ids.length}
    <div class="empty"><Icon name="search" size={48} /><p>{t('similar.empty_hint')}</p></div>
  {:else if data && !data.total && !loading}
    <div class="empty" data-testid="similar-empty"><Icon name="search" size={48} /><h2>{t('similar.none')}</h2><p>{t('similar.none_hint')}</p></div>
  {:else if data}
    <ActionBar count={selected.size} onclear={() => selected.clear()}>
      <AlbumPick ids={[...selected]} ondone={() => selected.clear()} />
      <button class="btn" onclick={moreOfSelection} data-testid="similar-more">{t('similar.more_of_selection')}</button>
      <button class="btn danger" onclick={asJunk} data-testid="similar-junk"><Icon name="cleanup" size={18} />{t('similar.as_junk')}</button>
    </ActionBar>
    <div class="slayout">
      <div>
        <JustifiedGrid items={data.items} {selected} onopen={(i) => (open = i)} testid="similar-tile" ondragstart={tileDrag} groupByDate={false} {badge} />
      </div>
      <Sheet label={t('nav.albums')} testid="similar-albums" cls="card sside"><AlbumPanel ids={() => [...selected]} /></Sheet>
    </div>
  {/if}
</div>
{#if data && open >= 0 && data.items[open]}
  <Lightbox items={data.items} bind:index={open} onclose={() => (open = -1)} albums />
{/if}

<style>
  .qbar { display: flex; gap: 16px; align-items: center; flex-wrap: wrap; padding: 10px 14px; margin-bottom: 10px; }
  .qthumbs { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  .qthumbs img { width: 56px; height: 56px; object-fit: cover; border-radius: 8px; border: 1px solid var(--border); }
  .simctl { display: flex; flex-direction: column; gap: 4px; flex: 1; min-width: min(220px, 100%); }
  .simctl input { width: 100%; min-height: 32px; }
  .info { padding: 8px 12px; margin-bottom: 10px; }
  .score { position: absolute; right: 6px; top: 6px; font-size: .7rem; padding: 1px 6px; border-radius: 999px; background: rgba(0, 0, 0, .6); color: #fff; }
  .slayout { display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 14px; align-items: start; }
  :global(.sside) { position: sticky; top: 10px; padding: 12px; }
  @media (max-width: 900px) { .slayout { grid-template-columns: 1fr; } :global(.sside) { position: static; } }
</style>
