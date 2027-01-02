<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Settings "Analyse": one switch per analysis (what it needs comes on along, what needs it goes
  // off along), progress and last run, optionally different per source ("weicht ab").
  // Switching on offers to catch up; switching off asks: keep the results (default) or delete them.
  import { tick } from 'svelte'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, confirmDialog, toast } from '../lib/state.svelte.js'
  import { route } from '../lib/router.svelte.js'
  import { duration, num, relTime } from '../lib/format.js'
  import Modal from './Modal.svelte'

  const CATCHUP = ['similar', 'broken', 'failed', 'clip', 'junk', 'ocr', 'sensitive', 'faces', 'places', 'video']
  let d = $state(null)
  let source = $state('')          // '' = global, else the id of a source
  let offAsk = $state(null)        // {id, source}: keep or delete the results?
  let offDelete = $state(false)
  let busy = $state(false)

  function apply(r) {
    d = r
    if (app.me) app.me.analysis = Object.fromEntries(r.parts.map((p) => [p.id, p.any_on]))
  }
  const load = () => api.get('/api/analysis').then(apply).catch(() => {})
  $effect(() => { app.dataVersion; load() })

  // from "In den Einstellungen aktivieren": scroll to the analysis and mark it
  const focus = $derived(route.params.analysis || '')
  $effect(() => {
    if (!focus || !d) return
    tick().then(() => document.querySelector(`[data-testid="analysis-row-${focus}"]`)?.scrollIntoView({ block: 'center' }))
  })

  const src = $derived(source ? d?.sources.find((s) => String(s.id) === String(source)) : null)
  const onOf = (p) => (src ? !!src.on[p.id] : p.on)
  const names = (ids) => ids.map((i) => t('analysis.name.' + i)).join(', ')
  const part = (id) => d?.parts.find((p) => p.id === id)
  function progressText(p) {
    const g = p.progress
    if (g.total == null) return t('analysis.progress_nototal', { done: num(g.done) })
    return t(g.unit === 'videos' ? 'analysis.progress_videos' : g.unit === 'events' ? 'analysis.progress_events' : 'analysis.progress',
      { done: num(g.done), total: num(g.total) })
  }

  async function put(id, on, del = false) {
    busy = true
    try {
      const body = { id, on }
      if (source) body.source = Number(source)
      const r = await api.put('/api/analysis', body)
      apply(r)
      if (r.changed?.length) toast(t(on ? 'analysis.along_on' : 'analysis.along_off', { list: names(r.changed) }), { kind: 'info' })
      if (on) await offerCatchup(id)
      if (!on && del) await deleteResults(id)
    } catch (e) { toast(e.message, { kind: 'error' }) }
    busy = false
  }

  async function offerCatchup(id) {
    const p = part(id)
    if (!CATCHUP.includes(id) || !p?.any_on) return
    const g = p.progress
    if (g.total != null && g.done >= g.total) return
    const ok = await confirmDialog(t('analysis.catchup_title'), t('analysis.catchup_text', { name: t('analysis.name.' + id) }),
      { okLabel: t('analysis.catchup_now') })
    if (!ok) { toast(t('analysis.catchup_later'), { kind: 'info' }); return }
    try {
      const r = await api.post('/api/analysis/catchup', { id })
      toast(r.instant ? t('analysis.catchup_instant') : t('analysis.catchup_started', { name: t('analysis.name.' + id) }), { kind: 'success' })
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }

  async function deleteResults(id) {
    const p = part(id)
    if (p?.any_on) { toast(t('analysis.delete_still_on'), { kind: 'info' }); return }
    const ok = await confirmDialog(t('analysis.delete_title', { name: t('analysis.name.' + id) }),
      t('analysis.delete_text.' + id), { okLabel: t('analysis.delete_ok'), danger: true })
    if (!ok) return
    try {
      const r = await api.post('/api/analysis/delete', { id, confirm: true })
      toast(t('analysis.deleted', { n: num(r.deleted) }), { kind: 'success' })
      app.dataVersion++
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }

  function toggle(p, on) {
    if (on) return put(p.id, true)
    // switching off: ask for analyses with results of their own (global switch only)
    if (!source && p.deletable && p.progress.done > 0) {
      offDelete = false
      offAsk = { id: p.id }
      return
    }
    return put(p.id, false)
  }
  async function confirmOff() {
    const a = offAsk
    offAsk = null
    await put(a.id, false, offDelete)
  }
  async function resetSource() {
    try { apply(await api.put('/api/analysis', { id: 'exact', source: Number(source), reset: true })) } catch (e) { toast(e.message, { kind: 'error' }) }
  }
</script>

<section class="card settings-section" id="analysis" data-testid="settings-analysis">
  <h2>{t('analysis.title')}</h2>
  <p class="small muted">{t('analysis.hint')}</p>
  {#if d}
    {#if d.sources.length > 1}
      <label class="field">{t('analysis.scope')}
        <select bind:value={source} data-testid="analysis-source">
          <option value="">{t('analysis.scope_all')}</option>
          {#each d.sources as s}<option value={String(s.id)}>{s.name}{s.differs.length ? ' · ' + t('analysis.differs') : ''}</option>{/each}
        </select></label>
      {#if src}
        <div class="row small">
          <span class="muted">{t('analysis.scope_note', { name: src.name })}</span>
          {#if src.differs.length}<button class="btn small" onclick={resetSource} data-testid="analysis-source-reset">{t('analysis.follow_global')}</button>{/if}
        </div>
      {/if}
    {/if}
    <div class="parts">
      {#each d.parts as p (p.id)}
        {@const on = onOf(p)}
        {@const differs = src && src.differs.includes(p.id)}
        <div class="part" class:focus={focus === p.id} class:off={!on} data-testid={`analysis-row-${p.id}`}>
          <label class="sw">
            <input type="checkbox" checked={on} disabled={p.always || busy} onchange={(e) => toggle(p, e.currentTarget.checked)}
              data-testid={`analysis-on-${p.id}`} />
            <b>{t('analysis.name.' + p.id)}</b>
            {#if p.always}<span class="badge neutral">{t('analysis.always')}</span>{/if}
            {#if differs}<span class="badge" data-testid={`analysis-differs-${p.id}`}>{t('analysis.differs')}</span>{/if}
            {#if !p.recommended}<span class="badge neutral">{t('analysis.not_recommended')}</span>{/if}
          </label>
          <div class="small muted">{t('analysis.desc.' + p.id)}</div>
          <div class="meta small">
            <span>{p.model ? t('analysis.model', { name: t('analysis.model_name.' + p.model), mb: p.mb || '–' }) : t('analysis.no_model')}</span>
            <span>{p.sec ? t(p.id === 'video' ? 'analysis.per_1000_videos' : 'analysis.per_1000', { d: duration(p.sec) }) : t('analysis.in_base')}</span>
            {#if p.mem}<span>{t('analysis.mem', { mb: p.mem })}</span>{/if}
          </div>
          {#if p.deps.length}<div class="small">{t('analysis.needs', { list: names(p.deps) })}</div>{/if}
          {#if p.privacy}<div class="small privacy" data-testid={`analysis-privacy-${p.id}`}>{t('analysis.privacy')}</div>{/if}
          <div class="meta small muted" data-testid={`analysis-progress-${p.id}`}>
            <span>{progressText(p)}</span>
            <span>{t('analysis.last_run', { when: p.last_run ? relTime(p.last_run) : t('analysis.never') })}</span>
          </div>
        </div>
      {/each}
    </div>
  {/if}
</section>

{#if offAsk}
  <Modal title={t('analysis.off_title', { name: t('analysis.name.' + offAsk.id) })} onclose={() => (offAsk = null)}>
    <p class="small">{t('analysis.off_text')}</p>
    <label class="row"><input type="radio" name="offmode" checked={!offDelete} onchange={() => (offDelete = false)} data-testid="analysis-off-keep" />
      <span><b>{t('analysis.keep')}</b><br /><span class="small muted">{t('analysis.keep_hint')}</span></span></label>
    <label class="row"><input type="radio" name="offmode" checked={offDelete} onchange={() => (offDelete = true)} data-testid="analysis-off-delete" />
      <span><b>{t('analysis.delete')}</b><br /><span class="small muted">{t('analysis.delete_text.' + offAsk.id)}</span></span></label>
    <div class="row"><span class="spacer"></span>
      <button class="btn" onclick={() => (offAsk = null)}>{t('common.cancel')}</button>
      <button class="btn primary" onclick={confirmOff} data-testid="analysis-off-ok">{t('analysis.switch_off')}</button>
    </div>
  </Modal>
{/if}

<style>
  .parts { display: flex; flex-direction: column; gap: 10px; }
  .part { border: 1px solid var(--border); border-radius: 12px; padding: 10px 12px; display: flex; flex-direction: column; gap: 4px; min-width: 0; }
  .part.off { opacity: .75; }
  .part.focus { border-color: var(--accent); box-shadow: 0 0 0 2px color-mix(in srgb, var(--accent) 35%, transparent); }
  .sw { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; min-height: 32px; }
  .sw input { width: 20px; height: 20px; }
  .meta { display: flex; flex-wrap: wrap; gap: 4px 14px; }
  .privacy { color: var(--text-2); border-left: 3px solid var(--accent); padding-left: 8px; }
  label.row { align-items: flex-start; gap: 10px; }
</style>
