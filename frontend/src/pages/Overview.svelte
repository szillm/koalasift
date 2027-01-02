<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import AnalysisStatus from '../components/AnalysisStatus.svelte'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, cleanupDir } from '../lib/state.svelte.js'
  import { bytes, num } from '../lib/format.js'
  import Icon from '../components/Icon.svelte'
  import { MODES, setWorkMode } from '../lib/workmode.js'

  let s = $state(null)
  let err = $state('')
  // the page shows its frame at once; numbers follow ("…" while loading, "–" if a part is unavailable)
  const br = $derived(s?.broken || null)
  const brokenTotal = $derived(br ? br.with + (br.unsure || 0) + br.without + (s.broken_count_suspect ? br.suspect || 0 : 0) : null)
  const n = (v) => (v == null ? (s ? '–' : '…') : num(v))
  const b = (v) => (v == null ? (s ? '–' : '…') : bytes(v))
  let flow = $state(null)
  let accessN = $state(0)
  $effect(() => {
    app.dataVersion
    api.get('/api/access').then((r) => (accessN = r.total)).catch(() => {})
    api.get('/api/stats').then((r) => { s = r; app.stats = r; err = '' }).catch((e) => (err = e.message))
    api.get('/api/flow').then((r) => (flow = r)).catch(() => {})
  })
  // inbox "X neu" and the one-time question about the version notice (existing installations)
  let inboxN = $state(null)
  $effect(() => { app.dataVersion; api.get('/api/inbox/count').then((r) => (inboxN = r.n)).catch(() => {}) })
  async function setUpdates(v) {
    try { await api.put('/api/prefs', { update_check: v }); if (app.me) app.me.update_check = v } catch (e) { /* ignore */ }
  }
  const wm = $derived(app.me?.work_mode || 'cleanup')
  const pct = (a, b) => (b ? Math.min(100, Math.round((a / b) * 100)) : 0)
</script>

<div class="page">
  <div class="page-head">
    <div><h1>{t('dash.title')}</h1><div class="sub">{t('dash.sub')}</div></div>
  </div>
  {#if err}<div class="card" data-testid="dash-error">{t('dash.error', { error: err })}</div>{/if}
  {#if s?.partial?.length}<div class="card" data-testid="dash-partial">{t('dash.partial')}</div>{/if}
  {#if s?.occ_pending}
      <a class="card occ" href="#/cleanup"><Icon name="warn" /> {t('dash.occ_pending')} <b>{t('dash.occ_link')}</b></a>
  {/if}
    {#if accessN}
      <a class="card occ" href="#/folders" data-testid="dash-access"><Icon name="warn" /> {t('dash.access', { n: num(accessN) })} <b>{t('dash.access_link')}</b></a>
    {/if}
    {#if app.me && !app.me.update_check}
      <div class="card ask" data-testid="dash-update-ask">
        <div><b>{t('updates.ask_title')}</b><div class="small muted">{t('updates.ask_text')}</div></div>
        <button class="btn primary" onclick={() => setUpdates('on')} data-testid="dash-update-on">{t('updates.ask_yes')}</button>
        <button class="btn" onclick={() => setUpdates('off')} data-testid="dash-update-off">{t('updates.ask_no')}</button>
      </div>
    {/if}
    <a class="card inbox" href="#/inbox" data-testid="dash-inbox"><Icon name="inbox" />
      <span><b data-testid="dash-inbox-n">{inboxN == null ? '…' : t('inbox.n_new', { n: num(inboxN) })}</b> · {t('inbox.dash')}</span>
      <span class="small muted">{app.me?.auto_scan ? t('inbox.dash_auto') : t('inbox.dash_manual')}</span></a>
    <section class="modes" data-testid="dash-modes" aria-label={t('workmode.label')}>
      {#each MODES as m}
        <button class="mcard" class:on={wm === m} aria-pressed={wm === m} onclick={() => setWorkMode(m)} data-testid={`dash-mode-${m}`}>
          <div class="mhead"><span class="radio"></span><b>{t('workmode.' + m)}</b>{#if wm === m}<span class="tag">{t('workmode.active')}</span>{/if}</div>
          <div class="small"><span class="muted">{t('workmode.happens')}</span> {t('workmode.happens_' + m, { dir: cleanupDir() })}</div>
          <div class="small"><span class="muted">{t('workmode.never')}</span> {t('workmode.never_' + m)}</div>
        </button>
      {/each}
      <a class="mcard dry" class:on={app.me?.dry_run} href="#/settings" data-testid="dash-mode-dry">
        <div class="mhead"><span class="dot"></span><b>{app.me?.dry_run ? t('top.dryrun') : t('top.live')}</b></div>
        <div class="small">{t(app.me?.dry_run ? 'workmode.dry_on' : 'workmode.dry_off')}</div>
        <div class="small muted">{t('workmode.dry_change')}</div>
      </a>
    </section>
    <section class="flow" data-testid="flow" aria-label={t('flow.title')}>
      <a class="step" href="#/folders" data-testid="flow-scan">
        <div class="no">1</div><div class="name">{t('flow.scan')}</div>
        <div class="hint">{!s ? '…' : s.images ? t('flow.scan_n', { n: num(s.images) }) : t('flow.scan_none')}</div>
      </a>
      <span class="arrow" aria-hidden="true">→</span>
      <a class="step" href="#/broken" data-testid="flow-check">
        <div class="no">2</div><div class="name">{t('flow.check')}</div>
        <div class="hint">{t('flow.check_n', { b: n(brokenTotal), d: n(s?.groups) })}</div>
        {#if flow}<div class="hint">{t('flow.check_n2', { s: num(flow.suggestions ?? 0), p: num(flow.persons) })}</div>{/if}
      </a>
      <span class="arrow" aria-hidden="true">→</span>
      <a class="step" href="#/review" data-testid="flow-sort">
        <div class="no">3</div><div class="name">{t('flow.sort')}</div>
        {#if flow}
          <div class="hint" data-testid="flow-reviewed">{t('flow.sort_n', { r: num(flow.reviewed), n: num(flow.images) })}</div>
          <div class="bar"><div style={`width:${pct(flow.reviewed, flow.images)}%`}></div></div>
          <div class="hint">{t('flow.basket', { rm: num(flow.bins.remove), k: num(flow.bins.keep) })}</div>
        {/if}
      </a>
      <span class="arrow" aria-hidden="true">→</span>
      <a class="step" href="#/cleanup" data-testid="flow-purge">
        <div class="no">4</div><div class="name">{t('flow.purge')}</div>
        {#if flow}<div class="hint">{t('flow.purge_n', { n: num(flow.cleanup.files ?? 0), dir: cleanupDir(), size: bytes(flow.cleanup.bytes ?? 0) })}</div>{/if}
      </a>
      <span class="arrow" aria-hidden="true">→</span>
      <a class="step" href="#/events" data-testid="flow-organize">
        <div class="no">5</div><div class="name">{t('flow.organize')}</div>
        {#if flow}<div class="hint" data-testid="flow-organize-n">{t('flow.organize_n', { e: num(flow.events ?? 0), a: num(flow.albums ?? 0) })}</div>{/if}
      </a>
    </section>
    <div class="kpis">
      <a class="kpi" href="#/folders"><div class="label">{t('dash.images')}</div><div class="value">{n(s?.images)}</div><div class="hint">{b(s?.bytes)}</div></a>
      <a class="kpi" href="#/broken"><div class="label">{t('dash.broken')}</div>
        <div class="value" class:red={brokenTotal > 0} data-testid="kpi-broken">{n(brokenTotal)}</div>
        {#if br}<div class="hint">{t('dash.broken_sub', { with: num(br.with), unsure: num(br.unsure || 0), without: num(br.without) })}
          {#if br.suspect && !s.broken_count_suspect} · {t('dash.suspect', { n: num(br.suspect) })}{/if}</div>{/if}</a>
      <a class="kpi" href="#/dupes"><div class="label">{t('dash.groups')}</div><div class="value">{n(s?.groups)}</div>
        {#if s?.groups != null}<div class="hint">{t('dash.groups_sub', { exact: num(s.groups_exact), similar: num(s.groups_similar) })}</div>{/if}</a>
      <a class="kpi" href="#/dupes"><div class="label">{t('dash.savings')}</div><div class="value">{b(s?.savings)}</div>
        {#if s?.savings != null}<div class="hint">{t('dash.savings_sub', { exact: bytes(s.savings_exact) })}</div>{/if}</a>
      <a class="kpi" href="#/log"><div class="label">{t('dash.removed')}</div><div class="value green">{b(s?.removed_bytes)}</div>
        {#if s}<div class="hint">{t('dash.removed_sub', { n: num(s.removed), r: num(s.replaced) })}</div>{/if}</a>
    </div>
    {#if s?.images > 0}<div class="astat"><AnalysisStatus compact testid="dash-analysis" /></div>{/if}
    {#if s?.images === 0}
      <div class="card start">
        <h2>{t('dash.start_title')}</h2>
        <ol>
          <li>{t('dash.start_1')}</li>
          <li>{t('dash.start_2')}</li>
          <li>{t('dash.start_3')}</li>
        </ol>
        <a class="btn primary" href="#/folders"><Icon name="folder" size={18} />{t('dash.to_folders')}</a>
      </div>
    {/if}
</div>

<style>
  .astat { margin-top: 14px; }
  .ask { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; padding: 12px 16px; margin-bottom: 12px; }
  .ask > div { flex: 1; min-width: 220px; }
  .card.inbox { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; padding: 12px 16px; margin-bottom: 12px; color: var(--text); }
  .card.inbox:hover { text-decoration: none; }
  .modes { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr)); gap: 10px; margin-bottom: 16px; }
  .mcard { text-align: left; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px 14px;
    color: var(--text); font: inherit; cursor: pointer; display: flex; flex-direction: column; gap: 4px; }
  .mcard:hover { text-decoration: none; border-color: var(--ks-anthrazit); }
  .mcard.on { border-color: var(--text-2); background: var(--surface-2); }
  .mhead { display: flex; align-items: center; gap: 8px; }
  .radio { width: 14px; height: 14px; border-radius: 50%; border: 2px solid var(--muted); flex-shrink: 0; }
  .mcard.on .radio { border-color: var(--text); background: radial-gradient(var(--text) 40%, transparent 45%); }
  .mcard .tag { font-size: .72rem; background: var(--surface-3); padding: 1px 8px; border-radius: 999px; margin-left: auto; }
  .mcard.dry .dot { width: 10px; height: 10px; border-radius: 50%; background: currentColor; }
  .mcard.dry.on { color: var(--amber); background: var(--amber-soft); border-color: transparent; }
  .mcard.dry.on .small { color: var(--text); }
  .flow { display: flex; flex-wrap: wrap; align-items: stretch; gap: 8px; margin-bottom: 20px; }
  .step { flex: 1 1 170px; min-width: 150px; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    padding: 14px; color: var(--text); display: flex; flex-direction: column; gap: 4px; transition: border-color .15s; }
  .step:hover { text-decoration: none; border-color: var(--ks-anthrazit); }
  .no { width: 24px; height: 24px; border-radius: 50%; background: var(--surface-3); display: grid; place-items: center; font-size: .8rem; font-weight: 650; }
  .name { font-weight: 650; }
  .arrow { align-self: center; color: var(--muted); }
  .bar { height: 6px; border-radius: 3px; background: var(--surface-3); overflow: hidden; margin: 2px 0; }
  .bar div { height: 100%; background: var(--ks-anthrazit, #555); }
  @media (max-width: 820px) { .arrow { display: none; } }
  .kpis { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(220px, 100%), 1fr)); gap: 14px; }
  .kpi { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 18px; color: var(--text); transition: border-color .15s, transform .15s; }
  .kpi:hover { text-decoration: none; border-color: var(--ks-anthrazit); transform: translateY(-1px); }
  .label { color: var(--muted); font-size: .88rem; }
  .value { font-size: 2rem; font-weight: 650; letter-spacing: -0.02em; margin: 6px 0 2px; }
  .value.red { color: var(--ks-text); }
  .value.green { color: var(--ks-text); }
  .hint { color: var(--text-2); font-size: .85rem; }
  .start { margin-top: 22px; display: flex; flex-direction: column; gap: 10px; align-items: flex-start; }
  .start ol { margin: 0; padding-left: 20px; color: var(--text-2); line-height: 1.9; }
  .occ { display: flex; align-items: center; gap: 10px; margin-bottom: 16px; color: var(--text); border-color: var(--ks-anthrazit); background: var(--ks-surface); }
</style>
