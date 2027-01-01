<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Settings: learning detection (per category: examples, accuracy, active, train, reset)
  // and the word list of the automatic tags (own terms added to the built-in list).
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, confirmDialog, toast } from '../lib/state.svelte.js'
  import { num, tsToDateTime } from '../lib/format.js'

  const CATS = ['meme', 'screenshot', 'document', 'failed', 'sensitive']
  let st = $state(null)
  let tags = $state(null)
  let extra = $state('')

  function load() {
    api.get('/api/learn/status').then((r) => (st = r)).catch(() => {})
    api.get('/api/tags/terms').then((r) => { tags = r; extra = (r.extra || []).join('\n') }).catch(() => {})
  }
  $effect(() => { app.dataVersion; load() })

  async function train() {
    try { await api.post('/api/learn/train'); toast(t('learn.train_started'), { kind: 'success' }) } catch (e) { toast(e.message, { kind: 'error' }) }
    setTimeout(load, 1500)
  }
  async function reset(cat) {
    const ok = await confirmDialog(t('learn.reset'), t('learn.reset_confirm', { cat: t('learn.cat.' + cat) }), { okLabel: t('learn.reset'), danger: true })
    if (!ok) return
    const r = await api.post('/api/learn/reset', { category: cat })
    toast(t('learn.reset_done', { n: num(r.removed) }), { kind: 'success' })
    load()
  }
  async function saveTerms() {
    try {
      const r = await api.put('/api/tags/terms', { extra: extra.split('\n').map((x) => x.trim()).filter(Boolean) })
      tags = r
      toast(t('tags.terms_saved', { n: num(r.extra.length) }), { kind: 'success' })
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
</script>

<section class="card settings-section" data-testid="settings-learn">
  <h2>{t('learn.settings_title')}</h2>
  <p class="small muted">{t('learn.settings_note', { n: st?.min_examples ?? 30, m: st?.auto_every ?? 20 })}</p>
  {#if st}
    <div class="tbl" role="table">
      <div class="tr th" role="row">
        <span>{t('learn.col_cat')}</span><span>{t('learn.col_examples')}</span><span>{t('learn.col_acc')}</span><span>{t('learn.col_state')}</span><span></span>
      </div>
      {#each CATS as c}
        {@const x = st.categories[c]}
        <div class="tr" role="row" data-testid={`learn-row-${c}`}>
          <span class="cat">{t('learn.cat.' + c)}</span>
          <span data-label={t('learn.col_examples')}>{num(x.examples)} <span class="muted small">({num(x.positive)} / {num(x.negative)})</span></span>
          <span data-label={t('learn.col_acc')}>{x.accuracy != null ? Math.round(x.accuracy * 100) + ' %' : '–'}</span>
          <span data-label={t('learn.col_state')} class:ok={x.active}>{x.active ? t('learn.state_active') : t('learn.state_old', { n: num(Math.max(0, st.min_examples - x.examples)) })}</span>
          <span><button class="btn small" disabled={!x.examples} onclick={() => reset(c)} data-testid={`learn-reset-${c}`}>{t('learn.reset')}</button></span>
        </div>
      {/each}
    </div>
    <div class="row">
      <button class="btn primary" onclick={train} data-testid="learn-train">{t('learn.train')}</button>
      {#if st.job}<span class="small muted">{t('learn.last_job', { s: t('learn.job.' + st.job) })}</span>{/if}
      <a class="small" href="#/suggestions?cat=unsure">{t('learn.to_unsure')}</a>
    </div>
  {/if}
</section>

<section class="card settings-section" data-testid="settings-tags">
  <h2>{t('tags.settings_title')}</h2>
  <p class="small muted">{t('tags.settings_note', { n: num(tags?.standard ?? 0) })}</p>
  <label class="col">
    <span class="small">{t('tags.extra_label')}</span>
    <textarea rows="5" bind:value={extra} placeholder={t('tags.extra_placeholder')} data-testid="tags-extra"></textarea>
  </label>
  <div class="row">
    <button class="btn primary" onclick={saveTerms} data-testid="tags-save">{t('common.save')}</button>
    {#if tags}<span class="small muted">{t('tags.terms_count', { n: num(tags.total) })}</span>{/if}
  </div>
</section>

<style>
  .tbl { display: flex; flex-direction: column; border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
  .tr { display: grid; grid-template-columns: 1.3fr 1.2fr .8fr 1.6fr auto; gap: 10px; padding: 8px 12px; align-items: center; border-top: 1px solid var(--border); font-size: .92rem; }
  .tr:first-child { border-top: 0; }
  .th { background: var(--surface-2, rgba(0, 0, 0, .03)); font-weight: 600; color: var(--text-2); font-size: .85rem; }
  .cat { font-weight: 600; }
  .ok { color: var(--ok, #2e7d32); font-weight: 600; }
  .col { display: flex; flex-direction: column; gap: 4px; }
  textarea { font: inherit; width: 100%; box-sizing: border-box; }
  @media (max-width: 700px) {
    .th { display: none; }
    .tr { grid-template-columns: 1fr 1fr; }
    .tr > span[data-label]::before { content: attr(data-label) ': '; color: var(--text-2); font-size: .82rem; }
  }
</style>
