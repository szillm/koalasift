<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Diagnose: rights per source and target, free space, app and worker, models, database
  // checks, age of the last scan and backup, connections, an anonymised report - and the
  // backup of KoalaSift's own data with restore.
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, toast } from '../lib/state.svelte.js'
  import { bytes, num, tsToDateTime } from '../lib/format.js'
  import Icon from '../components/Icon.svelte'

  let d = $state(null)
  let sb = $state(null)
  let integ = $state(null)
  let checking = $state(false)
  let report = $state('')
  let pv = $state(null)
  let typed = $state('')
  let sbOn = $state(true), sbTime = $state('03:15'), sbDir = $state('')
  async function load() {
    try {
      d = await api.get('/api/diagnose')
      sb = await api.get('/api/selfbackup')
      sbOn = sb.on; sbTime = sb.time; sbDir = sb.dir_is_default ? '' : sb.dir
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  $effect(() => { app.dataVersion; load() })
  async function check() {
    checking = true
    try { integ = await api.post('/api/diagnose/integrity', { full: true }) } catch (e) { toast(e.message, { kind: 'error' }) } finally { checking = false }
  }
  async function copyReport() {
    const r = await api.get('/api/diagnose/report')
    report = r.text
    try { await navigator.clipboard.writeText(r.text); toast(t('diag.copied'), { kind: 'success' }) } catch { toast(t('diag.copy_manual'), { kind: 'warn' }) }
  }
  async function saveSb() {
    try { await api.put('/api/selfbackup', { on: sbOn, time: sbTime, dir: sbDir }); toast(t('common.saved'), { kind: 'success' }); load() } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function backupNow() {
    try { const r = await api.post('/api/selfbackup/create', {}); toast(t('diag.backup_done', { name: r.name }), { kind: 'success' }); load() } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function preview(name) {
    typed = ''
    try { pv = await api.get('/api/selfbackup/preview?name=' + encodeURIComponent(name)) } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function restore() {
    try {
      const r = await api.post('/api/selfbackup/restore', { name: pv.name, confirm: typed })
      toast(t('diag.restored', { before: r.saved_before }), { kind: 'success' })
      pv = null
      if (r.restarting) setTimeout(() => location.reload(), 6000)
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  const yes = (b) => (b ? t('diag.yes') : t('diag.no'))
  const age = (days) => (days == null ? '–' : t('diag.days_ago', { n: days < 1 ? '<1' : Math.round(days) }))
</script>

<div class="page" data-testid="diagnose-page">
  <div class="page-head">
    <div class="grow"><h1>{t('diag.title')}</h1><div class="sub">{t('diag.sub')}</div></div>
    <button class="btn" onclick={copyReport} data-testid="diag-report"><Icon name="log" size={18} />{t('diag.report')}</button>
  </div>
  {#if !d}
    <div class="empty">{t('common.loading')}</div>
  {:else}
    <div class="grid">
      <section class="card block" data-testid="diag-sources">
        <h2>{t('diag.sources')}</h2>
        <table class="tbl"><thead><tr><th>{t('diag.source')}</th><th>{t('diag.read')}</th><th>{t('diag.write')}</th><th>{t('diag.owner')}</th><th>{t('diag.free')}</th></tr></thead>
          <tbody>{#each d.sources as s}
            <tr class:bad={!s.ok} data-testid="diag-source-row"><td>{s.name} <span class="muted small">({t('diag.kind_' + s.kind, {})} · {t('workmode.' + s.mode)}{#if !s.online} · {t('diag.offline')}{/if})</span></td>
              <td>{yes(s.read)}</td><td>{s.need_write ? yes(s.write) : t('diag.not_needed')}</td><td>{s.uid ?? '–'}:{s.gid ?? '–'}</td><td>{s.free != null ? bytes(s.free) : '–'}</td></tr>
          {/each}</tbody></table>
        {#if d.sources.some((s) => !s.ok)}<p class="small warn" data-testid="diag-rights-hint">{t('diag.rights_hint', { uid: d.puid ?? '?', gid: d.pgid ?? '?' })}</p>{/if}
        <h3>{t('diag.targets')}</h3>
        <table class="tbl"><tbody>{#each d.targets as x}
          <tr class:bad={!x.write} data-testid="diag-target-row"><td>{t('diag.target_' + x.kind)}</td><td data-label={t('diag.write')}>{yes(x.write)}</td><td data-label={t('diag.owner')}>{x.uid ?? '–'}:{x.gid ?? '–'}</td><td data-label={t('diag.free')}>{x.free != null ? bytes(x.free) : '–'}</td></tr>
        {/each}</tbody></table>
      </section>

      <section class="card block" data-testid="diag-status">
        <h2>{t('diag.status')}</h2>
        <div class="kv"><span>{t('diag.app')}</span><b>{t('diag.running')}</b></div>
        <div class="kv"><span>{t('diag.worker')}</span><b class:badv={!d.processes.worker.ok} data-testid="diag-worker">{d.processes.worker.ok ? t('diag.running') : t('diag.not_seen')}</b></div>
        {#if d.processes.job}<div class="kv"><span>{t('diag.job')}</span><b>{d.processes.job.kind} · {d.processes.job.status}</b></div>{/if}
        <div class="kv"><span>{t('diag.last_scan')}</span><b data-testid="diag-last-scan">{age(d.last_scan.age_days)}</b></div>
        <div class="kv"><span>{t('diag.last_backup')}</span><b>{d.backup.configured ? age(d.backup.age_days) : t('diag.not_set')}</b></div>
        <div class="kv"><span>{t('diag.last_own_backup')}</span><b data-testid="diag-last-own">{age(d.selfbackup.age_days)}</b></div>
        <h3>{t('diag.models')}</h3>
        {#each d.models.filter((m) => m.key !== 'cache') as m}<div class="kv"><span>{t('diag.model_' + m.key)}</span><b>{m.present ? bytes(m.bytes) : t('diag.not_loaded')}</b></div>{/each}
        <h3>{t('diag.db')}</h3>
        <div class="kv"><span>index.db</span><b data-testid="diag-db-index">{(integ || d.integrity).index.result}</b></div>
        <div class="kv"><span>state.db</span><b data-testid="diag-db-state">{(integ || d.integrity).state.result}</b></div>
        <button class="btn small" onclick={check} disabled={checking} data-testid="diag-integrity">{checking ? t('common.loading') : t('diag.integrity')}</button>
        {#if integ}<div class="small muted" data-testid="diag-integrity-done">{t('diag.integrity_done', { s: integ.index.seconds + integ.state.seconds })}</div>{/if}
      </section>

      <section class="card block" data-testid="diag-connections">
        <h2>{t('diag.connections')}</h2>
        {#each d.connections as c}
          <div class="kv" data-testid={`diag-conn-${c.key}`}><span>{t('privacy.' + c.key)}</span><b class:on={c.on}>{c.on ? t('privacy.on') : t('privacy.off')}</b></div>
        {/each}
        <a href="#/help?s=privacy" class="small">{t('diag.to_privacy')}</a>
      </section>

      <section class="card block" data-testid="diag-selfbackup">
        <h2>{t('diag.selfbackup')}</h2>
        <p class="small muted">{t('diag.selfbackup_hint')}</p>
        <label class="chk"><input type="checkbox" bind:checked={sbOn} data-testid="sb-on" />{t('diag.sb_on')}</label>
        <label class="field">{t('diag.sb_time')}<input type="time" bind:value={sbTime} data-testid="sb-time" /></label>
        <label class="field">{t('diag.sb_dir')}<input bind:value={sbDir} placeholder={sb?.dir} data-testid="sb-dir" /></label>
        {#if sb?.dir_is_default}<p class="small warn" data-testid="sb-default-note">{t('diag.sb_default_note')}</p>{/if}
        <div class="row wrap">
          <button class="btn small primary" onclick={saveSb} data-testid="sb-save">{t('common.save')}</button>
          <button class="btn small" onclick={backupNow} data-testid="sb-now">{t('diag.sb_now')}</button>
        </div>
        {#if sb?.error}<p class="small warn">{sb.error}</p>{/if}
        <h3>{t('diag.sb_list')}</h3>
        {#if !sb?.items?.length}<p class="small muted" data-testid="sb-none">{t('diag.sb_none')}</p>{/if}
        {#each sb?.items || [] as it}
          <div class="bk" data-testid="sb-item"><span>{tsToDateTime(it.created)}{#if it.label} · <i>{t('diag.label_' + it.label)}</i>{/if}</span>
            <span class="muted small">{bytes(it.size)} · {num(it.counts?.files ?? 0)} {t('diag.entries')}</span>
            <button class="btn small" onclick={() => preview(it.name)} data-testid="sb-preview">{t('diag.restore_dots')}</button></div>
        {/each}
        <p class="small muted">{t('diag.sb_cli')} <code>docker compose exec app python -m koalasift.selfbackup restore &lt;{t('diag.file')}&gt; --yes</code></p>
      </section>
    </div>
    {#if report}<pre class="card report" data-testid="diag-report-text">{report}</pre>{/if}
  {/if}
</div>

{#if pv}
  <div class="overlay" role="presentation" onclick={(e) => { if (e.target === e.currentTarget) pv = null }}>
    <div class="card dlg" data-testid="sb-preview-dlg">
      <h2>{t('diag.restore_title')}</h2>
      <p>{t('diag.restore_from', { at: tsToDateTime(pv.created), v: pv.version })}</p>
      <table class="tbl"><thead><tr><th></th><th>{t('diag.in_backup')}</th><th>{t('diag.now')}</th></tr></thead><tbody>
        {#each ['files', 'albums', 'persons', 'decisions', 'actions'] as k}
          <tr><td>{t('diag.count_' + k)}</td><td data-testid={`sb-pv-${k}`}>{num(pv.counts[k] ?? 0)}</td><td>{num(pv.current[k] ?? 0)}</td></tr>
        {/each}</tbody></table>
      <p class="small muted">{t('diag.restore_note')}</p>
      <label class="field">{t('diag.restore_type', { word: t('diag.restore_word') })}<input bind:value={typed} data-testid="sb-confirm" /></label>
      <div class="row"><button class="btn danger" onclick={restore} disabled={typed.trim().toLowerCase() !== t('diag.restore_word').toLowerCase()} data-testid="sb-restore">{t('diag.restore')}</button>
        <button class="btn" onclick={() => (pv = null)}>{t('common.cancel')}</button></div>
    </div>
  </div>
{/if}

<style>
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(420px, 100%), 1fr)); gap: 14px; align-items: start; }
  .block { padding: 14px 16px; display: flex; flex-direction: column; gap: 6px; }
  .tbl { width: 100%; border-collapse: collapse; font-size: .88rem; }
  .tbl td, .tbl th { padding: 4px 6px; border-bottom: 1px solid var(--border); text-align: left; }
  tr.bad td { color: var(--red, #e55); }
  .kv { display: flex; justify-content: space-between; gap: 10px; font-size: .9rem; }
  .badv { color: var(--red, #e55); }
  b.on { color: var(--amber, #e9a23b); }
  .warn { color: var(--amber, #e9a23b); }
  .chk { display: inline-flex; gap: 6px; align-items: center; }
  .bk { display: flex; gap: 10px; align-items: center; justify-content: space-between; padding: 4px 0; border-bottom: 1px solid var(--border); }
  .report { white-space: pre-wrap; font-size: .8rem; margin-top: 14px; padding: 12px; }
  .overlay { position: fixed; inset: 0; background: rgba(0, 0, 0, .5); display: grid; place-items: center; z-index: 150; }
  .dlg { max-width: 560px; padding: 18px; display: flex; flex-direction: column; gap: 10px; }
</style>
