<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Setup assistant after the first login (while there is no source yet): language, first
  // source (suggests the mounted picture folder, usually /photos), dry run, the workflow.
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, toast } from '../lib/state.svelte.js'
  import { num } from '../lib/format.js'
  import Icon from './Icon.svelte'
  import LangSwitch from './LangSwitch.svelte'
  import FolderBrowser from './FolderBrowser.svelte'
  import Term from './Term.svelte'
  import SourceMode from './SourceMode.svelte'

  let { ondone } = $props()
  const STEPS = ['welcome', 'source', 'dryrun', 'analysis', 'flow']
  // which analyses run: preset "recommended" (everything except the video analysis)
  let parts = $state([])
  let chosen = $state({})
  let preset = {}
  api.get('/api/analysis').then((r) => { parts = r.parts.filter((p) => !p.always); preset = r.recommended; chosen = { ...r.recommended } }).catch(() => {})
  function pick(p, on) {
    const c = { ...chosen, [p.id]: on }
    // what it needs comes on along, what needs it goes off along
    const walk = (ids, v) => ids.forEach((i) => { if (c[i] !== v) { c[i] = v; const q = parts.find((x) => x.id === i); if (q) walk(v ? q.deps : q.needed_by, v) } })
    walk(on ? p.deps : p.needed_by, on)
    chosen = c
  }
  const isPreset = $derived(parts.length > 0 && parts.every((p) => !!chosen[p.id] === !!preset[p.id]))
  async function saveParts() {
    try { await api.put('/api/analysis', { all: chosen }); step = 4 } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  let step = $state(0)
  let updates = $state(true)       // notice about new versions (asked on a new installation)
  let autoScan = $state(app.me?.auto_scan ?? true)   // scheduled scan for the inbox
  let src = $state({ name: '', kind: 'folder', path: app.me?.suggested_source || '', nc_user: '', role: 'original', writable: true,
    mode: 'preserve' })   // new installations: the safer mode is preselected
  let browse = $state(false)
  let ncUsers = $state([])
  let added = $state(null)
  let err = $state('')
  let busy = $state(false)
  let dry = $state(app.me?.dry_run !== false)
  // the Nextcloud type is only offered when the chosen folder looks like a Nextcloud data folder
  let ncSeen = $state(false)
  if (src.path) api.get('/api/fs/browse?path=' + encodeURIComponent(src.path)).then(picked).catch(() => {})

  $effect(() => {
    if (!src.name && src.path) src.name = src.path.split('/').filter(Boolean).pop() || ''
  })
  function picked(at) {
    ncUsers = at.nc_users || []
    ncSeen = !!at.is_nextcloud
    if (!at.is_nextcloud && src.kind === 'nextcloud') src.kind = 'folder'
    if (at.is_nextcloud) { src.kind = 'nextcloud'; if (!src.nc_user && ncUsers.length) src.nc_user = ncUsers[0] }
    src.name = at.path.split('/').filter(Boolean).pop() || src.name
    browse = false
  }
  async function addSource() {
    busy = true; err = ''
    try {
      added = await api.post('/api/sources', src)
      await api.put('/api/work-mode', { mode: src.mode, apply: false })   // the chosen mode becomes the default (header switch)
      app.me = await api.get('/api/me')
      step = 2
    } catch (e) { err = e.message }
    busy = false
  }
  async function finish(startListing) {
    busy = true
    try {
      // version notice and scheduled scan: only when the step with the question was shown
      await api.put('/api/prefs', { wizard_done: true, dry_run: dry, ...(step >= 2 ? { update_check: updates ? 'on' : 'off', auto_scan: autoScan } : {}) })
      app.me = await api.get('/api/me')
      if (startListing) {
        await api.post('/api/jobs/list')
        toast(t('folders.list_now') + ' …')
      }
      app.dataVersion++
      location.hash = startListing ? '#/folders' : '#/'
      ondone?.()
    } catch (e) { toast(e.message, { kind: 'error' }) }
    busy = false
  }
</script>

<div class="wiz-wrap" data-testid="wizard">
  <section class="card wiz" data-testid="wizard-step" data-step={STEPS[step]}>
    <div class="top">
      <div class="dots">{#each STEPS as s, i}<span class="dot" class:on={i <= step}></span>{/each}</div>
      <button class="btn ghost small" onclick={() => finish(false)} data-testid="wizard-skip">{t('wizard.skip')}</button>
    </div>

    {#if step === 0}
      <div class="brand"><img src="/brand/koala.svg" alt="" width="84" height="84" /><h1 class="wordmark"><b>Koala</b><span>Sift</span></h1></div>
      <h2>{t('wizard.welcome_title')}</h2>
      <p>{t('wizard.welcome_text')}</p>
      <div class="field"><span>{t('settings.language')}</span><LangSwitch /></div>
      <div class="end"><button class="btn primary" onclick={() => (step = 1)} data-testid="wizard-next">{t('common.next')}</button></div>

    {:else if step === 1}
      <h2>{t('wizard.source_title')}</h2>
      <p>{t('wizard.source_text')}</p>
      {#if app.me?.suggested_source && src.path === app.me.suggested_source}
        <div class="note small"><Icon name="folder" size={16} />{t('wizard.suggested', { path: app.me.suggested_source })}</div>
      {/if}
      <div class="field"><span>{t('sources.path')}</span>
        <div class="pathrow">
          <code data-testid="wizard-source-path">{src.path || '–'}</code>
          <button class="btn small" onclick={() => (browse = !browse)} data-testid="wizard-browse">{t('wizard.other_folder')}</button>
        </div>
        {#if browse}<FolderBrowser bind:value={src.path} onpick={picked} />{/if}
      </div>
      <label class="field">{t('sources.name')}<input bind:value={src.name} data-testid="wizard-source-name" placeholder={t('sources.name_ph')} /></label>
      {#if ncSeen || src.kind === 'nextcloud'}
      <div class="field" data-testid="wizard-kind"><span>{t('sources.kind_label')}</span>
        <label class="row"><input type="radio" bind:group={src.kind} value="folder" />{t('sources.kind.folder')}</label>
        <div class="small muted ind">{t('sources.kind_help_folder')}</div>
        <label class="row"><input type="radio" bind:group={src.kind} value="nextcloud" data-testid="wizard-kind-nextcloud" />{t('sources.kind.nextcloud')}</label>
        <div class="small muted ind">{t('sources.kind_help_nextcloud')}</div>
        {#if src.kind === 'nextcloud'}
          <label class="field ind">{t('sources.nc_user')}
            {#if ncUsers.length}<select bind:value={src.nc_user}>{#each ncUsers as u}<option value={u}>{u}</option>{/each}</select>
            {:else}<input bind:value={src.nc_user} />{/if}
          </label>
        {/if}
      </div>
      {/if}
      <div class="field"><span><Term term="role">{t('sources.role')}</Term></span>
        <label class="row"><input type="radio" bind:group={src.role} value="original" />{t('common.role.original')}</label>
        <div class="small muted ind">{t('roles.original_short')}</div>
        <label class="row"><input type="radio" bind:group={src.role} value="backup" />{t('common.role.backup')}</label>
        <div class="small muted ind">{t('roles.backup_short')}</div>
      </div>
      <SourceMode bind:value={src.mode} testid="wizard-mode" />
      <label class="row"><input type="checkbox" bind:checked={src.writable} />{t('sources.writable')}</label>
      <div class="small muted">{src.mode === 'preserve' ? t('preserve.writable_hint')
        : t('wizard.writable_hint', { dir: app.me?.cleanup_dirname || '_KoalaSift-Cleanup' })}</div>
      {#if err}<div class="small err" data-testid="wizard-error">{err}</div>{/if}
      <div class="end">
        <button class="btn" onclick={() => (step = 0)}>{t('common.prev')}</button>
        <button class="btn primary" disabled={busy || !src.path || !src.name} onclick={addSource} data-testid="wizard-add-source">{t('wizard.add_source')}</button>
      </div>

    {:else if step === 2}
      <h2>{t('wizard.dry_title')}</h2>
      {#if added}<div class="note small" data-testid="wizard-added"><Icon name="check" size={16} />{t('wizard.added', { name: added.name, n: num(added.files || 0) })}</div>{/if}
      <p>{t('wizard.dry_text')}</p>
      <label class="row big"><input type="checkbox" bind:checked={dry} data-testid="wizard-dry" /><b><Term term="dry_run">{t('settings.dry_run')}</Term></b></label>
      <label class="row"><input type="checkbox" bind:checked={autoScan} data-testid="wizard-autoscan" />{t('wizard.autoscan')}</label>
      <label class="row"><input type="checkbox" bind:checked={updates} data-testid="wizard-updates" />{t('wizard.updates')}</label>
      <div class="end">
        <button class="btn primary" onclick={() => (step = 3)} data-testid="wizard-next">{t('common.next')}</button>
      </div>

    {:else if step === 3}
      <h2>{t('wizard.analysis_title')}</h2>
      <p>{t('wizard.analysis_text')}</p>
      <div class="row wrap">
        <button class="btn small" class:primary={isPreset} onclick={() => (chosen = { ...preset })} data-testid="wizard-analysis-recommended">{t('wizard.analysis_recommended')}</button>
        {#if isPreset}<span class="small muted">{t('wizard.analysis_is_recommended')}</span>{/if}
      </div>
      <div class="aparts">
        {#each parts as p (p.id)}
          <label class="row apart">
            <input type="checkbox" checked={!!chosen[p.id]} onchange={(e) => pick(p, e.currentTarget.checked)} data-testid={`wizard-analysis-${p.id}`} />
            <span><b>{t('analysis.name.' + p.id)}</b>{#if p.model} <span class="small muted">· {t('analysis.download', { mb: p.mb || '–' })}</span>{/if}<br />
              <span class="small muted">{t('analysis.desc.' + p.id)}</span>
              {#if p.privacy}<br /><span class="small privacy" data-testid={`wizard-privacy-${p.id}`}>{t('analysis.privacy')}</span>{/if}</span>
          </label>
        {/each}
      </div>
      <div class="small muted">{t('wizard.analysis_later')}</div>
      <div class="end">
        <button class="btn" onclick={() => (step = 2)}>{t('common.prev')}</button>
        <button class="btn primary" onclick={saveParts} data-testid="wizard-next">{t('common.next')}</button>
      </div>

    {:else}
      <h2>{t('wizard.flow_title')}</h2>
      <ol class="flow">
        <li><b>{t('flow.scan')}</b><span>{t('wizard.flow_scan')}</span></li>
        <li><b>{t('flow.check')}</b><span>{t('wizard.flow_check')}</span></li>
        <li><b><Term term="basket">{t('nav.basket')}</Term></b><span>{t('wizard.flow_basket')}</span></li>
        <li><b>{t('flow.purge')}</b><span>{t('wizard.flow_purge', { dir: app.me?.cleanup_dirname || '_KoalaSift-Cleanup' })}</span></li>
      </ol>
      <div class="end">
        <button class="btn" onclick={() => finish(false)} data-testid="wizard-finish-later">{t('wizard.later')}</button>
        <button class="btn primary" disabled={busy} onclick={() => finish(true)} data-testid="wizard-finish">{t('wizard.start_listing')}</button>
      </div>
    {/if}
  </section>
</div>

<style>
  .wiz-wrap { display: grid; place-items: start center; padding: 28px 16px; }
  .wiz { width: min(620px, 100%); display: flex; flex-direction: column; gap: 14px; padding: 26px; }
  .top { display: flex; align-items: center; justify-content: space-between; }
  .dots { display: flex; gap: 6px; }
  .dot { width: 26px; height: 5px; border-radius: 3px; background: var(--surface-3); }
  .dot.on { background: var(--ks-green); }
  .brand { display: flex; align-items: center; gap: 12px; }
  .brand h1 { margin: 0; font-size: 1.7rem; }
  h2 { margin: 0; font-size: 1.2rem; }
  p { margin: 0; line-height: 1.55; color: var(--text-2); }
  .field { display: flex; flex-direction: column; gap: 6px; }
  .field > span { font-weight: 500; }
  .row { display: flex; align-items: center; gap: 8px; }
  .row.big { font-size: 1.05rem; }
  .ind { margin-left: 26px; }
  .pathrow { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .pathrow code { padding: 4px 8px; border-radius: 6px; background: var(--ks-surface); }
  .aparts { display: flex; flex-direction: column; gap: 8px; max-height: 46vh; overflow: auto; padding-right: 4px; }
  .apart { align-items: flex-start; }
  .apart input { margin-top: 3px; }
  .privacy { color: var(--text-2); }
  .wrap { flex-wrap: wrap; }
  .note { display: flex; align-items: center; gap: 8px; padding: 8px 10px; border-radius: 8px; background: var(--ks-surface); }
  .end { display: flex; justify-content: flex-end; gap: 8px; margin-top: 6px; }
  .err { color: var(--text); background: rgba(220, 60, 60, .12); padding: 6px 10px; border-radius: 8px; }
  .flow { margin: 0; padding-left: 20px; display: flex; flex-direction: column; gap: 10px; }
  .flow li { line-height: 1.45; }
  .flow b { display: block; }
  .flow span { color: var(--text-2); }
</style>
