<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Suggestions, tab "Uncertain cases": the pictures the detection is least sure about come first.
  // A yes/no per picture becomes an example; after every 20 answers the worker trains by itself.
  // Nothing is moved or put into a bin here - the answers only teach the detection.
  import { t } from '../lib/i18n.js'
  import { api, thumbUrl } from '../lib/api.js'
  import { app, toast } from '../lib/state.svelte.js'
  import { num } from '../lib/format.js'
  import { storeSet } from '../lib/storage.js'
  import Icon from './Icon.svelte'
  import Lightbox from './Lightbox.svelte'

  const CATS = ['meme', 'screenshot', 'document', 'failed', 'sensitive']
  const stored = localStorage.getItem('ks-unsure-cat')
  let cat = $state(CATS.includes(stored) ? stored : 'meme')
  let data = $state(null)
  let st = $state(null)
  let open = $state(-1)
  let answered = $state(0)

  function loadStatus() { api.get('/api/learn/status').then((r) => (st = r)).catch(() => {}) }
  $effect(() => {
    app.dataVersion
    const c = cat
    storeSet('ks-unsure-cat', c)
    data = null
    api.get(`/api/learn/uncertain?cat=${c}&limit=60`).then((r) => { if (c === cat) data = r })
      .catch((e) => toast(e.message, { kind: 'error' }))
    loadStatus()
  })
  const cs = $derived(st?.categories?.[cat])
  const missing = $derived(cs ? Math.max(0, (st.min_examples ?? 30) - cs.examples) : null)

  async function answer(f, yes) {
    try {
      const r = await api.post('/api/learn/example', { id: f.id, category: cat, positive: yes })
      const i = data.items.findIndex((x) => x.id === f.id)
      if (i >= 0) data.items.splice(i, 1)
      answered++
      if (r.queued) toast(t('learn.auto_training'), { kind: 'success' })
      if (open >= data.items.length) open = data.items.length - 1
      loadStatus()
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  function onkey(e) {
    if (open < 0 || !data?.items[open]) return
    if (e.target?.closest?.('input, textarea, select')) return
    if (e.key === 'j' || e.key === 'y') { e.preventDefault(); answer(data.items[open], true) }
    else if (e.key === 'n') { e.preventDefault(); answer(data.items[open], false) }
  }
</script>

<svelte:window onkeydown={onkey} />

<div class="unsure" data-testid="unsure-panel">
  <p class="small muted">{t('learn.unsure_hint')}</p>
  <div class="row wrap chips">
    {#each CATS as c}
      <button class="chip" class:active={cat === c} onclick={() => { cat = c; open = -1 }} data-testid={`unsure-cat-${c}`}>{t('learn.cat.' + c)}</button>
    {/each}
  </div>
  {#if cs}
    <div class="stat small" data-testid="unsure-status">
      <span>{t('learn.examples', { n: num(cs.examples), pos: num(cs.positive), neg: num(cs.negative) })}</span>
      {#if cs.active}
        <span class="ok">· {t('learn.active_acc', { pct: Math.round((cs.accuracy ?? 0) * 100) })}</span>
      {:else}
        <span class="muted">· {t('learn.inactive_missing', { n: num(missing) })}</span>
      {/if}
      {#if answered}<span class="muted">· {t('learn.answered', { n: num(answered) })}</span>{/if}
    </div>
  {/if}
  {#if !data}
    <div class="empty">{t('common.loading')}</div>
  {:else if !data.items.length}
    <div class="empty" data-testid="unsure-empty"><Icon name="check" size={40} /><p>{t('learn.unsure_empty')}</p></div>
  {:else}
    <div class="grid" data-testid="unsure-grid">
      {#each data.items as f, i (f.id)}
        <div class="cell" data-testid="unsure-item">
          <button class="th" onclick={() => (open = i)} title={f.name}>
            {#if thumbUrl(f)}<img src={thumbUrl(f)} alt="" loading="lazy" />{:else}<span class="noimg">?</span>{/if}
            <span class="p" title={t('learn.p_title')}>{Math.round(f.p * 100)}</span>
          </button>
          <div class="yn">
            <button class="btn small success" onclick={() => answer(f, true)} data-testid="unsure-yes">{t('learn.yes')}</button>
            <button class="btn small" onclick={() => answer(f, false)} data-testid="unsure-no">{t('learn.no')}</button>
          </div>
        </div>
      {/each}
    </div>
  {/if}
</div>

{#if data && open >= 0 && data.items[open]}
  <Lightbox items={data.items} bind:index={open} onclose={() => (open = -1)}>
    {#snippet extra(f)}
      <div class="why" data-testid="unsure-question">
        <div><b>{t('learn.question', { cat: t('learn.cat.' + cat) })}</b></div>
        <div class="row">
          <button class="btn success" onclick={() => answer(f, true)}>{t('learn.yes')} <kbd>J</kbd></button>
          <button class="btn" onclick={() => answer(f, false)}>{t('learn.no')} <kbd>N</kbd></button>
        </div>
      </div>
    {/snippet}
  </Lightbox>
{/if}

<style>
  .unsure { display: flex; flex-direction: column; gap: 10px; margin-top: 10px; }
  .chips { gap: 6px; }
  .chip { border: 1px solid var(--border); background: var(--surface); color: var(--text-2); border-radius: 999px; padding: 4px 12px; cursor: pointer; font: inherit; font-size: .88rem; min-height: 32px; }
  .chip.active { background: var(--ks-surface); color: var(--text); border-color: var(--ks-anthrazit); font-weight: 600; }
  .stat { display: flex; flex-wrap: wrap; gap: 6px; color: var(--text-2); }
  .stat .ok { color: var(--ok, #2e7d32); font-weight: 600; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); gap: 10px; }
  .cell { display: flex; flex-direction: column; gap: 6px; }
  .th { position: relative; aspect-ratio: 1; border: 1px solid var(--border); border-radius: 10px; overflow: hidden; padding: 0; background: var(--surface-2, #eee); cursor: zoom-in; }
  .th img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .noimg { display: grid; place-items: center; height: 100%; color: var(--text-2); }
  .p { position: absolute; right: 6px; bottom: 6px; background: rgba(10, 11, 12, .75); color: #fff; font-size: .72rem; padding: 1px 6px; border-radius: 999px; }
  .yn { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
  .yn .btn { justify-content: center; min-height: 36px; }
  .why { margin-top: 14px; display: flex; flex-direction: column; gap: 8px; }
  kbd { font-size: .75rem; opacity: .7; margin-left: 4px; }
  @media (pointer: coarse) { .yn .btn, .chip { min-height: 44px; } }
</style>
