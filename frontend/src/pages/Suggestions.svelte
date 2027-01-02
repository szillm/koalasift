<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import { binKey } from '../lib/sources.svelte.js'
  import { storeSet } from '../lib/storage.js'
  import { untrack } from 'svelte'
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, confirmDialog, jobBusyReason, sameJSON, toast } from '../lib/state.svelte.js'
  import Why from '../components/Why.svelte'
  import { duration, num } from '../lib/format.js'
  import { go, route } from '../lib/router.svelte.js'
  import { personFilter, withPerson } from '../lib/person.svelte.js'
  import Icon from '../components/Icon.svelte'
  import MediaFilter from '../components/MediaFilter.svelte'
  import VideoHints from '../components/VideoHints.svelte'
  import { media, withMedia } from '../lib/media.svelte.js'
  import JobBox from '../components/JobBox.svelte'
  import ActionBar from '../components/ActionBar.svelte'
  import JustifiedGrid from '../components/JustifiedGrid.svelte'
  import Lightbox from '../components/Lightbox.svelte'
  import SensitivePanel from '../components/SensitivePanel.svelte'
  import UncertainPanel from '../components/UncertainPanel.svelte'
  import AnalysisOff from '../components/AnalysisOff.svelte'
  import { SUGG, partOn } from '../lib/analysis.js'

  const CATS = ['meme', 'screenshot', 'greeting', 'document', 'poor', 'failed', 'whatsapp']
  const ALLCATS = [...CATS, 'sensitive', 'unsure']  // sensitive pictures, uncertain cases: own panels
  const LEARN = ['meme', 'screenshot', 'greeting', 'document', 'poor', 'failed']   // decisions here teach the detection
  const LEVELS = ['certain', 'suspect']
  const FAIL_KEYS = ['fail_blur_certain', 'fail_blur_suspect', 'fail_dark_certain', 'fail_dark_suspect',
    'fail_bright_certain', 'fail_bright_suspect', 'fail_flat', 'fail_edge']
  const SUBS = ['meme', 'screenshot', 'photo_nofaces', 'photo_people']
  const stored = localStorage.getItem('ks-sugg-cat')
  // tabs whose analysis is switched off are greyed out (a hint shows the way to the settings)
  const catOff = (c) => !partOn(SUGG[c])
  const firstOn = () => ALLCATS.find((c) => !catOff(c)) || 'meme'
  let cat = $state(ALLCATS.includes(route.params.cat) && !catOff(route.params.cat) ? route.params.cat
    : ALLCATS.includes(stored) && !catOff(stored) ? stored : firstOn())
  let offPop = $state(null)
  let sub = $state(SUBS.includes(route.params.sub) ? route.params.sub : '')
  let level = $state(LEVELS.includes(route.params.level) ? route.params.level : '')   // failed shots: certain | suspect
  let failTh = $state(null)
  // WhatsApp cluster without sub filter: grouped by sub group (items come sorted by group)
  const groups = $derived.by(() => {
    if (!data || cat !== 'whatsapp' || sub) return null
    const out = []
    data.items.forEach((it, i) => {
      if (!out.length || out[out.length - 1].sub !== it.sub) out.push({ sub: it.sub, start: i, items: [] })
      out[out.length - 1].items.push(it)
    })
    return out
  })
  let data = $state(null)
  let status = $state(null)
  let open = $state(-1)
  const selected = new SvelteSet()
  const job = $derived(app.job)
  const busy = $derived(job && ['queued', 'running', 'paused'].includes(job.status))
  const startWhy = $derived.by(() => {
    if (!status) return null
    if (busy) return { text: jobBusyReason(t) }
    if (!status.folders_selected) return { text: t('why.no_folders'), href: '#/folders', link: t('why.to_folders') }
    if (!status.images_in_scope) return { text: t('why.not_scanned'), href: '#/folders', link: t('why.to_folders') }
    if (!status.to_process) return { text: t('why.ai_done', { n: num(status.done) }), href: '#/folders', link: t('why.more_folders') }
    if (!status.models) return { text: t('why.ai_no_model'), action: t('why.load_now'), onaction: loadModels }
    return null
  })

  $effect(() => { app.dataVersion; api.get('/api/suggest/status').then((r) => (status = r)) })
  $effect(() => {
    app.dataVersion
    personFilter.id
    const mv = media.value
    const c = cat, sb = cat === 'whatsapp' ? sub : '', lv = cat === 'failed' ? level : ''
    storeSet('ks-sugg-cat', c)
    if (c === 'sensitive' || c === 'unsure') return
    // read `data` untracked: this effect sets it, tracking it made every answer trigger the next request
    untrack(() => { if (data && data._cat !== c) data = null })   // same tab, other sub group: keep the old list until the new one is there
    api.get(withMedia(withPerson(`/api/suggest?cat=${c}&sub=${sb}&level=${lv}`))).then((r) => {
      if (c !== cat || sb !== (cat === 'whatsapp' ? sub : '') || lv !== (cat === 'failed' ? level : '') || mv !== media.value) return
      const next = { ...r, _cat: c }
      untrack(() => { if (!sameJSON(data, next)) data = next })   // unchanged answer: keep the objects (no re-render)
    })
  })
  let lastMedia = media.value
  $effect(() => { if (media.value !== lastMedia) { lastMedia = media.value; untrack(() => { selected.clear(); open = -1 }) } })
  function setCat(c) { cat = c; sub = ''; level = ''; selected.clear(); open = -1 }
  function setSub(x) { sub = x; selected.clear(); open = -1 }
  function setLevel(x) { level = x; selected.clear(); open = -1 }
  $effect(() => {
    if (cat === 'failed' && !failTh) {
      api.get('/api/prefs').then((p) => { failTh = Object.fromEntries(FAIL_KEYS.map((k) => [k, p[k]])) })
    }
  })
  async function saveFail() {
    try {
      await api.put('/api/prefs', Object.fromEntries(FAIL_KEYS.map((k) => [k, Number(failTh[k])])))
      toast(t('sugg.fail.saved'), { kind: 'success' })
      app.dataVersion++
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function resetFail() {
    const d = { fail_blur_certain: 6, fail_blur_suspect: 12, fail_dark_certain: 0.92, fail_dark_suspect: 0.75,
      fail_bright_certain: 0.8, fail_bright_suspect: 0.5, fail_flat: 7, fail_edge: 0.3 }
    failTh = d
    await saveFail()
  }

  async function loadModels() {
    const ok = await confirmDialog(t('sugg.models_title'), t('sugg.models_confirm', { mb: status.model_mb, url: status.model_url }),
      { okLabel: t('people.models_load') })
    if (!ok) return
    try { await api.post('/api/suggest/models') } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function start() {
    const s = await api.get('/api/suggest/status')
    status = s
    if (!s.to_process) { toast(t('sugg.nothing_to_do'), { kind: 'warn' }); return }
    const ok = await confirmDialog(t('sugg.start'), t('sugg.start_confirm', { n: num(s.to_process), t: duration(s.seconds) }) +
      (s.rate_assumed ? `\n(${t('scan.assumed')})` : ''), { okLabel: t('sugg.start') })
    if (!ok) return
    try { await api.post('/api/suggest/start') } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  // decisions go into the shared review basket, checked and carried out there
  async function toBin(ids, bin) {
    if (!ids.length) return
    await api.post('/api/bins/put', { ids, bin, source: 'suggestion', learn: LEARN.includes(cat) ? cat : '' })
    toast(t(bin === 'keep' ? 'bins.put_keep' : 'bins.put_remove', { n: ids.length }),
      { kind: 'success', action: { label: t('bins.check'), run: () => go('basket') } })
    ids.forEach((i) => selected.delete(i))
    app.binsVersion++
    app.dataVersion++
  }
  // in the big view: decide and stay at the same position (the list shrinks)
  async function lbDecide(f, bin) {
    await api.post('/api/bins/put', { ids: [f.id], bin, source: 'suggestion', learn: LEARN.includes(cat) ? cat : '' })
    app.binsVersion++
    drop(f)
  }
  // "not this category": only an example for the learning detection, nothing goes into a bin
  async function notCat(list) {
    if (!list.length || !LEARN.includes(cat)) return
    let queued = false
    for (const f of list) {
      const r = await api.post('/api/learn/example', { id: f.id, category: cat, positive: false })
      queued = queued || !!r.queued
    }
    toast(t('learn.not_done', { n: list.length, cat: t('sugg.cat.' + cat) }) + (queued ? ' · ' + t('learn.auto_training') : ''), { kind: 'success' })
    list.forEach((f) => { selected.delete(f.id); drop(f) })
  }
  function drop(f) {
    const i = data.items.findIndex((x) => x.id === f.id)
    if (i >= 0) { data.items.splice(i, 1); data.total--; if (data.counts[cat] != null) data.counts[cat]-- }
    if (!data.items.length) open = -1
    else if (open >= data.items.length) open = data.items.length - 1
  }
</script>

<svelte:window onkeydown={(e) => {
  if (open < 0 || !data?.items?.[open] || !LEARN.includes(cat) || e.target?.closest?.('input, textarea, select')) return
  if (e.key === 'n' || e.key === 'N') { e.preventDefault(); notCat([data.items[open]]) }
}} />

<div class="page">
  <div class="page-head">
    <div class="grow"><h1>{t('sugg.title')}</h1><div class="sub">{t('sugg.sub')}</div></div>
    <MediaFilter counts={data?.media_counts} />
  </div>
  {#if media.value === 'video'}<VideoHints />{/if}

  <div class="layout">
    <div class="leftcol">
      <div class="tabs cats" data-testid="sugg-tabs">
        {#each CATS as c}
          {#if catOff(c)}
            <button class="off" aria-disabled="true" title={t('analysis.off', { name: t('analysis.name.' + SUGG[c]) })}
              onclick={() => (offPop = offPop === c ? null : c)} data-testid={`sugg-tab-${c}`} data-off="1">{t('sugg.cat.' + c)}</button>
          {:else}
          <button class:active={cat === c} onclick={() => setCat(c)} data-testid={`sugg-tab-${c}`}>
            {t('sugg.cat.' + c)}{#if data?.counts} · {num(data.counts[c])}{/if}</button>
          {/if}
        {/each}
        {#each [['sensitive', 'sugg.cat.sensitive'], ['unsure', 'learn.tab']] as [c, label]}
          {#if catOff(c)}
            <button class="off" aria-disabled="true" title={t('analysis.off', { name: t('analysis.name.' + SUGG[c]) })}
              onclick={() => (offPop = offPop === c ? null : c)} data-testid={`sugg-tab-${c}`} data-off="1">{t(label)}</button>
          {:else}
            <button class:active={cat === c} onclick={() => setCat(c)} data-testid={`sugg-tab-${c}`}>{t(label)}</button>
          {/if}
        {/each}
      </div>
      {#if offPop}<div class="offanchor"><AnalysisOff id={SUGG[offPop]} inline onclose={() => (offPop = null)} /></div>{/if}
      {#if catOff(cat)}
        <AnalysisOff id={SUGG[cat]} />
      {:else}
      {#if cat === 'sensitive'}
        <SensitivePanel />
      {:else if cat === 'unsure'}
        <UncertainPanel />
      {:else}
      <p class="small muted hint">{t('sugg.hint.' + cat)}</p>
      {#if cat === 'whatsapp' && data?.wa_counts}
        <div class="row wrap subs" data-testid="wa-subs">
          <button class="chip" class:active={!sub} onclick={() => setSub('')}>{t('sugg.wa.all')} · {num(data.counts.whatsapp)}</button>
          {#each SUBS as x}
            <button class="chip" class:active={sub === x} onclick={() => setSub(x)} data-testid={`wa-sub-${x}`}>{t('sugg.wa.sub.' + x)} · {num(data.wa_counts[x])}</button>
          {/each}
          <span class="spacer"></span>
          <a class="btn small" href={`#/review?cat=whatsapp${sub ? '&sub=' + sub : ''}`} data-testid="wa-review"><Icon name="review" size={16} />{t('sugg.wa.review')}</a>
        </div>
      {/if}
      {#if cat === 'failed' && data?.counts}
        <div class="row wrap subs" data-testid="fail-levels">
          <button class="chip" class:active={!level} onclick={() => setLevel('')} data-testid="fail-level-all">{t('sugg.wa.all')} · {num(data.counts.failed)}</button>
          {#each LEVELS as x}
            <button class="chip" class:active={level === x} onclick={() => setLevel(x)} data-testid={`fail-level-${x}`}>{t('sugg.fail.' + x)} · {num(data.counts['failed_' + x])}</button>
          {/each}
        </div>
      {/if}
      <ActionBar count={selected.size} onclear={() => selected.clear()}>
        <button class="btn success" onclick={() => toBin([...selected], 'keep')} data-testid="sugg-keep"><Icon name="check" size={18} />{t(binKey('keep', 'to'))}</button>
        <button class="btn danger" onclick={() => toBin([...selected], 'remove')} data-testid="sugg-remove"><Icon name="cleanup" size={18} />{t(binKey('remove', 'to'))}</button>
        {#if LEARN.includes(cat)}<button class="btn" onclick={() => notCat(data.items.filter((i) => selected.has(i.id)))} data-testid="sugg-not" title={t('learn.not_title')}>{t('learn.not_cat', { cat: t('sugg.cat.' + cat) })}</button>{/if}
      </ActionBar>
      {#if !data}
        <div class="empty">{t('common.loading')}</div>
      {:else if !data.items.length}
        <div class="empty" data-testid="sugg-empty"><Icon name="suggestions" size={48} />
          <h2>{t('sugg.empty')}</h2>
          {#if !data.classified}<p>{t('sugg.empty_hint')}</p>{/if}
        </div>
      {:else}
        <div class="row small muted bar">
          <span>{t('sugg.n', { n: num(data.total) })}</span>
          {#if data.counts.protected}<span>· {t('sugg.protected', { n: num(data.counts.protected) })}</span>{/if}
          {#if data.counts.in_basket}<span>· <a href="#/basket">{t('sugg.in_basket', { n: num(data.counts.in_basket) })}</a></span>{/if}
          <span class="spacer"></span>
          <button class="btn small" onclick={() => { selected.clear(); data.items.forEach((i) => selected.add(i.id)) }}>{t('sugg.select_all')}</button>
        </div>
        {#if groups}
          {#each groups ?? [] as g (g.sub)}
            <h3 class="grp" data-testid={`wa-group-${g.sub}`}>{t('sugg.wa.sub.' + g.sub)} <span class="muted small">{num(g.items.length)}</span></h3>
            <JustifiedGrid items={g.items} {selected} groupByDate={false} onopen={(i) => (open = g.start + i)}>
              {#snippet badge(it)}{#if it.likely}<span class="score" title={t('sugg.wa.likely')}>?</span>{/if}{/snippet}
            </JustifiedGrid>
          {/each}
        {:else}
          <JustifiedGrid items={data?.items ?? []} {selected} groupByDate={false} onopen={(i) => (open = i)}>
            {#snippet badge(it)}{#if it.level}<span class="score lvl" class:certain={it.level === 'certain'} data-testid="fail-badge">{t('sugg.fail.' + it.level)}</span>{:else if cat !== 'whatsapp'}<span class="score">{Math.round(it.score * 100)}</span>{:else if it.likely}<span class="score" title={t('sugg.wa.likely')}>?</span>{/if}{/snippet}
          </JustifiedGrid>
        {/if}
      {/if}
      {/if}
      {/if}
    </div>

    <aside class="card side">
      <h2>{t('sugg.ai')}</h2>
      {#if status}
        <div class="kv"><span>{t('people.models')}</span><b>{status.models ? t('people.models_ok') : t('people.models_missing')}</b></div>
        <div class="kv"><span>{t('people.in_scope')}</span><b>{num(status.images_in_scope)}</b></div>
        <div class="kv"><span>{t('sugg.done')}</span><b>{num(status.done)}</b></div>
        <div class="kv"><span>{t('sugg.todo')}</span><b data-testid="ai-todo">{num(status.to_process)}</b></div>
        <div class="kv"><span>{t('scan.duration')}</span><b>{duration(status.seconds)}</b></div>
        {#if status.rate_assumed}<div class="small muted">{t('scan.assumed')}</div>{/if}
        <JobBox kinds={['classify', 'clipmodels']} />
        <button class="btn primary big" onclick={start} disabled={!!startWhy} data-testid="ai-start">
          <Icon name="play" size={18} />{t('sugg.start')}</button>
        {#if startWhy}<Why {...startWhy} testid="ai-why" />{/if}
        {#if !status.models}
          <button class="btn" onclick={loadModels} disabled={busy} title={busy ? jobBusyReason(t) : ''} data-testid="clip-models-btn"><Icon name="download" size={18} />{t('people.models_load')}</button>
          <div class="small muted">{t('sugg.models_note')}</div>
        {/if}
        <div class="small muted">{t('sugg.scope_note')}</div>
      {/if}
      {#if cat === 'failed' && failTh}
        <details class="failth" data-testid="fail-thresholds">
          <summary>{t('sugg.fail.thresholds')}</summary>
          <p class="small muted">{t('sugg.fail.thresholds_note')}</p>
          {#each FAIL_KEYS as k}
            <label class="kv"><span>{t('sugg.fail.' + k)}</span>
              <input type="number" step="any" min="0" bind:value={failTh[k]} data-testid={`fail-${k}`} /></label>
          {/each}
          <div class="row">
            <button class="btn small primary" onclick={saveFail} data-testid="fail-save">{t('common.save')}</button>
            <button class="btn small" onclick={resetFail} data-testid="fail-reset">{t('sugg.fail.reset')}</button>
          </div>
        </details>
      {/if}
    </aside>
  </div>
</div>

{#if data && open >= 0 && data.items[open]}
  <Lightbox items={data?.items ?? []} bind:index={open} onclose={() => (open = -1)}
    onremove={(f) => lbDecide(f, 'remove')} onkeep={(f) => lbDecide(f, 'keep')}>
    {#snippet extra(f)}
      <div class="why" data-testid="sugg-reasons">
        <div class="small muted">{t('sugg.why')}</div>
        {#if f.sub}
          <div><b>WhatsApp</b> · {t('sugg.wa.sub.' + f.sub)}{#if f.likely} ({t('sugg.wa.likely')}){/if}</div>
        {:else}
          <div><b>{t('sugg.cat.' + f.category)}</b> · {f.level ? t('sugg.fail.' + f.level) : Math.round(f.score * 100) + ' %'}</div>
        {/if}
        <ul>{#each f.reasons as r}<li>{r}</li>{/each}</ul>
        {#if LEARN.includes(cat)}<button class="btn small" onclick={() => notCat([f])} data-testid="lightbox-not" title={t('learn.not_title')}>{t('learn.not_cat', { cat: t('sugg.cat.' + cat) })} <kbd>N</kbd></button>{/if}
      </div>
    {/snippet}
  </Lightbox>
{/if}

<style>
  .layout { display: grid; grid-template-columns: 1fr 320px; gap: 18px; align-items: start; }
  .leftcol { min-width: 0; }
  .cats button.off { opacity: .5; cursor: not-allowed; }
  .offanchor { position: relative; }
  .cats { flex-wrap: wrap; border-radius: 18px; width: fit-content; max-width: 100%; }
  .hint { margin: 10px 0 12px; }
  .subs { gap: 6px; margin-bottom: 12px; align-items: center; }
  .chip { border: 1px solid var(--border); background: var(--surface); color: var(--text-2); border-radius: 999px; padding: 4px 12px; cursor: pointer; font: inherit; font-size: .88rem; }
  .chip.active { background: var(--ks-surface); color: var(--text); border-color: var(--ks-anthrazit); font-weight: 600; }
  .grp { font-size: 1rem; margin: 18px 0 8px; }
  .bar { margin-bottom: 8px; }
  .score { position: absolute; right: 6px; bottom: 6px; background: rgba(10, 11, 12, .75); color: var(--ks-text); font-size: .72rem;
    padding: 1px 6px; border-radius: 999px; }
  .lvl { background: rgba(140, 100, 0, .85); }
  .lvl.certain { background: rgba(150, 30, 30, .85); }
  .failth summary { cursor: pointer; font-weight: 600; }
  .failth .kv { align-items: center; margin: 4px 0; }
  .failth input { width: 80px; }
  .side { position: sticky; top: 12px; display: flex; flex-direction: column; gap: 10px; }
  .side h2 { font-size: 1.05rem; margin: 0; }
  .kv { display: flex; justify-content: space-between; gap: 10px; font-size: .92rem; color: var(--text-2); }
  .kv b { color: var(--text); }
  .why { margin-top: 14px; display: flex; flex-direction: column; gap: 4px; }
  .why ul { margin: 4px 0 0; padding-left: 18px; color: var(--text-2); font-size: .9rem; }
  @media (max-width: 1100px) { .layout { grid-template-columns: 1fr; } .side { position: static; order: -1; } }
</style>
