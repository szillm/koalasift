<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, cleanupDir } from '../lib/state.svelte.js'
  import { bytes, num } from '../lib/format.js'
  import Icon from '../components/Icon.svelte'

  let s = $state(null)
  let err = $state('')
  const brokenTotal = $derived(s ? s.broken.with + (s.broken.unsure || 0) + s.broken.without + (s.broken_count_suspect ? s.broken.suspect || 0 : 0) : 0)
  let flow = $state(null)
  let accessN = $state(0)
  $effect(() => {
    app.dataVersion
    api.get('/api/access').then((r) => (accessN = r.total)).catch(() => {})
    api.get('/api/stats').then((r) => { s = r; app.stats = r }).catch((e) => (err = e.message))
    api.get('/api/flow').then((r) => (flow = r)).catch(() => {})
  })
  const showSoon = $derived(app.me?.show_soon !== false)
  const pct = (a, b) => (b ? Math.min(100, Math.round((a / b) * 100)) : 0)
</script>

<div class="page">
  <div class="page-head">
    <div><h1>{t('dash.title')}</h1><div class="sub">{t('dash.sub')}</div></div>
  </div>
  {#if err}<div class="card">{err}</div>{/if}
  {#if s}
    {#if s.occ_pending}
      <a class="card occ" href="#/cleanup"><Icon name="warn" /> {t('dash.occ_pending')} <b>{t('dash.occ_link')}</b></a>
    {/if}
    {#if accessN}
      <a class="card occ" href="#/folders" data-testid="dash-access"><Icon name="warn" /> {t('dash.access', { n: num(accessN) })} <b>{t('dash.access_link')}</b></a>
    {/if}
    <section class="flow" data-testid="flow" aria-label={t('flow.title')}>
      <a class="step" href="#/folders" data-testid="flow-scan">
        <div class="no">1</div><div class="name">{t('flow.scan')}</div>
        <div class="hint">{s.images ? t('flow.scan_n', { n: num(s.images) }) : t('flow.scan_none')}</div>
      </a>
      <span class="arrow" aria-hidden="true">→</span>
      <a class="step" href="#/broken" data-testid="flow-check">
        <div class="no">2</div><div class="name">{t('flow.check')}</div>
        <div class="hint">{t('flow.check_n', { b: num(brokenTotal), d: num(s.groups) })}</div>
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
      {#if showSoon}
        <span class="arrow" aria-hidden="true">→</span>
        <a class="step soon" href="#/events" data-testid="flow-organize">
          <div class="no">5</div><div class="name">{t('flow.organize')} <span class="tag">{t('nav.soon')}</span></div>
          <div class="hint">{t('flow.organize_n')}</div>
        </a>
      {/if}
    </section>
    <div class="kpis">
      <a class="kpi" href="#/folders"><div class="label">{t('dash.images')}</div><div class="value">{num(s.images)}</div><div class="hint">{bytes(s.bytes)}</div></a>
      <a class="kpi" href="#/broken"><div class="label">{t('dash.broken')}</div>
        <div class="value" class:red={brokenTotal > 0} data-testid="kpi-broken">{num(brokenTotal)}</div>
        <div class="hint">{t('dash.broken_sub', { with: num(s.broken.with), unsure: num(s.broken.unsure || 0), without: num(s.broken.without) })}
          {#if s.broken.suspect && !s.broken_count_suspect} · {t('dash.suspect', { n: num(s.broken.suspect) })}{/if}</div></a>
      <a class="kpi" href="#/dupes"><div class="label">{t('dash.groups')}</div><div class="value">{num(s.groups)}</div>
        <div class="hint">{t('dash.groups_sub', { exact: num(s.groups_exact), similar: num(s.groups_similar) })}</div></a>
      <a class="kpi" href="#/dupes"><div class="label">{t('dash.savings')}</div><div class="value">{bytes(s.savings)}</div>
        <div class="hint">{t('dash.savings_sub', { exact: bytes(s.savings_exact) })}</div></a>
      <a class="kpi" href="#/log"><div class="label">{t('dash.removed')}</div><div class="value green">{bytes(s.removed_bytes)}</div>
        <div class="hint">{t('dash.removed_sub', { n: num(s.removed), r: num(s.replaced) })}</div></a>
    </div>
    {#if s.images === 0}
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
  {/if}
</div>

<style>
  .flow { display: flex; flex-wrap: wrap; align-items: stretch; gap: 8px; margin-bottom: 20px; }
  .step { flex: 1 1 170px; min-width: 150px; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    padding: 14px; color: var(--text); display: flex; flex-direction: column; gap: 4px; transition: border-color .15s; }
  .step:hover { text-decoration: none; border-color: var(--ks-anthrazit); }
  .step.soon { opacity: .6; }
  .no { width: 24px; height: 24px; border-radius: 50%; background: var(--surface-3); display: grid; place-items: center; font-size: .8rem; font-weight: 650; }
  .name { font-weight: 650; }
  .tag { font-size: .7rem; font-weight: 500; background: var(--surface-3); color: var(--muted); padding: 1px 7px; border-radius: 999px; }
  .arrow { align-self: center; color: var(--muted); }
  .bar { height: 6px; border-radius: 3px; background: var(--surface-3); overflow: hidden; margin: 2px 0; }
  .bar div { height: 100%; background: var(--ks-anthrazit, #555); }
  @media (max-width: 820px) { .arrow { display: none; } }
  .kpis { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 14px; }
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
