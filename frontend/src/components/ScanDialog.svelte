<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Before a manual scan: which analyses run (switchable right here, for this scan), how long
  // it will take and how much memory it needs, and how far each analysis already is.
  // The settings stay unless "save as default" is ticked; the nightly scan uses the settings.
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { num, duration } from '../lib/format.js'
  import Modal from './Modal.svelte'

  let { est, onclose, onstart } = $props()
  let info = $state(null)          // /api/analysis: names, deps
  let plan = $state(null)
  let chosen = $state({})
  let save = $state(false)
  let seq = 0

  api.get('/api/analysis').then((r) => {
    info = r
    chosen = Object.fromEntries(r.parts.filter((p) => !p.always).map((p) => [p.id, p.on]))
    refresh()
  }).catch(() => {})

  function refresh() {
    const mine = ++seq
    const qs = Object.entries(chosen).map(([k, v]) => `${k}:${v ? 1 : 0}`).join(',')
    api.get('/api/analysis/plan?parts=' + encodeURIComponent(qs)).then((r) => { if (mine === seq) plan = r }).catch(() => {})
  }
  function pick(id, on) {
    const c = { ...chosen, [id]: on }
    const byId = Object.fromEntries(info.parts.map((p) => [p.id, p]))
    const walk = (ids, v) => ids.forEach((i) => { if (i in c && c[i] !== v) { c[i] = v; walk(v ? byId[i].deps : byId[i].needed_by, v) } })
    walk(on ? byId[id].deps : byId[id].needed_by, on)
    chosen = c
    refresh()
  }
  const row = (id) => plan?.parts.find((p) => p.id === id)
  function doneText(r) {
    if (!r) return ''
    if (r.total == null) return t('analysis.progress_nototal', { done: num(r.done) })
    return t(r.unit === 'videos' ? 'analysis.progress_videos' : r.unit === 'events' ? 'analysis.progress_events' : 'analysis.progress',
      { done: num(r.done), total: num(r.total) })
  }
</script>

<Modal title={t('scan.start')} wide {onclose}>
  <div data-testid="scan-dialog">
    <p class="small">{t('scan.dialog_base', { n: num(est.to_scan), f: num(est.folders), t: duration(est.seconds) })}
      {#if est.to_recheck}<br />+ {num(est.to_recheck)} {t('scan.recheck')}{/if}
      {#if est.rate_assumed}<br /><span class="muted">({t('scan.assumed')})</span>{/if}</p>
    {#if info}
      <div class="tbl" role="table">
        <div class="tr th" role="row"><span>{t('scan.dialog_col_part')}</span><span>{t('scan.dialog_col_done')}</span><span>{t('scan.dialog_col_todo')}</span><span>{t('scan.dialog_col_time')}</span></div>
        {#each info.parts as p (p.id)}
          {@const r = row(p.id)}
          <div class="tr" role="row" data-testid={`scan-part-${p.id}`}>
            <label class="name">
              <input type="checkbox" checked={p.always || !!chosen[p.id]} disabled={p.always} onchange={(e) => pick(p.id, e.currentTarget.checked)}
                data-testid={`scan-part-on-${p.id}`} />
              <span>{t('analysis.name.' + p.id)}{#if r && !r.model_ok && (p.always || chosen[p.id])}<br /><span class="small warn">{t('scan.dialog_model_missing', { mb: r.mb || '–' })}</span>{/if}</span>
            </label>
            <span class="small muted" data-label={t('scan.dialog_col_done')}>{doneText(r)}</span>
            <span class="small" data-label={t('scan.dialog_col_todo')}>{r && (p.always || chosen[p.id]) ? num(r.pending) : '–'}</span>
            <span class="small" data-label={t('scan.dialog_col_time')}>{r && (p.always || chosen[p.id]) ? duration(r.seconds) : '–'}</span>
          </div>
        {/each}
      </div>
      {#if plan}
        <div class="sum" data-testid="scan-dialog-sum">
          <span>{t('scan.dialog_total', { t: duration(plan.seconds) })}</span>
          <span>{t('scan.dialog_mem', { mb: num(plan.mem_mb) })}</span>
        </div>
        <div class="small muted">{t('scan.dialog_note')}</div>
      {/if}
      <label class="row small"><input type="checkbox" bind:checked={save} data-testid="scan-dialog-save" /> {t('scan.dialog_save')}</label>
    {/if}
    <div class="row end"><span class="spacer"></span>
      <button class="btn" onclick={onclose}>{t('common.cancel')}</button>
      <button class="btn primary" disabled={!info} onclick={() => onstart({ parts: chosen, save })} data-testid="scan-dialog-start">{t('scan.start')}</button>
    </div>
  </div>
</Modal>

<style>
  [data-testid="scan-dialog"] { display: flex; flex-direction: column; gap: 12px; }
  .tbl { display: flex; flex-direction: column; }
  .tr { display: grid; grid-template-columns: minmax(0, 2.2fr) minmax(0, 1.6fr) minmax(0, .8fr) minmax(0, .8fr); gap: 8px; align-items: center;
    padding: 6px 4px; border-bottom: 1px solid var(--border); }
  .tr.th { font-size: .8rem; color: var(--muted); font-weight: 600; }
  .name { display: flex; gap: 8px; align-items: flex-start; }
  .name input { width: 20px; height: 20px; flex: none; }
  .warn { color: var(--ks-orange, #d68a00); }
  .sum { display: flex; gap: 18px; flex-wrap: wrap; font-weight: 600; }
  .end { gap: 8px; }
  @media (max-width: 640px) {
    .tr { grid-template-columns: 1fr 1fr; }
    .tr.th { display: none; }
    .tr .name { grid-column: 1 / -1; }
  }
</style>
