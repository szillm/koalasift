<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Settings "Speicherorte": default place of the cleanup folders (on each source, or one
  // central folder with a subfolder per source), per source the value actually used ("weicht ab"
  // when set in the source), and automatic emptying after N days (off by default).
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, cleanupDir, toast } from '../lib/state.svelte.js'
  import { bytes, num } from '../lib/format.js'
  import { changeCleanupLocation } from '../lib/cleanuploc.js'

  let d = $state(null)
  let mode = $state('source')
  let dir = $state('')
  let busy = $state(false)
  const load = () => api.get('/api/cleanup/places').then((r) => {
    d = r; mode = r.default ? 'central' : 'source'; dir = r.default || ''
  }).catch(() => {})
  $effect(() => { app.dataVersion; load() })
  const size = (id) => d?.sizes.find((x) => x.sid === id)
  async function apply() {
    busy = true
    await changeCleanupLocation(null, mode === 'central' ? dir.trim() : '')
    busy = false
    load()
  }
  async function setKeep(days) {
    try { await api.put('/api/prefs', { cleanup_keep_days: days }); d.keep_days = days; toast(t('settings.saved'), { kind: 'success' }) }
    catch (e) { toast(e.message, { kind: 'error' }) }
  }
</script>

<section class="card settings-section" data-testid="settings-storage">
  <h2>{t('storage.title')}</h2>
  <p class="small muted">{t('storage.hint', { dir: cleanupDir() })}</p>
  {#if d}
    <fieldset class="opts">
      <legend>{t('storage.cleanup_default')}</legend>
      <label class="row"><input type="radio" bind:group={mode} value="source" data-testid="storage-source" />{t('storage.on_source', { dir: cleanupDir() })}</label>
      <label class="row"><input type="radio" bind:group={mode} value="central" data-testid="storage-central" />{t('storage.central')}</label>
      {#if mode === 'central'}
        <input class="input" bind:value={dir} placeholder="/media/…" data-testid="storage-dir" />
        <span class="small muted">{t('storage.central_hint')}</span>
      {/if}
      <div class="row"><button class="btn small primary" disabled={busy || (mode === 'central' && !dir.trim()) || (mode === 'source' ? !d.default : dir.trim() === d.default)}
        onclick={apply} data-testid="storage-apply">{t('common.save')}</button></div>
    </fieldset>
    <div class="tablewrap"><table class="table small">
      <thead><tr><th>{t('storage.source')}</th><th>{t('storage.where')}</th><th>{t('common.size')}</th></tr></thead>
      <tbody>{#each d.sources as s (s.id)}
        <tr data-testid="storage-row">
          <td data-label={t('storage.source')}>{s.name} {#if s.cleanup_own}<span class="badge warn" data-testid="storage-differs">{t('analysis.differs')}</span>{/if}</td>
          <td data-label={t('storage.where')} class="path">{s.cleanup_dir ? s.cleanup_dir : t('storage.on_source_short')}
            {#if s.cleanup_dir && !s.cleanup_same_drive}<span class="small muted"> · {t('storage.other_drive')}</span>{/if}</td>
          <td data-label={t('common.size')}>{size(s.id) ? t('storage.size', { n: num(size(s.id).files), size: bytes(size(s.id).bytes) }) : '–'}</td>
        </tr>{/each}</tbody>
    </table></div>
    <label class="row">{t('storage.keep')}
      <select value={String(d.keep_days)} onchange={(e) => setKeep(Number(e.currentTarget.value))} data-testid="storage-keep">
        {#each [0, 7, 30, 90, 365] as n}<option value={String(n)}>{n ? t('storage.keep_days', { n }) : t('storage.keep_off')}</option>{/each}
        {#if ![0, 7, 30, 90, 365].includes(d.keep_days)}<option value={String(d.keep_days)}>{t('storage.keep_days', { n: d.keep_days })}</option>{/if}
      </select></label>
    <p class="small muted">{t('storage.keep_hint')}</p>
  {/if}
</section>

<style>
  .opts { border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; display: flex; flex-direction: column; gap: 6px; margin-bottom: 10px; }
  .opts legend { font-size: .9rem; padding: 0 4px; }
  .tablewrap { overflow-x: auto; margin-bottom: 8px; }
</style>
