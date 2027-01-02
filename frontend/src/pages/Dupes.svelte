<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import AnalysisOff from '../components/AnalysisOff.svelte'
  import { DUPES, partOn } from '../lib/analysis.js'
  import { backupNote } from '../lib/backup.js'
  import { srcLabel, isPreserved } from '../lib/sources.svelte.js'
  import { personFilter } from '../lib/person.svelte.js'
  import { t } from '../lib/i18n.js'
  import { api, thumbUrl } from '../lib/api.js'
  import { app, confirmDialog, perform, toast } from '../lib/state.svelte.js'
  import { bytes, camera, clock, dateTime, num, resolution } from '../lib/format.js'
  import { folderLink, go } from '../lib/router.svelte.js'
  import Icon from '../components/Icon.svelte'
  import Lightbox from '../components/Lightbox.svelte'
  import DupeCompare from '../components/DupeCompare.svelte'
  import MediaFilter from '../components/MediaFilter.svelte'
  import { media, withMedia } from '../lib/media.svelte.js'
  import { scopeNote } from '../lib/media-scope.js'

  // a switched-off analysis (exact / similar): its tab is greyed out, the list shows the other kind
  const dOff = (m) => m !== 'all' && !partOn(DUPES[m])
  let mode = $state(!partOn('similar') ? 'exact' : !partOn('exact') ? 'similar' : 'all')
  let offPop = $state(null)
  let threshold = $state(null)
  let folder = $state('')
  let minSize = $state(2)
  let page = $state(0)
  const PAGE = 30
  let data = $state(null)
  let removeSets = $state({})   // group key -> array of ids marked for removal
  let lb = $state(null)
  let lbIndex = $state(0)
  let cmp = $state(-1)          // index of the group shown side by side (-1: none)
  let ruleKeep = $state('')
  let ruleRemove = $state('')
  let rulePreview = $state(null)
  let folders = $state([])
  let stats = $state(null)
  $effect(() => { app.dataVersion; api.get('/api/stats').then((s) => (stats = s)) })

  $effect(() => {
    if (threshold === null) api.get('/api/prefs').then((p) => (threshold = p.similar_threshold))
  })
  let loadSeq = 0
  let lastMedia = media.value
  $effect(() => { if (media.value !== lastMedia) { lastMedia = media.value; page = 0; rulePreview = null } })
  $effect(() => {
    app.dataVersion
    if (threshold === null) return
    const qs = new URLSearchParams({ mode, threshold, min_size: minSize, offset: page * PAGE, limit: PAGE })
    if (folder) qs.set('folder', folder)
    if (personFilter.id) qs.set('person', personFilter.id)
    if (media.value !== 'all') qs.set('media', media.value)
    const seq = ++loadSeq                       // a slower earlier answer must not overwrite a newer one
    api.get('/api/dupes?' + qs).then((r) => {
      if (seq !== loadSeq) return
      data = r
      const rs = {}
      for (const g of r.groups) rs[g.key] = g.ids.filter((i) => i !== g.keep && !g.protected?.includes(i))
      removeSets = rs
    })
  })
  $effect(() => {
    app.dataVersion
    api.get('/api/tree').then(async (r) => {
      // folder suggestions: library roots + first two levels with images
      const out = []
      for (const root of r.items) {
        out.push(root.path)
        const c = await api.get(`/api/tree?path=${encodeURIComponent(root.path)}`)
        for (const x of c.items) if (x.scanned) out.push(x.path)
      }
      folders = out
    })
  })

  function toggle(g, id) {
    if (g.protected?.includes(id)) return          // marked "keep": never removed
    const set = new Set(removeSets[g.key])
    if (set.has(id)) set.delete(id)
    else {
      if (set.size >= g.ids.length - 1) return // keep at least one
      set.add(id)
    }
    removeSets[g.key] = [...set]
  }
  function keepOnly(g, id) { removeSets[g.key] = g.ids.filter((i) => i !== id && !g.protected?.includes(i)) }

  async function applyGroups(groups) {
    const payload = groups.map((g) => ({ key: g.key, ids: g.ids, remove: removeSets[g.key] || [] })).filter((g) => g.remove.length)
    const n = payload.reduce((s, g) => s + g.remove.length, 0)
    if (!n) return
    if (groups.length > 1 && !(await confirmDialog(t('dupes.apply_page'), t('dupes.apply_confirm', { n, g: payload.length }) + scopeNote() + (await backupNote())))) return
    await perform((api) => api.post('/api/dupes/apply', { groups: payload }))
  }
  async function previewRule() {
    rulePreview = await api.post(withMedia('/api/dupes/rule/preview'), { threshold, mode, keep_folder: ruleKeep, remove_folder: ruleRemove })
  }
  async function applyRule() {
    if (!(await confirmDialog(t('dupes.rule_apply'), t('dupes.rule_result', { n: num(rulePreview.remove.length), g: num(rulePreview.groups.length), s: bytes(rulePreview.bytes) }) + scopeNote() + (await backupNote()), { danger: true }))) return
    await perform((api) => api.post(withMedia('/api/dupes/rule/apply'), { threshold, mode, keep_folder: ruleKeep, remove_folder: ruleRemove }))
    rulePreview = null
  }
  function openLb(g, i) { lb = g.items; lbIndex = i }
  // decisions of one group into the review basket (keep / remove columns), like in review mode
  async function toBasket(g) {
    const rm = removeSets[g.key] || []
    const keep = g.ids.filter((i) => !rm.includes(i))
    if (rm.length) await api.post('/api/bins/put', { ids: rm, bin: 'remove', source: 'dupes' })
    if (keep.length) await api.post('/api/bins/put', { ids: keep, bin: 'keep', source: 'dupes' })
    app.binsVersion++
    toast(t('bins.put_remove', { n: rm.length }), { kind: 'success', action: { label: t('bins.check'), run: () => go('basket') } })
  }
  async function cmpApply() {
    const g = data.groups[cmp]
    await applyGroups([g])
  }
  function cmpMove(d) {
    const n = data.groups.length
    if (cmp + d >= 0 && cmp + d < n) cmp += d
  }
  const pages = $derived(data ? Math.ceil(data.total / PAGE) : 0)
</script>

<div class="page">
  <div class="page-head">
    <div class="grow"><h1>{t('dupes.title')}</h1><div class="sub">{t('dupes.sub')}</div></div>
    <MediaFilter counts={data?.media_counts} />
  </div>

  <div class="card filters">
    <div class="tabs">
      {#each ['all', 'exact', 'similar'] as m}
        {#if dOff(m) || (m === 'all' && (dOff('exact') || dOff('similar')))}
          <button class="off" aria-disabled="true" title={m === 'all' ? '' : t('analysis.off', { name: t('analysis.name.' + DUPES[m]) })}
            onclick={() => (offPop = m === 'all' ? null : offPop === m ? null : m)} data-testid={`dupes-tab-${m}`} data-off="1">{t('dupes.mode.' + m)}</button>
        {:else}
        <button class:active={mode === m} onclick={() => { mode = m; page = 0 }} data-testid={`dupes-tab-${m}`}>{t('dupes.mode.' + m)}</button>
        {/if}
      {/each}
    </div>
    {#if offPop}<div class="offanchor"><AnalysisOff id={DUPES[offPop]} inline onclose={() => (offPop = null)} /></div>{/if}
    <label class="row">{t('dupes.threshold')}
      <input type="range" min="0" max="12" bind:value={threshold} onchange={() => (page = 0)} disabled={mode === 'exact'} />
      <b>{threshold}</b></label>
    <label class="row">{t('dupes.folder_filter')}
      <input type="text" list="ks-folders" bind:value={folder} onchange={() => (page = 0)} placeholder={t('dupes.folder_ph')} style="width: 280px" /></label>
    <label class="row">{t('dupes.min_size')}
      <select bind:value={minSize} onchange={() => (page = 0)}>
        {#each [2, 3, 4, 5] as n}<option value={n}>{n}</option>{/each}</select></label>
  </div>
  <datalist id="ks-folders">{#each folders as f}<option value={f}></option>{/each}</datalist>

  <details class="card rule">
    <summary><b>{t('dupes.rule_title')}</b> <span class="muted small">{t('dupes.rule_hint')}</span></summary>
    <div class="row wrap" style="margin-top: 12px">
      <label class="col">{t('dupes.rule_keep')}<input type="text" list="ks-folders" bind:value={ruleKeep} style="width: min(340px, 100%)" /></label>
      <label class="col">{t('dupes.rule_remove')}<input type="text" list="ks-folders" bind:value={ruleRemove} style="width: min(340px, 100%)" /></label>
      <button class="btn" onclick={previewRule} disabled={!ruleKeep || !ruleRemove}>{t('dupes.rule_preview')}</button>
    </div>
    {#if !ruleKeep || !ruleRemove}<div class="small muted">ⓘ {t('why.rule_folders')}</div>{/if}
    {#if rulePreview}
      <div class="rule-res">
        <p>{t('dupes.rule_result', { n: num(rulePreview.remove.length), g: num(rulePreview.groups.length), s: bytes(rulePreview.bytes) })}</p>
        {#if rulePreview.skipped_kept}<p class="small" data-testid="rule-kept">{t('dupes.rule_kept', { n: num(rulePreview.skipped_kept) })}</p>{/if}
        {#if rulePreview.preserved_note}<p class="small" data-testid="rule-preserved">{rulePreview.preserved_note}</p>{/if}
        {#if !rulePreview.remove.length && !rulePreview.preserved?.length}<p class="small muted">ⓘ {t('why.rule_nothing')}</p>{/if}
        <div class="rule-list">
          {#each rulePreview.remove.slice(0, 200) as f}<div class="path">{srcLabel(f.path)}</div>{/each}
          {#if rulePreview.remove.length > 200}<div class="muted small">{t('common.and_more', { n: rulePreview.remove.length - 200 })}</div>{/if}
        </div>
        <button class="btn danger" disabled={!rulePreview.remove.length && !rulePreview.preserved?.length} onclick={applyRule} data-testid="rule-apply">{t('dupes.rule_apply')}</button>
      </div>
    {/if}
  </details>

  {#if !data}
    <div class="empty">{t('common.loading')}</div>
  {:else if !data.total}
    <div class="empty" data-testid="dupes-empty">
      <Icon name="check" size={48} />
      <h2>{t('dupes.empty')}</h2>
      {#if folder || mode !== 'all' || minSize > 2}
        <p>{t('dupes.empty_filtered')}</p>
        <button class="btn" onclick={() => { folder = ''; mode = 'all'; minSize = 2; page = 0 }}>{t('dupes.reset_filters')}</button>
      {:else if stats}
        <p>{t('dupes.empty_hint', { n: num(stats.images) })}</p>
        <a class="btn" href="#/folders">{t('dupes.to_folders')}</a>
      {/if}
    </div>
  {:else}
    <div class="row wrap summary">
      <span>{t('dupes.summary', { g: num(data.total), f: num(data.files), s: bytes(data.savings) })}</span>
      <span class="spacer"></span>
      <button class="btn danger" onclick={() => applyGroups(data.groups)}>{t('dupes.apply_page')}</button>
    </div>
    {#each data.groups as g (g.key)}
      <div class="group card">
        <div class="ghead">
          <span class="badge neutral" data-testid="dupe-kind">{g.kind === 'exact' ? t('dupes.exact') : g.media === 'video' ? t('dupes.content_same') : t('dupes.similar', { d: g.max_distance })}</span>
          <span class="small muted">{t('dupes.why', { r: g.keep_reasons.join(', ') })}</span>
          <span class="spacer"></span>
          <span class="small muted">{bytes(g.savings)}</span>
          <button class="btn small" onclick={() => (cmp = data.groups.indexOf(g))} data-testid="dupe-compare-open">
            <Icon name="swap" size={16} />{t('dupes.compare')}</button>
          <button class="btn small danger" onclick={() => applyGroups([g])} disabled={!removeSets[g.key]?.length}
            title={!removeSets[g.key]?.length ? t('why.group_nothing') : ''}>{t('dupes.apply_group')}</button>
        </div>
        <div class="items">
          {#each g.items as f, i (f.id)}
            {@const rm = removeSets[g.key]?.includes(f.id)}
            <div class="it" class:rm class:keep={!rm}>
              <button class="thumb" onclick={() => openLb(g, i)}>
                <img src={thumbUrl(f)} alt="" loading="lazy" />
                {#if f.integrity !== 'ok'}<span class="badge neutral corner">{t('integrity.' + f.integrity)}</span>{/if}
                {#if f.media === 'video'}<span class="vbadge" data-testid="dupe-video"><Icon name="video" size={13} />{clock(f.duration)}</span>{/if}
                {#if g.best === f.id}<span class="bestb" title={g.best_reasons?.join(', ')} data-testid="dupe-best">★ {t('quality.best')}</span>{/if}
              </button>
              {#if g.best === f.id && g.best_reasons?.length}<div class="small muted bestwhy" data-testid="dupe-best-why">{g.best_reasons.join(', ')}</div>{/if}
              <div class="state">
                {#if g.protected?.includes(f.id)}
                  <span class="pill on kept" title={t('dupes.kept_hint')} data-testid="dupe-kept"><Icon name="shield" size={14} />{t('dupes.kept_marker')}</span>
                {:else}
                <button class="pill" class:on={!rm} onclick={() => toggle(g, f.id)}>
                  {#if rm}<Icon name="cleanup" size={14} />{isPreserved(f.path) ? t('preserve.skip') : t('dupes.remove_marker')}{:else}<Icon name="check" size={14} />{isPreserved(f.path) ? t('preserve.include') : t('dupes.keep_marker')}{/if}
                </button>
                {/if}
                <button class="btn ghost small" title={t('dupes.keep_only_title')} onclick={() => keepOnly(g, f.id)}>{t('dupes.keep_only')}</button>
              </div>
              <div class="path">{f.name}</div>
              <a class="path folder" href={folderLink(f.folder)} title={srcLabel(f.path)}>{srcLabel(f.folder)}</a>
              <div class="small meta">
                <span>{resolution(f)}</span>{#if f.media === 'video'}<span data-testid="dupe-duration">{t('videos.length', { d: clock(f.duration) })}</span>{/if}<span>{bytes(f.size)}</span>
                <span>{f.taken_at ? dateTime(f.taken_at) : t('dupes.no_date')}</span>
                <span>{camera(f) || t('dupes.no_exif')}</span>
                <span class="badge {f.role === 'backup' ? 'backup' : 'original'}">{t('common.role.' + f.role)}</span>
              </div>
            </div>
          {/each}
        </div>
      </div>
    {/each}
    {#if pages > 1}
      <div class="row pager">
        <button class="btn" disabled={page === 0} onclick={() => page--}><Icon name="left" size={18} /></button>
        <span>{t('common.page', { p: page + 1, n: pages })}</span>
        <button class="btn" disabled={page >= pages - 1} onclick={() => page++}><Icon name="right" size={18} /></button>
      </div>
    {/if}
  {/if}
</div>

{#if lb}
  <Lightbox items={lb} bind:index={lbIndex} onclose={() => (lb = null)} />
{/if}
{#if data && cmp >= 0 && data.groups[cmp]}
  {@const g = data.groups[cmp]}
  <DupeCompare group={g} removeSet={removeSets[g.key] || []} position={cmp + 1} total={data.groups.length}
    ontoggle={(id) => toggle(g, id)} onkeeponly={(id) => keepOnly(g, id)} onapply={cmpApply} onbasket={() => toBasket(g)}
    onclose={() => (cmp = -1)} onprev={() => cmpMove(-1)} onnext={() => cmpMove(1)} />
{/if}

<style>
  .tabs button.off { opacity: .5; cursor: not-allowed; }
  .offanchor { position: relative; }
  .bestb { position: absolute; left: 6px; top: 6px; background: rgba(245, 197, 66, .95); color: #222; font-size: .72rem; font-weight: 700; padding: 1px 7px; border-radius: 999px; }
  .bestwhy { text-align: center; }
  .filters { display: flex; flex-wrap: wrap; gap: 18px; align-items: center; margin-bottom: 12px; padding: 12px 16px; }
  .rule { margin-bottom: 16px; padding: 12px 16px; }
  .rule summary { cursor: pointer; }
  .col { display: flex; flex-direction: column; gap: 4px; }
  .rule-res { margin-top: 12px; display: flex; flex-direction: column; gap: 10px; align-items: flex-start; }
  .rule-list { max-height: 200px; overflow: auto; width: 100%; background: var(--bg-2); padding: 8px; border-radius: var(--radius-sm); }
  .summary { margin: 8px 0 12px; }
  .group { margin-bottom: 14px; padding: 14px; }
  .ghead { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; flex-wrap: wrap; }
  .items { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(230px, 100%), 1fr)); gap: 12px; }
  .it { display: flex; flex-direction: column; gap: 5px; padding: 8px; border-radius: var(--radius); border: 2px solid transparent; background: var(--bg-2); min-width: 0; }
  .it.keep { border-color: var(--green); }
  .it.rm { border-color: var(--red); opacity: .8; }
  .thumb { position: relative; border: none; padding: 0; background: #000; border-radius: 8px; height: 170px; cursor: zoom-in; overflow: hidden; }
  .thumb img { width: 100%; height: 100%; object-fit: contain; }
  .corner { position: absolute; top: 6px; left: 6px; }
  .vbadge { position: absolute; right: 6px; bottom: 6px; display: inline-flex; align-items: center; gap: 4px; background: rgba(0,0,0,.62);
    color: #fff; font-size: .74rem; font-weight: 600; padding: 1px 7px 1px 5px; border-radius: 999px; }
  .state { display: flex; align-items: center; gap: 6px; }
  .pill { display: inline-flex; align-items: center; gap: 5px; border: none; border-radius: 999px; padding: 4px 10px; cursor: pointer; font: inherit; font-size: .8rem;
    background: var(--red-soft); color: var(--red); }
  .pill.on { background: var(--green-soft); color: var(--green); }
  .pill.kept { cursor: default; }
  .folder { color: var(--muted); font-family: var(--mono); }
  .meta { display: flex; flex-wrap: wrap; gap: 4px 10px; color: var(--text-2); }
  .pager { justify-content: center; margin-top: 16px; }
</style>
