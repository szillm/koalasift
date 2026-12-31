<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Video hints in "Clean up" (shown on the suggestions page with the filter "Videos"; the
  // separate videos section is gone, old #/videos links lead here): all videos of the folder
  // selection, filtered by hint (very short, screen recording, forwarded WhatsApp clip,
  // duplicate / similar copy), played in the big view, decided via the shared review basket
  // like pictures.
  import { binKey } from '../lib/sources.svelte.js'
  import { storeSet } from '../lib/storage.js'
  import { untrack } from 'svelte'
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, sameJSON, toast } from '../lib/state.svelte.js'
  import { clock, num } from '../lib/format.js'
  import { go, route } from '../lib/router.svelte.js'
  import Icon from './Icon.svelte'
  import ActionBar from './ActionBar.svelte'
  import JustifiedGrid from './JustifiedGrid.svelte'
  import Lightbox from './Lightbox.svelte'

  const FILTERS = ['all', 'short', 'screen', 'whatsapp', 'similar']
  const stored = localStorage.getItem('ks-videos-filter')
  let filter = $state(FILTERS.includes(route.params.filter) ? route.params.filter : FILTERS.includes(stored) ? stored : 'all')
  let data = $state(null)
  let open = $state(-1)
  const selected = new SvelteSet()

  $effect(() => {
    app.dataVersion
    const f = filter
    storeSet('ks-videos-filter', f)
    api.get(`/api/videos?filter=${f}`).then((r) => {
      if (f !== filter) return
      const next = { ...r, _f: f }
      untrack(() => { if (!sameJSON(data, next)) data = next })
    })
  })
  function setFilter(f) { filter = f; selected.clear(); open = -1 }

  async function toBin(ids, bin) {
    if (!ids.length) return
    await api.post('/api/bins/put', { ids, bin, source: 'review' })
    toast(t(bin === 'keep' ? 'bins.put_keep' : 'bins.put_remove', { n: ids.length }),
      { kind: 'success', action: { label: t('bins.check'), run: () => go('basket') } })
    ids.forEach((i) => selected.delete(i))
    app.binsVersion++
  }
  async function lbDecide(f, bin) {
    await api.post('/api/bins/put', { ids: [f.id], bin, source: 'review' })
    app.binsVersion++
    f.bin = bin
    toast(t(bin === 'keep' ? 'bins.put_keep' : 'bins.put_remove', { n: 1 }), { kind: 'success' })
    if (open < data.items.length - 1) open++
  }
  const hintList = (h) => ['short', 'screen', 'whatsapp', 'similar'].filter((k) => h?.[k])
</script>

<section class="card vhints" data-testid="videos-page">
  <div class="vhead">
    <div class="grow"><h2>{t('videos.section')}</h2><div class="sub small muted">{t('videos.sub')}</div></div>
  </div>

  <div class="tabs" data-testid="videos-tabs">
    {#each FILTERS as f}
      <button class:active={filter === f} onclick={() => setFilter(f)} data-testid={`videos-tab-${f}`}>
        {t('videos.filter.' + f)}{#if data?.counts}{' · '}<span data-testid={`videos-count-${f}`}>{num(data.counts[f])}</span>{/if}</button>
    {/each}
  </div>
  <p class="small muted hint">{t('videos.hint.' + filter)}</p>

  <div class="sticky-head">
    <ActionBar count={selected.size} onclear={() => selected.clear()}>
      <button class="btn success" onclick={() => toBin([...selected], 'keep')} data-testid="videos-keep"><Icon name="check" size={18} />{t(binKey('keep', 'to'))}</button>
      <button class="btn danger" onclick={() => toBin([...selected], 'remove')} data-testid="videos-remove"><Icon name="cleanup" size={18} />{t(binKey('remove', 'to'))}</button>
    </ActionBar>
  </div>

  {#if !data}
    <div class="empty">{t('common.loading')}</div>
  {:else if !data.items.length}
    <div class="empty" data-testid="videos-empty"><Icon name="video" size={48} />
      <h2>{t(filter === 'all' ? 'videos.empty' : 'videos.empty_filter')}</h2>
      {#if filter === 'all'}<p>{t('videos.empty_hint')}</p>{/if}
    </div>
  {:else}
    <div class="row small muted bar">
      <span data-testid="videos-n">{t('videos.n', { n: num(data.total) })}</span>
      <span class="spacer"></span>
      {#if filter === 'similar'}<a class="btn small" href="#/dupes"><Icon name="dupes" size={16} />{t('videos.to_dupes')}</a>{/if}
      <button class="btn small" onclick={() => { selected.clear(); data.items.forEach((i) => selected.add(i.id)) }} data-testid="videos-all">{t('sugg.select_all')}</button>
    </div>
    <JustifiedGrid items={data.items} {selected} onopen={(i) => (open = i)} testid="video-tile" />
  {/if}
</section>

{#if data && open >= 0 && data.items[open]}
  <Lightbox items={data.items} bind:index={open} onclose={() => (open = -1)}
    onremove={(f) => lbDecide(f, 'remove')} onkeep={(f) => lbDecide(f, 'keep')}>
    {#snippet extra(f)}
      <div class="vinfo" data-testid="video-info">
        <div class="small"><b>{t('videos.length', { d: clock(f.duration) })}</b>{#if f.fps} · {num(Math.round(f.fps))} fps{/if}{#if f.codec} · {f.codec}{/if}</div>
        {#each hintList(f.hints) as k}<span class="badge neutral">{t('videos.filter.' + k)}</span>{/each}
        {#if f.bin}<div class="small muted">{t('bins.in_' + f.bin)}</div>{/if}
      </div>
    {/snippet}
  </Lightbox>
{/if}

<style>
  .vhints { margin-bottom: 16px; display: flex; flex-direction: column; gap: 8px; }
  .vhead h2 { margin: 0; }
  .hint { margin: 6px 0 12px; }
  .bar { margin-bottom: 8px; gap: 6px; }
  .vinfo { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .vinfo .small { width: 100%; }
</style>
