<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import ScanDialog from '../components/ScanDialog.svelte'
  import { storeSet } from '../lib/storage.js'
  import Term from '../components/Term.svelte'
  import { intlLocale, t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, cleanupDir, confirmDialog, jobBusyReason, toast } from '../lib/state.svelte.js'
  import { bytes, duration, num, relTime } from '../lib/format.js'
  import Icon from '../components/Icon.svelte'
  import Why from '../components/Why.svelte'
  import TreeNode from '../components/TreeNode.svelte'
  import Sources from '../components/Sources.svelte'
  import AccessWarning from '../components/AccessWarning.svelte'

  let roots = $state([])
  let listedAt = $state(null)
  let version = $state(0)
  let hideEmpty = $state(localStorage.getItem('ks-hide-empty') !== '0')
  let est = $state(null)
  let loaded = $state(false)

  const job = $derived(app.job)
  const active = $derived(job && ['queued', 'running', 'paused'].includes(job.status))
  const listing = $derived(active && job.kind === 'list')

  async function load() {
    const r = await api.get('/api/tree')
    roots = r.items
    listedAt = r.listed_at
    est = await api.get('/api/scan/estimate')
    loaded = true
  }
  function changed() { version++; load() }

  $effect(() => { app.dataVersion; load() })
  $effect(() => { storeSet('ks-hide-empty', hideEmpty ? '1' : '0') })
  // reload after a listing or scan finished
  let lastStatus = null
  $effect(() => {
    const s = job ? `${job.id}:${job.status}` : null
    if (lastStatus && s !== lastStatus && job && ['done', 'cancelled', 'error'].includes(job.status)) changed()
    lastStatus = s
  })

  async function startList() {
    try { await api.post('/api/jobs/list'); toast(t('folders.list_now') + ' …') } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function selectAll(all) {
    if (all && !(await confirmDialog(t('folders.select_all'), t('folders.select_all_confirm')))) return
    await api.post('/api/folders/select_all', { all })
    changed()
  }
  // scan dialog: which analyses run this time, duration, memory, how far each one is
  let scanAsk = $state(null)
  async function startScan() {
    const e = await api.get('/api/scan/estimate')
    est = e
    if (!e.folders) { toast(t('scan.nothing'), { kind: 'warn' }); return }
    scanAsk = e
  }
  async function runScan(choice) {
    scanAsk = null
    try { await api.post('/api/scan/start', choice) } catch (err) { toast(err.message, { kind: 'error' }) }
  }
  async function control(action) {
    try { await api.post('/api/jobs/control', { action }) } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  const pct = $derived(job?.total ? Math.min(100, (job.done / job.total) * 100) : 0)
</script>

<div class="page">
  <div class="page-head">
    <div><h1>{t('folders.title')}</h1><div class="sub">{t('folders.sub')}</div></div>
  </div>

  <AccessWarning {version} />
  <Sources />
  <div class="layout">
    <div class="leftcol">
    <section class="card tree">
      {#if loaded && !roots.length && !listing}
        <div class="empty">
          <Icon name="folder" size={48} />
          <h2>{t('folders.list_now')}</h2>
          <p>{t('folders.list_hint')}</p>
          <button class="btn primary big" onclick={startList}><Icon name="refresh" size={18} />{t('folders.list_now')}</button>
        </div>
      {:else}
        <div class="row wrap toolbar">
          <button class="btn small" onclick={() => selectAll(true)}>{t('folders.select_all')}</button>
          <button class="btn small" onclick={() => selectAll(false)}>{t('folders.select_none')}</button>
          <label class="row small"><input type="checkbox" bind:checked={hideEmpty} />{t('folders.hide_empty')}</label>
          <span class="spacer"></span>
          {#if listedAt}<span class="small muted">{t('folders.listed_at', { when: relTime(listedAt) })}</span>{/if}
          <button class="btn small ghost" onclick={startList} disabled={active} title={active ? jobBusyReason(t) : ''}><Icon name="refresh" size={16} />{t('folders.refresh')}</button>
        </div>
        {#if listing}
          <div class="listing"><div class="progress"><div style="width:100%" class="indet"></div></div>
            <span class="small muted">{job.phase} … {job.message || ''}</span></div>
        {/if}
        {#each roots as r (r.path)}
          <TreeNode node={r} {hideEmpty} {version} onchange={changed} />
        {/each}
      {/if}
    </section>

    <section class="card roles-help" data-testid="roles-help">
      <h2><Term term="role">{t('roles.title')}</Term></h2>
      <dl>
        <dt><span class="badge original">{t('common.role.original')}</span></dt>
        <dd>{t('roles.original', { dir: cleanupDir() })}</dd>
        <dt><span class="badge backup">{t('common.role.backup')}</span></dt>
        <dd>{t('roles.backup')}</dd>
        <dt><span class="badge excluded">{t('common.role.excluded')}</span></dt>
        <dd>{t('roles.excluded')}</dd>
      </dl>
      <p class="small muted">{t('roles.tie')}</p>
    </section>
    </div>

    <aside class="card scan">
      <h2>{t('scan.title')}</h2>
      {#if est}
        <div class="kv"><span>{t('scan.in_scope')}</span><b>{num(est.images_in_scope)}</b></div>
        <div class="kv"><span>{t('scan.indexed')}</span><b>{num(est.already_indexed)}</b></div>
        <div class="kv"><span>{t('scan.todo')}</span><b>{num(est.to_scan)} <span class="muted small">({bytes(est.bytes_to_scan)})</span></b></div>
        {#if est.to_recheck}<div class="kv" data-testid="est-recheck"><span>{t('scan.recheck')}</span><b>{num(est.to_recheck)}</b></div>{/if}
        <div class="kv"><span>{t('scan.duration')}</span><b>{duration(est.seconds)}</b></div>
        {#if est.rate_assumed}<div class="small muted">{t('scan.assumed')}</div>{/if}
      {/if}

      {#if job && job.kind === 'scan'}
        <div class="jobbox">
          <div class="row"><b>{t('scan.status.' + job.status)}</b><span class="spacer"></span>
            {#if job.errors}<span class="badge neutral">{t('scan.errors', { n: job.errors })}</span>{/if}</div>
          {#if job.phase && active}<div class="small muted">{job.phase}</div>{/if}
          {#if job.total}
            <div class="progress"><div style={`width:${pct}%`}></div></div>
            <div class="row small"><span>{num(job.done)} / {num(job.total)}</span><span class="spacer"></span>
              {#if job.status === 'running' && job.rate}<span>{t('scan.rate', { r: job.rate.toLocaleString(intlLocale()) })}</span>{/if}</div>
            {#if job.eta_seconds && job.status === 'running'}<div class="small muted">{t('scan.eta', { t: duration(job.eta_seconds) })}</div>{/if}
          {/if}
          {#if job.message}<div class="small muted">{job.message}</div>{/if}
        </div>
      {/if}

      <div class="buttons">
        {#if active && job.kind === 'scan'}
          {#if job.status === 'paused'}
            <button class="btn primary" onclick={() => control('resume')}><Icon name="play" size={18} />{t('scan.resume')}</button>
          {:else}
            <button class="btn" onclick={() => control('pause')}><Icon name="pause" size={18} />{t('scan.pause')}</button>
          {/if}
          <button class="btn ghost" onclick={() => control('cancel')}><Icon name="stop" size={18} />{t('scan.cancel')}</button>
        {:else}
          <button class="btn primary big" onclick={startScan} disabled={active || !est?.folders} data-testid="scan-start">
            <Icon name="play" size={18} />{job?.status === 'interrupted' || job?.status === 'cancelled' ? t('scan.restart') : t('scan.start')}
          </button>
          {#if active}<Why text={jobBusyReason(t)} testid="scan-why" />
          {:else if !est?.folders}<Why text={t('why.no_folders_tree')} testid="scan-why" />{/if}
        {/if}
      </div>
    </aside>
  </div>
</div>

{#if scanAsk}<ScanDialog est={scanAsk} onclose={() => (scanAsk = null)} onstart={runScan} />{/if}

<style>
  .layout { display: grid; grid-template-columns: 1fr 330px; gap: 18px; align-items: start; }
  .leftcol { display: flex; flex-direction: column; gap: 18px; min-width: 0; }
  .tree { padding: 10px; min-width: 0; }
  .roles-help h2 { font-size: 1rem; margin: 0 0 12px; }
  .roles-help dl { display: grid; grid-template-columns: max-content 1fr; gap: 10px 14px; margin: 0 0 12px; align-items: baseline; }
  .roles-help dd { margin: 0; color: var(--text-2); line-height: 1.5; }
  .toolbar { padding: 6px 8px 12px; border-bottom: 1px solid var(--border); margin-bottom: 8px; }
  .scan { position: sticky; top: 12px; display: flex; flex-direction: column; gap: 10px; }
  .kv { display: flex; justify-content: space-between; gap: 10px; font-size: .92rem; color: var(--text-2); }
  .kv b { color: var(--text); }
  .jobbox { background: var(--bg-2); border-radius: var(--radius-sm); padding: 12px; display: flex; flex-direction: column; gap: 8px; margin-top: 6px; }
  .buttons { display: flex; flex-direction: column; gap: 8px; margin-top: 8px; }
  .listing { padding: 8px; display: flex; flex-direction: column; gap: 6px; }
  .indet { animation: indet 1.2s infinite linear; background: linear-gradient(90deg, transparent, var(--ks-muted), transparent) !important; }
  @keyframes indet { from { transform: translateX(-100%) } to { transform: translateX(100%) } }
  @media (max-width: 1100px) { .layout { grid-template-columns: 1fr; } .scan { position: static; order: -1; } }
</style>
