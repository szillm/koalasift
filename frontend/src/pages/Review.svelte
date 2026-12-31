<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Review mode: pick filters, then go through the images one by one in the big view.
  // K = keep, Del = remove, arrows = skip. Decisions are only collected in the two basket
  // columns (stored on the server) and carried out later in the "Check" overview.
  import { binKey } from '../lib/sources.svelte.js'
  import { storeSet } from '../lib/storage.js'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, toast } from '../lib/state.svelte.js'
  import { num } from '../lib/format.js'
  import { go, route } from '../lib/router.svelte.js'
  import { personFilter, setPerson } from '../lib/person.svelte.js'
  import Icon from '../components/Icon.svelte'
  import Lightbox from '../components/Lightbox.svelte'
  import BinStrip from '../components/BinStrip.svelte'
  import Filmstrip from '../components/Filmstrip.svelte'
  import Why from '../components/Why.svelte'
  import ResetReview from '../components/ResetReview.svelte'
  import { folderOptions } from '../lib/folders.js'

  const saved = (() => { try { return JSON.parse(localStorage.getItem('ks-review') || '{}') } catch { return {} } })()
  let folder = $state(route.params.folder ?? saved.folder ?? '')
  let cat = $state(route.params.cat ?? saved.cat ?? '')
  let sub = $state(route.params.sub ?? (route.params.cat ? '' : saved.sub) ?? '')
  let unreviewed = $state(saved.unreviewed ?? true)
  let folders = $state([])
  let persons = $state([])
  let data = $state(null)
  let index = $state(-1)
  let session = $state({ kept: 0, removed: 0 })
  let bins = $state({ remove: [], keep: [] })
  let hidden = $state({ remove: 0, keep: 0 })
  let resetOpen = $state(false)

  async function loadBins() {
    const r = await api.get('/api/bins' + (personFilter.id ? `?person=${personFilter.id}` : ''))
    bins = { remove: r.remove, keep: r.keep }
    hidden = r.hidden
  }
  $effect(() => { app.dataVersion; personFilter.id; loadBins() })

  $effect(() => {
    folderOptions().then((r) => (folders = r))
    api.get('/api/persons').then((r) => (persons = r.items))
  })
  const qs = $derived.by(() => {
    const q = new URLSearchParams({ folder, cat, sub: cat === 'whatsapp' ? sub : '', unreviewed: unreviewed ? '1' : '0' })
    if (personFilter.id) q.set('person', personFilter.id)
    return q.toString()
  })
  $effect(() => {
    app.dataVersion
    const q = qs
    storeSet('ks-review', JSON.stringify({ folder, cat, sub, unreviewed }))
    if (index >= 0) return                      // the list is not reloaded during review mode
    api.get('/api/review?' + q + '&limit=0').then((r) => { if (q === qs) data = r })   // numbers only
  })
  // the pictures themselves are loaded page by page (large libraries: 100,000+ pictures)
  const PAGE = 400
  let loading = false
  async function more() {
    if (loading || !data || data.items.length >= data.total) return
    loading = true
    try {
      const r = await api.get(`/api/review?${qs}&offset=${data.items.length}&limit=${PAGE}`)
      if (r.offset === data.items.length) data.items.push(...r.items)
    } catch (e) { toast(e.message, { kind: 'error' }) }
    loading = false
  }
  $effect(() => { if (index >= 0 && data && index >= data.items.length - 40) more() })

  async function begin() {
    session = { kept: 0, removed: 0 }
    const r = await api.get(`/api/review?${qs}&offset=0&limit=${PAGE}`)
    data = r
    if (r.items.length) index = 0
  }
  function close() { index = -1; app.dataVersion++ }
  function advance() {
    if (index < data.items.length - 1) index++
    else if (data.items.length < data.total) more().then(() => { if (index < data.items.length - 1) index++ })
    else { toast(t('review.done_all'), { kind: 'success' }); close(); go('basket') }
  }
  async function decide(f, bin) {
    try { await api.post('/api/bins/put', { ids: [f.id], bin, source: 'review' }) } catch (e) { toast(e.message, { kind: 'error' }); return false }
    app.binsVersion++
    const was = f.bin
    f.bin = bin
    f.reviewed = true
    const entry = { ...f }
    bins = { remove: bins.remove.filter((x) => x.id !== f.id), keep: bins.keep.filter((x) => x.id !== f.id) }
    bins[bin] = [entry, ...bins[bin]]
    if (was !== bin) session[bin === 'keep' ? 'kept' : 'removed']++
    return true
  }
  // film strip: decide a whole series at once (into the basket as always); `keepFile` stays
  async function series(kind, keepFile) {
    const cur = data.items[index]
    const list = data.items.filter((x) => x.series && x.series === cur.series)
    const all = kind === 'all'                  // keep the whole series
    const rest = all ? [] : list.filter((x) => x.id !== keepFile.id)
    const kept = all ? list : [keepFile]
    try {
      await api.post('/api/bins/put', { ids: kept.map((x) => x.id), bin: 'keep', source: 'review' })
      if (rest.length) await api.post('/api/bins/put', { ids: rest.map((x) => x.id), bin: 'remove', source: 'review' })
    } catch (e) { toast(e.message, { kind: 'error' }); return }
    app.binsVersion++
    for (const x of list) {
      const bin = kept.some((k) => k.id === x.id) ? 'keep' : 'remove'
      if (x.bin !== bin) session[bin === 'keep' ? 'kept' : 'removed']++
      x.bin = bin
      x.reviewed = true
    }
    await loadBins()
    toast(t(all ? 'film.done_all' : kind === 'rest' ? 'film.done_rest' : 'film.done_best', { n: all ? list.length : rest.length }), { kind: 'success' })
    const last = data.items.findLastIndex((x) => x.series === cur.series)
    if (last < data.items.length - 1) index = last + 1
  }
  // A decision belongs to the picture shown when the key was pressed (f). While it is being
  // stored a second key on the same picture is ignored, and the view only moves on if the
  // user is still on that picture (no skipping when keys come faster than the server).
  const pending = new Set()
  async function decideAndGo(f, bin) {
    if (pending.has(f.id)) return
    pending.add(f.id)
    try {
      if (await decide(f, bin) && data.items[index]?.id === f.id) advance()
    } finally { pending.delete(f.id) }
  }
  const keep = (f) => decideAndGo(f, 'keep')
  const remove = (f) => decideAndGo(f, 'remove')
  function pick(f) {
    const i = data.items.findIndex((x) => x.id === f.id)
    if (i >= 0) index = i
  }
  function openCheck() { close(); go('basket') }
  function personChanged(e) {
    const id = Number(e.target.value)
    setPerson(id ? persons.find((p) => p.id === id) : null)
  }
</script>

<div class="page">
  <div class="page-head">
    <div class="grow"><h1>{t('review.title')}</h1><div class="sub">{t('review.sub')}</div></div>
    <a class="btn" href="#/reviewed" data-testid="review-to-reviewed"><Icon name="check" size={18} />{t('nav.reviewed')}</a>
    <button class="btn" onclick={() => (resetOpen = true)} data-testid="review-reset"><Icon name="undo" size={18} />{t('reset.button')}</button>
  </div>
  <p class="small muted marks">{t('reviewed.marks_hint')}</p>
  {#if bins.remove.length || bins.keep.length || hidden.remove || hidden.keep}
    <section class="card coll" data-testid="bins-summary">
      <span class="pill remove">{t(binKey('remove'))}: <b>{num(bins.remove.length)}</b></span>
      <span class="pill keep">{t(binKey('keep'))}: <b>{num(bins.keep.length)}</b></span>
      <span class="small muted grow">{t('bins.saved_hint')}</span>
      <button class="btn primary" onclick={() => go('basket')} data-testid="bins-open-check">{t('bins.check')}</button>
    </section>
  {/if}
  <section class="card filters" data-testid="review-filters">
    <label class="field">{t('review.folder')}
      <input list="ks-review-folders" bind:value={folder} placeholder={t('review.all_folders')} data-testid="review-folder" />
      <datalist id="ks-review-folders">{#each folders as f}<option value={f}></option>{/each}</datalist>
    </label>
    <label class="field">{t('review.person')}
      <select value={personFilter.id ?? ''} onchange={personChanged} data-testid="review-person">
        <option value="">{t('review.all_persons')}</option>
        {#each persons as p}<option value={p.id}>{p.name || t('people.unnamed') + ' #' + p.id} ({p.images})</option>{/each}
      </select>
    </label>
    <label class="field">{t('review.category')}
      <select bind:value={cat} data-testid="review-cat">
        <option value="">{t('review.all_images')}</option>
        <option value="any">{t('review.any_suggestion')}</option>
        {#each ['meme', 'screenshot', 'greeting', 'document', 'poor'] as c}<option value={c}>{t('sugg.cat.' + c)}</option>{/each}
        <option value="whatsapp">{t('sugg.cat.whatsapp')}</option>
      </select>
    </label>
    {#if cat === 'whatsapp'}
      <label class="field">{t('sugg.wa.group')}
        <select bind:value={sub} data-testid="review-sub">
          <option value="">{t('sugg.wa.all')}</option>
          {#each ['meme', 'screenshot', 'photo_nofaces', 'photo_people'] as x}<option value={x}>{t('sugg.wa.sub.' + x)}</option>{/each}
        </select>
      </label>
    {/if}
    <label class="row check"><input type="checkbox" bind:checked={unreviewed} data-testid="review-unreviewed" />{t('review.unreviewed')}</label>
    <div class="go">
      {#if data}
        <div class="small muted" data-testid="review-count">{t('review.count', { n: num(data.total), all: num(data.total_unfiltered) })}</div>
      {/if}
      <button class="btn primary big" disabled={!data?.total} onclick={begin} data-testid="review-start"><Icon name="play" size={18} />{t('review.start')}</button>
      {#if data && !data.total}
        <Why testid="review-why" text={data.total_unfiltered && unreviewed ? t('why.review_all_seen', { n: num(data.total_unfiltered) }) : t('why.review_none')}
          action={data.total_unfiltered && unreviewed ? t('why.review_show_all') : null} onaction={() => (unreviewed = false)} />
      {/if}
    </div>
  </section>
  <section class="keys small muted">
    <span><kbd>K</kbd> {t('review.key_keep')}</span><span><kbd>{t('keys.del')}</kbd> {t('review.key_remove')}</span>
    <span><kbd>←</kbd><kbd>→</kbd> {t('review.key_skip')}</span><span><kbd>I</kbd> {t('review.key_info')}</span>
    <span><kbd>Esc</kbd> {t('review.key_close')}</span>
  </section>
  {#if session.kept || session.removed}
    <p class="small">{t('review.session', { k: session.kept, r: session.removed })}</p>
  {/if}
</div>

{#if resetOpen}
  <ResetReview initial={{ kind: cat ? 'category' : personFilter.id ? 'person' : folder ? 'folder' : 'selection', folder, cat: cat === 'any' ? 'any' : cat,
    sub: cat === 'whatsapp' ? sub : '', person: personFilter.id || '' }} onclose={() => (resetOpen = false)} />
{/if}

{#if data && index >= 0 && data.items[index]}
  <Lightbox items={data.items} bind:index onclose={close} onremove={remove} onkeep={keep}>
    {#snippet bottom(f)}
      <BinStrip {bins} current={f} onpick={pick} oncheck={openCheck} resizable>
        <Filmstrip items={data.items} {index} onpick={(i) => (index = i)} onseries={series} />
      </BinStrip>
    {/snippet}
    {#snippet extra(f)}
      <div class="rv" data-testid="review-state">
        <div class="small muted">{t('review.state')}</div>
        <div>{f.bin ? t('bins.in_' + f.bin) : f.reviewed ? t('review.reviewed') : t('review.not_reviewed')}</div>
        {#if f.sub}
          <div class="small muted" style="margin-top:8px">WhatsApp</div>
          <div><b>{t('sugg.wa.sub.' + f.sub)}</b></div>
          <ul>{#each f.reasons as r}<li>{r}</li>{/each}</ul>
        {:else if f.category}
          <div class="small muted" style="margin-top:8px">{t('sugg.why')}</div>
          <div><b>{t('sugg.cat.' + f.category)}</b> · {Math.round(f.score * 100)} %</div>
          <ul>{#each f.reasons as r}<li>{r}</li>{/each}</ul>
        {/if}
      </div>
    {/snippet}
  </Lightbox>
{/if}

<style>
  .marks { margin: -6px 0 12px; }
  .coll { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; padding: 12px 16px; margin-bottom: 14px; }
  .pill { padding: 4px 12px; border-radius: 999px; font-size: .92rem; }
  .pill.remove { background: rgba(220, 60, 60, .12); border: 1px solid rgba(220, 60, 60, .35); }
  .pill.keep { background: rgba(60, 170, 90, .12); border: 1px solid rgba(60, 170, 90, .35); }
  .filters { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; align-items: end; padding: 16px; }
  .check { gap: 8px; padding-bottom: 10px; }
  .go { display: flex; flex-direction: column; gap: 6px; align-items: flex-start; }
  .keys { display: flex; flex-wrap: wrap; gap: 16px; margin: 14px 0; }
  kbd { display: inline-block; min-width: 22px; padding: 1px 6px; border: 1px solid var(--border); border-radius: 6px; background: var(--surface);
    font: inherit; font-size: .8rem; text-align: center; margin-right: 2px; }
  .rv { margin-top: 14px; display: flex; flex-direction: column; gap: 2px; }
  .rv ul { margin: 4px 0 0; padding-left: 18px; color: var(--text-2); font-size: .9rem; }
</style>
