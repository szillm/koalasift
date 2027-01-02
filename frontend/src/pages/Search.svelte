<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Content search ("Strand", "Hund", "snow"): the local CLIP model compares the words with the
  // pictures (German words are translated on the server). Sorted by similarity, with the usual
  // filters; tiles can be dragged into albums. File names: link to the file name search.
  import { SvelteSet } from 'svelte/reactivity'
  import AnalysisOff from '../components/AnalysisOff.svelte'
  import { partOn } from '../lib/analysis.js'
  import { t, getLocale } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, toast } from '../lib/state.svelte.js'
  import { clock, num } from '../lib/format.js'
  import JobBox from '../components/JobBox.svelte'
  import { go, route } from '../lib/router.svelte.js'
  import { dragIds } from '../lib/albums.svelte.js'
  import { media } from '../lib/media.svelte.js'
  import Icon from '../components/Icon.svelte'
  import JustifiedGrid from '../components/JustifiedGrid.svelte'
  import Lightbox from '../components/Lightbox.svelte'
  import AlbumPanel from '../components/AlbumPanel.svelte'
  import Sheet from '../components/Sheet.svelte'
  import MediaFilter from '../components/MediaFilter.svelte'

  let q = $state(route.params.q || '')
  let year = $state('')
  let source = $state('')
  let kept = $state(false)
  let data = $state(null)
  let loading = $state(false)
  let open = $state(-1)
  const selected = new SvelteSet()
  const EXAMPLES = ['search.ex1', 'search.ex2', 'search.ex3', 'search.ex4']

  $effect(() => { if (route.params.q !== undefined && route.params.q !== q) q = route.params.q })
  $effect(() => {
    const qq = (route.params.q || '').trim()
    app.dataVersion; media.value; year; source; kept
    if (qq.length < 2) { data = null; api.get('/api/search/status').then((s) => (data = { items: [], total: 0, years: [], ...s })).catch(() => {}); return }
    loading = true
    const p = new URLSearchParams({ q: qq })
    if (media.value !== 'all') p.set('media', media.value)
    if (year) p.set('year', year)
    if (source) p.set('source', source)
    if (kept) p.set('kept', 'true')
    api.get('/api/search?' + p).then((r) => { data = r; selected.clear() })
      .catch((e) => toast(e.message, { kind: 'error' })).finally(() => (loading = false))
  })
  function submit(e) { e.preventDefault(); if (q.trim().length >= 2) go('search', { q: q.trim() }) }
  function tileDrag(e, f) { dragIds(e, selected.has(f.id) ? [...selected] : [f.id]) }
  async function embed() {
    try { await api.post('/api/search/embed', {}); toast(t('search.embed_started'), { kind: 'success' }) } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  const libs = $derived(app.me?.libraries || [])
  // video search: frame vectors are computed on request (job "videoframes", pausable)
  let vf = $state(null)
  $effect(() => { app.dataVersion; api.get('/api/videoframes/status').then((r) => (vf = r)).catch(() => {}) })
  async function videoFrames() {
    try { await api.post('/api/videoframes/start', {}); toast(t('search.videos_started'), { kind: 'success' }) } catch (e) { toast(e.message, { kind: 'error' }) }
  }
</script>

{#snippet badge(it)}
  <span class="score" data-testid="search-score">{Math.round(it.score * 100)}</span>
  {#if it.at != null}<span class="at" data-testid="search-at" title={t('search.video_at', { t: clock(it.at) })}>▶ {clock(it.at)}</span>{/if}
{/snippet}

<div class="page" data-testid="search-page">
  <div class="page-head">
    <div><h1>{t('search.title')}</h1>
      <div class="sub" data-testid="search-sub">
        {#if loading}{t('common.loading')}{:else if data?.q}{t('search.sub', { n: num(data.total), q: data.q })}{:else}{t('search.hint')}{/if}
      </div></div>
    {#if data?.q}<MediaFilter counts={data.media_counts} keys={false} />{/if}
  </div>
  {#if !partOn('clip')}<AnalysisOff id="clip" />{/if}
  <form class="card sform" onsubmit={submit}>
    <Icon name="search" size={20} />
    <input type="search" bind:value={q} placeholder={t('search.placeholder')} data-testid="search-input" />
    <button class="btn primary" type="submit" data-testid="search-go">{t('search.go')}</button>
    <select bind:value={year} data-testid="search-year" aria-label={t('search.year')}>
      <option value="">{t('search.all_years')}</option>
      {#each data?.years || [] as y}<option value={y}>{y}</option>{/each}
    </select>
    {#if libs.length > 1}
      <select bind:value={source} data-testid="search-source" aria-label={t('search.source')}>
        <option value="">{t('search.all_sources')}</option>
        {#each libs as l}<option value={l.prefix}>{l.name}</option>{/each}
      </select>
    {/if}
    <label class="chk"><input type="checkbox" bind:checked={kept} data-testid="search-kept" />{t('search.kept')}</label>
  </form>
  {#if data && !data.models}
    <div class="card warn" data-testid="search-no-model">{t('search.no_model')} <a href="#/settings" class="lnk">{t('search.to_settings')}</a></div>
  {:else if data && data.missing}
    <div class="card info" data-testid="search-missing">{t('search.missing', { n: num(data.missing) })}
      <button class="btn small" onclick={embed} data-testid="search-embed">{t('search.embed')}</button></div>
  {/if}
  {#if vf?.models && vf.todo}
    <div class="card info small" data-testid="search-videos">{t('search.videos_todo', { n: num(vf.todo) })}
      <label class="small">{t('search.videos_step')}
        <select value={String(vf.step ?? 3)} onchange={(e) => api.put('/api/prefs', { video_frame_step: Number(e.currentTarget.value) }).catch(() => {})}
          data-testid="search-videos-step">{#each ['2', '3', '5'] as s}<option value={s}>{s} s</option>{/each}</select></label>
      <button class="btn small" onclick={videoFrames} data-testid="search-videos-start">{t('search.videos_start')}</button>
      <JobBox kinds={['videoframes']} /></div>
  {/if}
  {#if data?.tag}<div class="small muted" data-testid="search-tag">{t('search.tag_hint', { tag: getLocale() === 'de' ? data.tag.de : data.tag.key })}</div>{/if}
  {#if data?.q && data.prompt}<div class="small muted" data-testid="search-prompt">{t('search.prompt', { p: data.prompt })}</div>{/if}
  {#if data?.q && !data.total && !loading}
    <div class="empty" data-testid="search-empty"><Icon name="search" size={48} /><h2>{t('search.none')}</h2>
      <p>{t('search.none_hint')}</p>
      <button class="btn" onclick={() => go('folder', { q: data.q })} data-testid="search-by-name">{t('search.by_name')}</button></div>
  {:else if !data?.q}
    <div class="examples">
      {#each EXAMPLES as ex}<button class="chip" onclick={() => go('search', { q: t(ex) })} data-testid="search-example">{t(ex)}</button>{/each}
    </div>
  {:else if data}
    <div class="slayout">
      <div>
        <JustifiedGrid items={data.items} {selected} onopen={(i) => (open = i)} testid="search-tile" ondragstart={tileDrag} groupByDate={false} {badge} />
        <p class="small muted"><button class="linkbtn" onclick={() => go('folder', { q: data.q })} data-testid="search-by-name">{t('search.by_name')}</button></p>
      </div>
      <Sheet label={t('nav.albums')} testid="search-albums" cls="card sside">
        {#if selected.size}<button class="btn" onclick={() => go('similar', { ids: [...selected].join(',') })} data-testid="sel-similar"><Icon name="search" size={18} />{t('similar.find_n', { n: selected.size })}</button>{/if}
        <AlbumPanel ids={() => [...selected]} /></Sheet>
    </div>
  {/if}
</div>
{#if data && open >= 0 && data.items[open]}
  <Lightbox items={data.items} bind:index={open} onclose={() => (open = -1)} albums />
{/if}

<style>
  .sform { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; padding: 10px 14px; margin-bottom: 10px; }
  .sform input[type=search] { flex: 1; min-width: 220px; }
  .chk { display: inline-flex; gap: 6px; align-items: center; }
  .info, .warn { padding: 10px 14px; margin-bottom: 10px; display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  .warn { border-color: var(--amber, #c90); }
  .lnk { margin-left: auto; }
  .examples { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 14px; }
  .chip { border: 1px solid var(--border); background: var(--surface); color: var(--text); border-radius: 999px; padding: 6px 14px; cursor: pointer; }
  .chip:hover { border-color: var(--accent); }
  .at { position: absolute; left: 6px; bottom: 6px; font-size: .72rem; padding: 1px 6px; border-radius: 999px; background: rgba(0, 0, 0, .7); color: #fff; }
  .score { position: absolute; right: 6px; top: 6px; font-size: .7rem; padding: 1px 6px; border-radius: 999px; background: rgba(0, 0, 0, .6); color: #fff; }
  .slayout { display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 14px; align-items: start; }
  :global(.sside) { position: sticky; top: 10px; padding: 12px; }
  .linkbtn { background: none; border: none; color: var(--accent); cursor: pointer; padding: 0; }
  @media (max-width: 900px) { .slayout { grid-template-columns: 1fr; } }
</style>
