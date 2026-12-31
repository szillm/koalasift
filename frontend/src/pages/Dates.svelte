<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Repair capture dates: missing, in the future, before 1990 or far from the date in the file
  // name. Take the date from the name, shift a selection (camera clock wrong) or set it by
  // hand. Always with a before/after preview and a confirmation. The correction is kept in the
  // database; in "Aufräumen" sources the modification time of the original can be set as well
  // (journal, undo). The EXIF data of originals is never rewritten.
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api, thumbUrl } from '../lib/api.js'
  import { app, toast } from '../lib/state.svelte.js'
  import { dateTime, num } from '../lib/format.js'
  import { route } from '../lib/router.svelte.js'
  import { backupNote } from '../lib/backup.js'
  import { media, withMedia } from '../lib/media.svelte.js'
  import Icon from '../components/Icon.svelte'
  import Modal from '../components/Modal.svelte'
  import MediaFilter from '../components/MediaFilter.svelte'

  const KINDS = ['missing', 'future', 'old', 'mismatch', 'fixed', 'all']
  let kind = $state(KINDS.includes(route.params.kind) ? route.params.kind : 'missing')
  let folder = $state('')
  let camera = $state('')
  let data = $state(null)
  const selected = new SvelteSet()
  // the correction being prepared: op name | shift | set
  let op = $state('')
  let shift = $state({ days: 0, hours: 1, minutes: 0, sign: 1 })
  let setValue = $state('')
  let preview = $state(null)
  let writeOrig = $state(false)
  let warn = $state('')
  let busy = $state(false)

  $effect(() => {
    app.dataVersion; media.value
    const q = new URLSearchParams({ kind, folder, camera, limit: '500' })
    api.get(withMedia('/api/dates?' + q)).then((r) => (data = r)).catch((e) => toast(e.message, { kind: 'error' }))
  })
  function setKind(k) { kind = k; selected.clear(); camera = '' }
  const allSel = $derived(data?.items?.length > 0 && data.items.every((i) => selected.has(i.id)))
  function toggleAll() {
    if (allSel) selected.clear()
    else data.items.forEach((i) => selected.add(i.id))
  }
  const deltaS = $derived(shift.sign * ((+shift.days || 0) * 86400 + (+shift.hours || 0) * 3600 + (+shift.minutes || 0) * 60))

  function body() {
    return { ids: [...selected], op, delta_s: deltaS, value: setValue }
  }
  async function start(o) {
    op = o
    preview = null
    if (o !== 'name') return            // shift / set: values first, then the preview
    await loadPreview()
  }
  async function loadPreview() {
    if (op === 'set' && !setValue) { toast(t('dates.set_value_missing'), { kind: 'warn' }); return }
    if (op === 'shift' && !deltaS) { toast(t('dates.shift_zero'), { kind: 'warn' }); return }
    try {
      preview = await api.post('/api/dates/preview', body())
      writeOrig = false
      warn = ''
    } catch (e) { toast(e.message, { kind: 'error' }); op = '' }
  }
  $effect(() => { if (writeOrig) backupNote().then((w) => (warn = w.trim())); else warn = '' })
  async function apply() {
    busy = true
    try {
      const r = await api.post('/api/dates/apply', { ...body(), write_original: writeOrig, confirm: true })
      const previewIds = preview.changes.map((c) => c.id)
      let msg = t('dates.saved', { n: num(r.saved) })
      if (r.written) msg += ' · ' + t('dates.written', { n: num(r.written) })
      if (r.would_write) msg += ' · ' + t('dates.would_write', { n: num(r.would_write) })
      if (r.db_only && writeOrig) msg += ' · ' + t('dates.db_only', { n: num(r.db_only) })
      toast(msg, { kind: r.errors.length ? 'warn' : 'success', timeout: 7000,
        action: { label: t('common.undo'), run: () => undo(previewIds) } })
      if (r.errors.length) toast(t('dates.errors', { n: r.errors.length, error: r.errors[0].error }), { kind: 'error', timeout: 9000 })
      close()
      selected.clear()
      app.dataVersion++
    } catch (e) { toast(e.message, { kind: 'error' }) } finally { busy = false }
  }
  async function undo(ids) {
    try {
      const r = await api.post('/api/dates/undo', { ids })
      toast(t('dates.undone', { n: num(r.undone) }) + (r.errors.length ? ' · ' + r.errors[0].error : ''), { kind: r.errors.length ? 'warn' : 'success' })
      app.dataVersion++
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  function close() { op = ''; preview = null }
</script>

<div class="page" data-testid="dates-page">
  <div class="page-head">
    <div class="grow"><h1>{t('dates.title')}</h1><div class="sub">{t('dates.sub')}</div></div>
    <MediaFilter counts={data?.media_counts} />
  </div>

  <div class="tabs cats" data-testid="dates-tabs">
    {#each KINDS as k}
      <button class:active={kind === k} onclick={() => setKind(k)} data-testid={`dates-tab-${k}`}>
        {t('dates.kind.' + k)}{#if data?.counts?.[k] != null} · {num(data.counts[k])}{/if}</button>
    {/each}
  </div>
  <p class="small muted hint">{t('dates.hint.' + kind)}</p>

  <div class="row wrap filters">
    <label class="small">{t('dates.folder')} <input bind:value={folder} placeholder={t('dates.folder_ph')} data-testid="dates-folder" /></label>
    {#if kind === 'all' && data?.cameras?.length}
      <label class="small">{t('dates.camera')}
        <select bind:value={camera} data-testid="dates-camera">
          <option value="">{t('dates.camera_all')}</option>
          {#each data.cameras as c}<option value={c.name}>{c.name} ({num(c.n)})</option>{/each}
        </select></label>
    {/if}
    <span class="spacer"></span>
    {#if data?.dry_run}<span class="badge" data-testid="dates-dry">{t('dates.dry_run')}</span>{/if}
  </div>

  <div class="row wrap actions" data-testid="dates-actions">
    <span class="small muted">{t('dates.selected', { n: num(selected.size) })}</span>
    <button class="btn small" onclick={toggleAll} disabled={!data?.items?.length} data-testid="dates-all">{allSel ? t('dates.select_none') : t('dates.select_all')}</button>
    <span class="spacer"></span>
    {#if kind === 'fixed'}
      <button class="btn small" disabled={!selected.size} onclick={() => undo([...selected])} data-testid="dates-undo"><Icon name="undo" size={16} />{t('dates.undo')}</button>
    {/if}
    <button class="btn small primary" disabled={!selected.size} onclick={() => start('name')} data-testid="dates-op-name">{t('dates.op.name')}</button>
    <button class="btn small" disabled={!selected.size} onclick={() => start('shift')} data-testid="dates-op-shift">{t('dates.op.shift')}</button>
    <button class="btn small" disabled={!selected.size} onclick={() => start('set')} data-testid="dates-op-set">{t('dates.op.set')}</button>
  </div>

  {#if !data}
    <div class="empty">{t('common.loading')}</div>
  {:else if !data.items.length}
    <div class="empty" data-testid="dates-empty"><Icon name="clock" size={48} /><h2>{t('dates.empty')}</h2></div>
  {:else}
    <table class="list" data-testid="dates-list">
      <thead><tr><th></th><th></th><th>{t('dates.file')}</th><th>{t('dates.current')}</th><th>{t('dates.from_name')}</th><th>{t('dates.problem')}</th></tr></thead>
      <tbody>
        {#each data.items as f (f.id)}
          <tr data-testid="dates-row" data-path={f.path} class:sel={selected.has(f.id)}>
            <td><input type="checkbox" checked={selected.has(f.id)} onchange={() => (selected.has(f.id) ? selected.delete(f.id) : selected.add(f.id))} data-testid="dates-check" /></td>
            <td class="th">{#if thumbUrl(f)}<img src={thumbUrl(f)} alt="" loading="lazy" />{/if}</td>
            <td><div class="name">{f.name}</div><div class="small muted path">{f.folder}{#if f.camera} · {f.camera}{/if}</div></td>
            <td>{dateTime(f.taken_at)}{#if f.date_fixed}<div class="small muted" data-testid="dates-orig">{t('dates.was', { d: f.taken_orig ? dateTime(f.taken_orig) : '–' })}</div>{/if}</td>
            <td>{#if f.name_date}{dateTime(f.name_date.date)}<div class="small muted">{t('dates.pattern.' + f.name_date.pattern)}{#if f.name_date.day_only} · {t('dates.day_only')}{/if}</div>{:else}<span class="muted">–</span>{/if}</td>
            <td>{#each f.issues as i}<span class="badge warn">{t('dates.kind.' + i)}</span> {/each}{#if f.date_fixed}<span class="badge ok">{t('dates.kind.fixed')}</span>{/if}</td>
          </tr>
        {/each}
      </tbody>
    </table>
    {#if data.total > data.items.length}<p class="small muted">{t('dates.more', { n: num(data.total - data.items.length) })}</p>{/if}
  {/if}
</div>

{#if op}
  <Modal title={t('dates.op.' + op)} wide onclose={close}>
    <div data-testid="dates-dialog">
      {#if op === 'shift'}
        <div class="row wrap">
          <select bind:value={shift.sign} data-testid="dates-shift-sign"><option value={1}>+</option><option value={-1}>−</option></select>
          <label>{t('dates.days')} <input type="number" bind:value={shift.days} min="0" data-testid="dates-shift-days" /></label>
          <label>{t('dates.hours')} <input type="number" bind:value={shift.hours} min="0" data-testid="dates-shift-hours" /></label>
          <label>{t('dates.minutes')} <input type="number" bind:value={shift.minutes} min="0" data-testid="dates-shift-minutes" /></label>
          <button class="btn small" onclick={loadPreview} data-testid="dates-preview-btn">{t('dates.show_preview')}</button>
        </div>
      {:else if op === 'set'}
        <div class="row wrap">
          <input type="datetime-local" step="1" bind:value={setValue} data-testid="dates-set-value" />
          <button class="btn small" onclick={loadPreview} data-testid="dates-preview-btn">{t('dates.show_preview')}</button>
        </div>
      {/if}
      {#if preview}
        <p class="small" data-testid="dates-preview-sum">{t('dates.preview_sum', { n: num(preview.total), s: num(preview.n_skipped) })}</p>
        {#if preview.total}
          <table class="list small" data-testid="dates-preview">
            <thead><tr><th>{t('dates.file')}</th><th>{t('dates.before')}</th><th>{t('dates.after')}</th></tr></thead>
            <tbody>
              {#each preview.changes.slice(0, 50) as c}
                <tr data-testid="dates-preview-row"><td>{c.name}</td><td>{dateTime(c.before)}</td><td><b>{dateTime(c.after)}</b></td></tr>
              {/each}
            </tbody>
          </table>
          {#if preview.total > 50}<p class="small muted">{t('dates.more', { n: num(preview.total - 50) })}</p>{/if}
        {/if}
        {#if preview.n_skipped}
          <details class="small"><summary>{t('dates.skipped', { n: num(preview.n_skipped) })}</summary>
            <ul>{#each preview.skipped.slice(0, 30) as s}<li>{s.path}: {s.why}</li>{/each}</ul></details>
        {/if}
        <p class="small muted">{t('dates.db_note')}</p>
        {#if preview.total}
          <label class="row orig" class:disabled={!preview.writable}>
            <input type="checkbox" bind:checked={writeOrig} disabled={!preview.writable} data-testid="dates-write-orig" />
            <span>{t('dates.write_orig', { n: num(preview.writable), m: num(preview.total) })}</span>
          </label>
          <p class="small muted">{preview.writable ? t('dates.write_orig_note') : t('dates.write_orig_none')}</p>
          {#if writeOrig && preview.dry_run}<p class="small" data-testid="dates-dry-note">{t('dates.dry_note')}</p>{/if}
          {#if warn}<p class="small warnline" data-testid="dates-backup-warn">{warn}</p>{/if}
        {/if}
      {/if}
      <div class="row end">
        <button class="btn" onclick={close} data-testid="dates-cancel">{t('common.cancel')}</button>
        <button class="btn primary" disabled={!preview?.total || busy} onclick={apply} data-testid="dates-apply">{t('dates.apply', { n: num(preview?.total || 0) })}</button>
      </div>
    </div>
  </Modal>
{/if}

<style>
  .cats { flex-wrap: wrap; border-radius: 18px; width: fit-content; max-width: 100%; }
  .hint { margin: 10px 0 12px; }
  .filters, .actions { gap: 10px; align-items: center; margin-bottom: 10px; }
  .filters input { width: 240px; }
  .list { width: 100%; border-collapse: collapse; }
  .list th { text-align: left; font-weight: 600; color: var(--text-2); font-size: .85rem; padding: 6px; }
  .list td { padding: 6px; border-top: 1px solid var(--border); vertical-align: middle; }
  .list tr.sel td { background: var(--ks-surface); }
  .th img { width: 56px; height: 56px; object-fit: cover; border-radius: 6px; display: block; }
  .name { font-weight: 600; word-break: break-all; }
  .path { word-break: break-all; }
  .badge.warn { background: rgba(180, 120, 0, .18); }
  .badge.ok { background: rgba(30, 140, 60, .18); }
  .orig { gap: 8px; align-items: center; }
  .orig.disabled { opacity: .6; }
  .warnline { color: var(--warn, #b07000); white-space: pre-line; }
  .end { justify-content: flex-end; gap: 8px; }
  [data-testid="dates-dialog"] { display: flex; flex-direction: column; gap: 12px; }
  [data-testid="dates-dialog"] input[type=number] { width: 70px; }
</style>
