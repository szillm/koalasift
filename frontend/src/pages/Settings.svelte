<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import SettingsExtra from '../components/SettingsExtra.svelte'
  import SettingsMore from '../components/SettingsMore.svelte'
  import SettingsLearn from '../components/SettingsLearn.svelte'
  import SettingsAnalysis from '../components/SettingsAnalysis.svelte'
  import SettingsStorage from '../components/SettingsStorage.svelte'
  import SettingsView from '../components/SettingsView.svelte'
  import SourceLink from '../components/SourceLink.svelte'
  import Term from '../components/Term.svelte'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, confirmDialog, toast } from '../lib/state.svelte.js'
  import { bytes } from '../lib/format.js'
  import Icon from '../components/Icon.svelte'
  import ResetReview from '../components/ResetReview.svelte'
  import JobBox from '../components/JobBox.svelte'
  import Why from '../components/Why.svelte'
  import LangSwitch from '../components/LangSwitch.svelte'
  import { jobBusyReason } from '../lib/state.svelte.js'

  let resetOpen = $state(false)
  const busy = $derived(app.job && ['queued', 'running', 'paused'].includes(app.job.status))
  async function rebuildThumbs() {
    const ok = await confirmDialog(t('thumbs.title'), t('thumbs.confirm'), { okLabel: t('thumbs.start') })
    if (!ok) return
    try { await api.post('/api/jobs/thumbs') } catch (e) { toast(e.message, { kind: 'error' }) }
  }

  let p = $state(null)
  let pw = $state({ current: '', password: '', password2: '' })
  let pwBusy = $state(false)
  async function changePassword(e) {
    e.preventDefault()
    if (pw.password !== pw.password2) { toast(t('setup.mismatch'), { kind: 'error' }); return }
    pwBusy = true
    try {
      await api.post('/api/account/password', pw)
      pw = { current: '', password: '', password2: '' }
      toast(t('account.changed'), { kind: 'success' })
    } catch (err) { toast(err.message, { kind: 'error' }) }
    pwBusy = false
  }
  let models = $state(null)
  const loadModels = () => api.get('/api/models').then((r) => (models = r.items))
  $effect(() => { app.dataVersion; loadModels() })
  async function deleteModel(m) {
    const ok = await confirmDialog(t('models.delete_title', { label: m.label }),
      t(m.key === 'cache' ? 'models.delete_cache_confirm' : 'models.delete_confirm', { size: bytes(m.bytes), path: m.path }),
      { okLabel: t('models.delete'), danger: true })
    if (!ok) return
    try {
      const r = await api.del(`/api/models/${m.key}`)
      toast(t('models.deleted', { size: bytes(r.freed) }), { kind: 'success' })
    } catch (e) { toast(e.message, { kind: 'error' }) }
    loadModels()
  }
  let faceStatus = $state(null)
  $effect(() => { app.dataVersion; api.get('/api/faces/status').then((r) => (faceStatus = r)) })
  async function setBackend(b) {
    if (!faceStatus || b === faceStatus.backend) return
    if (faceStatus.faces) {
      const ok = await confirmDialog(t('settings.faces_switch_title'), t('settings.faces_switch_confirm', { n: faceStatus.faces }),
        { okLabel: t('settings.faces_model') + ': ' + t('faces.backend.' + b) })
      if (!ok) { faceStatus = { ...faceStatus }; return }
    }
    try {
      await api.post('/api/faces/backend', { backend: b })
      if (faceStatus.faces) toast(t('settings.faces_switched'), { kind: 'success' })
      app.dataVersion++
    } catch (e) { toast(e.message, { kind: 'error' }); faceStatus = { ...faceStatus } }
  }
  let replPct = $state(90)
  $effect(() => { api.get('/api/prefs').then((r) => { p = r; replPct = Math.round((r.replace_min_similarity ?? 0.9) * 100) }) })

  async function save(patch) {
    try {
      p = await api.put('/api/prefs', patch ?? {
        workers: p.workers, nice: p.nice, read_limit_mb_s: p.read_limit_mb_s, similar_threshold: p.similar_threshold,
        gray_min_fraction: p.gray_min_fraction, preview_cache_mb: p.preview_cache_mb,
        replace_min_similarity: replPct / 100, broken_count_suspect: p.broken_count_suspect,
      })
      if (app.me) { app.me.dry_run = p.dry_run; app.me.first_write_ack = p.first_write_ack }
      toast(t('settings.saved'), { kind: 'success' })
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
</script>

<div class="page">
  <div class="page-head"><h1>{t('settings.title')}</h1></div>
  {#if p}
    <section class="card settings-section dry" class:on={p.dry_run}>
      <label class="row big">
        <input type="checkbox" checked={p.dry_run} onchange={(e) => save({ dry_run: e.currentTarget.checked })} />
        <b><Term term="dry_run">{t('settings.dry_run')}</Term></b>
      </label>
      <div class="muted">{t('settings.dry_run_hint')}</div>
    </section>

    <section class="card settings-section">
      <h2>{t('settings.scan')}</h2>
      <label class="field">{t('settings.workers')}<input type="number" min="1" max="32" bind:value={p.workers} /></label>
      <label class="field">{t('settings.nice')}<input type="number" min="0" max="19" bind:value={p.nice} /></label>
      <label class="field">{t('settings.read_limit')}<input type="number" min="0" bind:value={p.read_limit_mb_s} /></label>
      <div class="small muted">{t('settings.scan_hint')}</div>
      <h2 style="margin-top: 10px">{t('settings.detection')}</h2>
      <label class="field">{t('settings.similar_threshold')}<input type="number" min="0" max="12" bind:value={p.similar_threshold} /></label>
      <label class="field">{t('settings.gray_min')}<input type="number" min="0.01" max="0.5" step="0.01" bind:value={p.gray_min_fraction} /></label>
      <div class="small muted">{t('settings.detection_hint')}</div>
      <label class="field">{t('settings.replace_min_similarity')}<input type="number" min="50" max="100" bind:value={replPct} data-testid="pref-repl" /></label>
      <label class="row"><input type="checkbox" bind:checked={p.broken_count_suspect} data-testid="pref-count-suspect" /> {t('settings.broken_count_suspect')}</label>
      <label class="field">{t('settings.preview_cache')}<input type="number" min="100" bind:value={p.preview_cache_mb} /></label>
      <div><button class="btn primary" onclick={() => save()}>{t('settings.save')}</button></div>
    </section>

    <section class="card settings-section" data-testid="settings-language">
      <h2>{t('settings.language')}</h2>
      <div class="row-lang"><LangSwitch /><span class="small muted">{t('settings.language_hint')}</span></div>
    </section>
    <SettingsAnalysis />
    <SettingsStorage />
    <SettingsView />
    <SettingsExtra />
    <SettingsLearn />
    <SettingsMore />

    <section class="card settings-section" data-testid="settings-events">
      <h2>{t('settings.events_title')}</h2>
      <label class="field">{t('settings.events_gap')}
        <input type="number" min="0.5" max="72" step="0.5" value={p.events_gap_hours} data-testid="pref-events-gap"
          onchange={(e) => save({ events_gap_hours: Number(e.currentTarget.value) })} /></label>
      <label class="field">{t('settings.events_km')}
        <input type="number" min="1" max="2000" step="1" value={p.events_gps_km} data-testid="pref-events-km"
          onchange={(e) => save({ events_gps_km: Number(e.currentTarget.value) })} /></label>
      <label class="field">{t('settings.events_min')}
        <input type="number" min="2" max="50" step="1" value={p.events_min_items} data-testid="pref-events-min"
          onchange={(e) => save({ events_min_items: Number(e.currentTarget.value) })} /></label>
      <label class="row"><input type="checkbox" checked={p.events_content_split} data-testid="pref-events-content"
        onchange={(e) => save({ events_content_split: e.currentTarget.checked })} /> {t('settings.events_content')}</label>
      <div class="small muted">{t('settings.events_hint')}</div>
    </section>

    <section class="card settings-section" data-testid="settings-faces">
      <h2>{t('settings.faces_title')}</h2>
      <div class="small muted">{t('settings.faces_model')}</div>
      {#if faceStatus}
        {#key faceStatus}{#each ['opencv', 'insightface'] as b}
          <label class="row backend">
            <input type="radio" name="face-backend" value={b} checked={faceStatus.backend === b} disabled={busy}
              onchange={() => setBackend(b)} data-testid={`face-backend-${b}`} />
            <span><b>{t('faces.backend.' + b)}</b><br /><span class="small muted">{t('faces.backend_hint.' + b)}</span></span>
          </label>
        {/each}{/key}
        {#if busy}<Why text={jobBusyReason(t)} />{/if}
      {/if}
      <div class="small muted">{t('settings.faces_hint')}</div>
    </section>

    <section class="card settings-section" data-testid="settings-review">
      <h2>{t('reset.settings_title')}</h2>
      <div class="muted small">{t('reviewed.marks_hint')}</div>
      <div class="row"><button class="btn" onclick={() => (resetOpen = true)} data-testid="settings-reset"><Icon name="undo" size={18} />{t('reset.button')}</button>
        <a href="#/reviewed">{t('nav.reviewed')}</a> · <a href="#/kept">{t('nav.kept')}</a></div>
    </section>

    <section class="card settings-section" data-testid="settings-thumbs">
      <h2>{t('thumbs.title')}</h2>
      <div class="muted small">{t('thumbs.hint')}</div>
      <div class="row"><button class="btn" onclick={rebuildThumbs} disabled={busy} data-testid="thumbs-start"><Icon name="refresh" size={18} />{t('thumbs.start')}</button></div>
      {#if busy}<Why text={jobBusyReason(t)} />{/if}
      <JobBox kinds={['thumbs']} />
    </section>

    <section class="card settings-section" data-testid="models">
      <h2>{t('models.title')}</h2>
      <div class="small muted">{t('models.hint')}</div>
      {#each models || [] as m (m.key)}
        <div class="model" data-testid={`model-${m.key}`}>
          <div class="grow">
            <div><b>{m.label}</b>{#if m.licence} <span class="small muted">· {t('models.licence', { l: m.licence })}</span>{/if}</div>
            <div class="small muted path">{m.path}</div>
          </div>
          <span class="size" data-testid={`model-${m.key}-size`}>{m.key === 'cache' || m.present ? bytes(m.bytes) : t('models.not_loaded')}</span>
          <button class="btn small danger" disabled={!m.bytes} title={!m.bytes ? t('why.nothing_to_delete') : ''} onclick={() => deleteModel(m)} data-testid={`model-${m.key}-delete`}>
            {m.key === 'cache' ? t('models.clear') : t('models.delete')}</button>
        </div>
      {/each}
    </section>

    <section class="card settings-section" data-testid="account">
      <h2>{t('account.title')}</h2>
      <div class="small muted">{t('account.user', { u: app.me?.user || '' })}</div>
      <form class="pwform" onsubmit={changePassword}>
        <input type="text" autocomplete="username" value={app.me?.user || ''} hidden readonly />
        <label class="field">{t('account.current')}<input type="password" autocomplete="current-password" bind:value={pw.current} required /></label>
        <label class="field">{t('account.new')}<input type="password" autocomplete="new-password" minlength="10" bind:value={pw.password} required /></label>
        <label class="field">{t('setup.repeat')}<input type="password" autocomplete="new-password" minlength="10" bind:value={pw.password2} required /></label>
        <div class="small muted">{t('account.hint')}</div>
        <div><button class="btn" disabled={pwBusy}>{t('account.submit')}</button></div>
      </form>
    </section>

    <section class="card settings-section">
      <h2>{t('settings.info')}</h2>
      <div class="small">{t('settings.version_layout', { v: app.me?.version ?? '', layout: app.me?.layout ?? '' })}</div>
      <div class="small">{t('settings.libraries', { list: app.me?.libraries.map((l) => l.prefix || l.name).join(', ') })}</div>
      {#if app.me?.host_library_path}<div class="small path">{app.me.host_library_path}</div>{/if}
      {#if p.measured_rate}<div class="small">{t('settings.measured_rate', { r: p.measured_rate })}</div>{/if}
      {#if p.first_write_ack}<div><button class="btn small" onclick={() => save({ first_write_ack: false })}>{t('settings.ack_reset')}</button></div>{/if}
    </section>

    <section class="card settings-section" data-testid="about">
      <h2>{t('about.title')}</h2>
      <div class="small">{t('about.text')} <SourceLink /></div>
      <div class="small">{t('about.license', { l: 'AGPL-3.0-or-later' })}{#if app.sourceUrl.includes('/tree/')} · <a href={app.sourceUrl.replace('/tree/', '/blob/') + '/THIRD_PARTY_NOTICES.md'} target="_blank" rel="noopener noreferrer" data-testid="notices-link">{t('about.notices')}</a>{/if}</div>
      <div class="small muted">{t('about.trademark')}</div>
    </section>
  {/if}
</div>

{#if resetOpen}<ResetReview onclose={() => (resetOpen = false)} />{/if}

<style>
  .backend { align-items: flex-start; gap: 10px; }
  .backend input { margin-top: 3px; }
  .field { display: flex; justify-content: space-between; align-items: center; gap: 16px; }
  .field input { width: 120px; }
  .model { display: flex; align-items: center; gap: 12px; padding: 8px 0; border-top: 1px solid var(--border); }
  .model .grow { flex: 1; min-width: 0; }
  .size { font-variant-numeric: tabular-nums; white-space: nowrap; }
  .pwform { display: flex; flex-direction: column; gap: 10px; }
  .pwform .field input { width: 240px; }
  .dry { border-color: var(--ks-anthrazit); }
  .dry.on { border-color: var(--amber); background: linear-gradient(var(--amber-soft), var(--amber-soft)), var(--surface); }
  .big { font-size: 1.05rem; color: var(--text); }
  .big input { width: 20px; height: 20px; }
  .row-lang { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
</style>
