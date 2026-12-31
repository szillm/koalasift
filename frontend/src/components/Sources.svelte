<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Sources ("libraries"): list, add, change, remove. Paths are chosen in a folder browser,
  // only below the areas the administrator allowed (KS_ALLOWED_ROOTS).
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, cleanupDir, confirmDialog, toast } from '../lib/state.svelte.js'
  import { num } from '../lib/format.js'
  import Icon from './Icon.svelte'
  import SourceMode from './SourceMode.svelte'
  import Modal from './Modal.svelte'
  import FolderBrowser from './FolderBrowser.svelte'

  let data = $state(null)
  let edit = $state(null)      // { id?, name, kind, path, nc_user, role, writable }
  let ncUsers = $state([])
  let busy = $state(false)
  let err = $state('')

  async function load() { data = await api.get('/api/sources') }
  $effect(() => { app.dataVersion; load() })

  async function refreshMe() { app.me = await api.get('/api/me') }
  function add() { err = ''; edit = { name: '', kind: 'folder', path: '', nc_user: '', role: 'original', writable: true, mode: app.me?.work_mode || 'cleanup' } }
  function change(s) { err = ''; davTest = null; edit = { id: s.id, name: s.name, kind: s.kind, path: s.path, nc_user: s.nc_user || '', role: s.role, writable: s.writable, mode: s.mode || 'cleanup',
    url: s.url || '', user: s.user || '', password: '' } }
  // WebDAV (Nextcloud, other clouds, NAS): URL, user, app password; new ones default to "Bewahren & Sortieren"
  function addDav() { err = ''; davTest = null; edit = { name: '', kind: 'webdav', path: '', url: '', user: '', password: '', role: 'original', writable: true, mode: 'preserve' } }
  let davTest = $state(null)
  async function testDav() {
    davTest = { busy: true }
    try { const r = await api.post('/api/sources/webdav/test', { url: edit.url, user: edit.user, password: edit.password }); davTest = { ok: true, ...r } }
    catch (e) { davTest = { ok: false, error: e.message } }
  }
  async function relist(s) {
    try { const r = await api.post(`/api/sources/${s.id}/webdav/list`); s.webdav = r
      toast(t('webdav.listed', { n: num(r.files), gb: (r.bytes / 1e9).toFixed(1) }), { kind: 'success', timeout: 8000 }) }
    catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function save() {
    busy = true; err = ''
    try {
      if (edit.id) await api.put(`/api/sources/${edit.id}`, edit)
      else await api.post('/api/sources', edit)
      toast(t(edit.id ? 'sources.saved' : 'sources.added', { name: edit.name }), { kind: 'success' })
      edit = null
      await refreshMe()
      app.dataVersion++
    } catch (e) { err = e.message }
    busy = false
  }
  async function remove(s) {
    const ok = await confirmDialog(t('sources.remove_title', { name: s.name }), t('sources.remove_text', { n: num(s.files), dir: cleanupDir() }),
      { okLabel: t('sources.remove'), danger: true })
    if (!ok) return
    try {
      await api.del(`/api/sources/${s.id}`)
      toast(t('sources.removed', { name: s.name }), { kind: 'success' })
      await refreshMe()
      app.dataVersion++
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  let ncSeen = $state(false)     // Nextcloud type only offered for a folder that looks like one
  function picked(at) {
    ncUsers = at.nc_users || []
    ncSeen = !!at.is_nextcloud
    if (at.is_nextcloud) { edit.kind = 'nextcloud'; if (!edit.nc_user && ncUsers.length) edit.nc_user = ncUsers[0] }
    if (!edit.name) edit.name = at.path.split('/').filter(Boolean).pop() || ''
  }
</script>

<section class="card sources" data-testid="sources">
  <div class="head">
    <h2>{t('sources.title')}</h2>
    <span class="small muted grow">{t('sources.hint')}</span>
    <button class="btn small" onclick={add} data-testid="source-add"><Icon name="folder" size={16} />{t('sources.add')}</button>
    <button class="btn small" onclick={addDav} data-testid="source-add-webdav"><Icon name="cloud" size={16} />{t('webdav.add')}</button>
  </div>
  {#if data}
    {#if !data.items.length}<div class="small muted" data-testid="sources-none">{t('sources.none')}</div>{/if}
    <div class="list">
      {#each data.items as s (s.id)}
        <div class="src" class:offline={!s.online} data-testid="source-row" data-prefix={s.prefix}>
          <div class="main">
            <div><b>{s.name}</b>
              <span class="badge {s.online ? '' : 'neutral'}" data-testid="source-state">{s.online ? t('sources.online') : t('sources.offline')}</span>
              <span class="badge neutral">{t('sources.kind.' + s.kind)}{s.nc_user ? ' · ' + s.nc_user : ''}</span>
              <span class="badge {s.role === 'backup' ? 'backup' : 'original'}">{t('common.role.' + s.role)}</span>
              {#if !s.writable}<span class="badge neutral">{t('sources.readonly')}</span>{/if}
              {#if s.mode === 'preserve'}<span class="badge archive" data-testid="source-archive">{t('preserve.mode_preserve')}</span>{/if}
              {#if s.differs}<span class="badge differs" title={t('workmode.differs_hint', { mode: t('workmode.' + (app.me?.work_mode || 'cleanup')) })}
                data-testid="source-differs">{t('workmode.differs')}</span>{/if}
            </div>
            <div class="small muted path">{s.kind === 'webdav' ? s.url : s.root} · {t('sources.files', { n: num(s.files) })}</div>
            {#if s.kind === 'webdav'}<div class="small muted" data-testid="source-webdav-info">{t('webdav.info', { user: s.user || '–', n: num(s.webdav?.files ?? 0), gb: ((s.webdav?.bytes ?? 0) / 1e9).toFixed(1) })}
              <button class="linkbtn" onclick={() => relist(s)} data-testid="source-webdav-list">{t('webdav.relist')}</button></div>{/if}
            {#if !s.online}<div class="small off" data-testid="source-offline-hint">{t('sources.offline_hint', { why: s.offline_reason })}</div>{/if}
          </div>
          <button class="btn small" onclick={() => change(s)} data-testid="source-edit">{t('sources.edit')}</button>
          {#if data.items.length > 1}<button class="btn small" onclick={() => remove(s)} data-testid="source-remove">{t('sources.remove')}</button>{/if}
        </div>
      {/each}
    </div>
    <div class="small muted">{t('sources.areas_hint', { roots: data.allowed_roots.join(', ') })}</div>
  {/if}
</section>

{#if edit}
  <Modal title={edit.id ? t('sources.edit_title') : t('sources.add_title')} onclose={() => (edit = null)}>
    <div class="form" data-testid="source-form">
      <label class="field">{t('sources.name')}<input bind:value={edit.name} data-testid="source-name" placeholder={t('sources.name_ph')} /></label>
      {#if edit.kind === 'webdav'}
        <label class="field">{t('webdav.url')}<input bind:value={edit.url} disabled={!!edit.id} placeholder="https://cloud.example/remote.php/dav/files/USER/Photos" data-testid="source-webdav-url" /></label>
        {#if edit.url && edit.url.startsWith('http://')}<div class="small warnline" data-testid="source-webdav-http">{t('webdav.http_warn')}</div>{/if}
        <label class="field">{t('webdav.user')}<input bind:value={edit.user} autocomplete="off" data-testid="source-webdav-user" /></label>
        <label class="field">{edit.id ? t('webdav.password_new') : t('webdav.password')}<input type="password" bind:value={edit.password} autocomplete="new-password" data-testid="source-webdav-password" /></label>
        <div class="small muted">{t('webdav.password_hint')}</div>
        {#if !edit.id}
          <div class="row"><button class="btn small" onclick={testDav} disabled={!edit.url || davTest?.busy} data-testid="source-webdav-test">{t('webdav.test')}</button>
            {#if davTest?.ok}<span class="small" data-testid="source-webdav-ok">{t('webdav.test_ok', { f: num(davTest.folders), n: num(davTest.files) })}</span>
            {:else if davTest?.error}<span class="small err" data-testid="source-webdav-fail">{davTest.error}</span>{/if}</div>
          <div class="small muted">{t('webdav.mirror_hint')}</div>
        {/if}
      {:else}
      <div class="field">{t('sources.path')}
        <FolderBrowser bind:value={edit.path} onpick={picked} />
        <div class="small path" data-testid="source-path">{edit.path || '–'}</div>
      </div>
      {/if}
      {#if !edit.id && app.me?.show_soon !== false}
        <div class="small muted" data-testid="sources-soon">{t('nav.soon')}: <span title={t('soon.immich_hint')}>{t('soon.immich')}</span> ·
          <span title={t('soon.icloud_hint')}>{t('soon.icloud')}</span> – {t('soon.icloud_hint')}</div>
      {/if}
      {#if !edit.id && edit.kind !== 'webdav' && (ncSeen || edit.kind === 'nextcloud' || data.items.some((x) => x.kind === 'nextcloud'))}
        <label class="field">{t('sources.kind_label')}
          <select bind:value={edit.kind} data-testid="source-kind">
            <option value="folder">{t('sources.kind.folder')}</option>
            <option value="nextcloud">{t('sources.kind.nextcloud')}</option>
          </select>
          <span class="small muted">{t(edit.kind === 'nextcloud' ? 'sources.kind_help_nextcloud' : 'sources.kind_help_folder')}</span>
        </label>
        {#if edit.kind === 'nextcloud'}
          <label class="field">{t('sources.nc_user')}
            {#if ncUsers.length}
              <select bind:value={edit.nc_user}>{#each ncUsers as u}<option value={u}>{u}</option>{/each}</select>
            {:else}<input bind:value={edit.nc_user} />{/if}
          </label>
        {/if}
      {/if}
      <label class="field">{t('sources.role')}
        <select bind:value={edit.role} data-testid="source-role">
          <option value="original">{t('common.role.original')}</option>
          <option value="backup">{t('common.role.backup')}</option>
        </select>
        <span class="small muted">{t(edit.role === 'backup' ? 'roles.backup_short' : 'roles.original_short')}</span>
      </label>
      <SourceMode bind:value={edit.mode} />
      <label class="row"><input type="checkbox" bind:checked={edit.writable} data-testid="source-writable" />{t('sources.writable')}</label>
      {#if edit.mode === 'preserve' && edit.writable}<div class="small muted" data-testid="source-preserve-replace">{t('preserve.writable_hint')}</div>{/if}
      {#if !edit.id && edit.kind === 'folder' && edit.writable && edit.mode === 'cleanup'}<div class="small muted">{t('sources.id_file_hint')}</div>{/if}
      {#if err}<div class="small err" data-testid="source-error">{err}</div>{/if}
      <div class="row end">
        <button class="btn" onclick={() => (edit = null)}>{t('common.cancel')}</button>
        <button class="btn primary" disabled={busy || !edit.name || (edit.kind === 'webdav' ? !edit.url : !edit.path)} onclick={save} data-testid="source-save">{t('common.save')}</button>
      </div>
    </div>
  </Modal>
{/if}

<style>
  .sources { display: flex; flex-direction: column; gap: 10px; margin-bottom: 14px; }
  .head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .head h2 { margin: 0; font-size: 1.05rem; }
  .list { display: flex; flex-direction: column; gap: 6px; }
  .src { display: flex; align-items: center; gap: 8px; padding: 10px 12px; border: 1px solid var(--border); border-radius: 10px; }
  .src.offline { opacity: .75; border-style: dashed; }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 3px; }
  .off { color: var(--ks-text); }
  .form { display: flex; flex-direction: column; gap: 12px; }
  .end { justify-content: flex-end; gap: 8px; }
  .err { color: var(--ks-text); background: rgba(220, 60, 60, .12); padding: 6px 10px; border-radius: 8px; }
  .warnline { color: var(--warn, #b07000); }
  .linkbtn { background: none; border: 0; color: var(--accent, inherit); text-decoration: underline; cursor: pointer; font: inherit; padding: 0 4px; }
  .badge.archive { background: rgba(120, 140, 200, .18); color: var(--text); }
</style>
