<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Settings: scheduled scan (inbox), notice about new versions, warning without a recent backup.
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, toast } from '../lib/state.svelte.js'
  import { tsToDateTime } from '../lib/format.js'

  let p = $state(null)
  let upd = $state(null)
  let bk = $state(null)
  let bkPass = $state('')
  let bkStatus = $state(null)
  $effect(() => {
    api.get('/api/prefs').then((r) => (p = r))
    api.get('/api/updates').then((r) => (upd = r)).catch(() => {})
    api.get('/api/backup').then((r) => (bk = r)).catch(() => {})
  })
  async function save(patch) {
    try {
      p = await api.put('/api/prefs', patch)
      if (app.me) { app.me.auto_scan = p.auto_scan; app.me.update_check = p.update_check }
      toast(t('settings.saved'), { kind: 'success' })
      if ('update_check' in patch) upd = await api.get('/api/updates')
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function checkNow() {
    try { upd = await api.post('/api/updates/check', {}) } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function saveBackup() {
    try {
      const body = { kind: bk.kind, url: bk.url, path: bk.path, days: Number(bk.days) || 2, user: bk.user }
      if (bkPass) body.password = bkPass
      bk = await api.put('/api/backup', body)
      bkPass = ''
      bkStatus = await api.get('/api/backup/status?fresh=1')
      toast(t('settings.saved'), { kind: 'success' })
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
</script>

{#if p}
  <section class="card settings-section" data-testid="settings-autoscan">
    <h2>{t('autoscan.title')}</h2>
    <label class="row"><input type="checkbox" checked={p.auto_scan} onchange={(e) => save({ auto_scan: e.currentTarget.checked })} data-testid="autoscan-on" />{t('autoscan.on')}</label>
    <label class="field">{t('autoscan.time')}<input type="time" value={p.auto_scan_time} onchange={(e) => save({ auto_scan_time: e.currentTarget.value })} data-testid="autoscan-time" /></label>
    <div class="small muted">{t('autoscan.hint')}</div>
    {#if p.auto_scan_last}<div class="small muted" data-testid="autoscan-last">{t('autoscan.last', { day: p.auto_scan_last })}</div>{/if}
  </section>
  <section class="card settings-section" data-testid="settings-updates">
    <h2>{t('updates.title')}</h2>
    <label class="row"><input type="checkbox" checked={p.update_check === 'on'} onchange={(e) => save({ update_check: e.currentTarget.checked ? 'on' : 'off' })} data-testid="updates-on" />{t('updates.on')}</label>
    <div class="small muted">{t('updates.hint')}</div>
    {#if upd && p.update_check === 'on'}
      <div class="small" data-testid="updates-status">
        {#if upd.newer}{t('updates.available', { v: upd.latest })} {#if upd.notes}<a href={upd.notes} target="_blank" rel="noopener">{t('updates.notes')}</a>{/if}
          <div class="small">{t('updates.how', { cmd: upd.command })}</div>
        {:else if upd.checked_at}{t('updates.current', { v: upd.current })}{/if}
        {#if upd.checked_at}<span class="muted"> · {t('updates.checked', { at: tsToDateTime(upd.checked_at) })}</span>{/if}
        {#if upd.error}<span class="muted"> · {t('updates.failed')}</span>{/if}
      </div>
      <button class="btn small" onclick={checkNow} data-testid="updates-check">{t('updates.check_now')}</button>
    {/if}
  </section>
{/if}
{#if bk}
  <section class="card settings-section" data-testid="settings-backup">
    <h2>{t('backup.title')}</h2>
    <div class="small muted">{t('backup.hint')}</div>
    <label class="field">{t('backup.kind')}
      <select bind:value={bk.kind} data-testid="backup-kind">
        <option value="">{t('backup.kind_off')}</option>
        <option value="api">{t('backup.kind_api')}</option>
        <option value="path">{t('backup.kind_path')}</option>
      </select>
    </label>
    {#if bk.kind === 'api'}
      <label class="field">{t('backup.url')}<input bind:value={bk.url} placeholder="http://backup-server:9898/…" data-testid="backup-url" /></label>
      <div class="small muted">{t('backup.url_hint')}</div>
      <label class="field">{t('backup.user')}<input bind:value={bk.user} autocomplete="off" data-testid="backup-user" /></label>
      <label class="field">{t('backup.password')}<input type="password" bind:value={bkPass} autocomplete="new-password"
        placeholder={bk.has_password ? t('backup.password_kept') : ''} data-testid="backup-password" /></label>
    {:else if bk.kind === 'path'}
      <label class="field">{t('backup.path')}<input bind:value={bk.path} placeholder="/media/backup/.last-backup" data-testid="backup-path" /></label>
    {/if}
    {#if bk.kind}<label class="field">{t('backup.days')}<input type="number" min="0.5" step="0.5" bind:value={bk.days} data-testid="backup-days" /></label>{/if}
    <div class="row"><button class="btn" onclick={saveBackup} data-testid="backup-save">{t('common.save')}</button></div>
    {#if bkStatus?.configured}
      <div class="small" data-testid="backup-status">
        {#if bkStatus.last}{t('backup.last', { at: tsToDateTime(bkStatus.last) })}{:else}{t('backup.none_found')}{/if}
        {#if bkStatus.error} · {t('backup.error', { e: bkStatus.error })}{/if}
        {#if bkStatus.stale} · <b>{t('backup.stale')}</b>{/if}
      </div>
    {/if}
  </section>
{/if}
