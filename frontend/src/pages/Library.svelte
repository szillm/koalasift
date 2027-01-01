<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Page "Curated library": copies of the pictures worth keeping from the archive sources in a
  // new folder structure. Target folder + structure, the selection (include / skip / to
  // confirm, with reasons), a preview before writing (number, size, free space, example
  // structure), the sync itself, "restore missing" (with a list first) and the main person.
  import { srcLabel } from '../lib/sources.svelte.js'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, bump, confirmDialog, toast } from '../lib/state.svelte.js'
  import { bytes, num, tsToDateTime } from '../lib/format.js'
  import Icon from '../components/Icon.svelte'
  import MediaFilter from '../components/MediaFilter.svelte'
  import NamingEditor from '../components/NamingEditor.svelte'
  import ExportOptions from '../components/ExportOptions.svelte'
  import { media, withMedia } from '../lib/media.svelte.js'
  import { untrack } from 'svelte'
  import Term from '../components/Term.svelte'
  import Why from '../components/Why.svelte'
  import Modal from '../components/Modal.svelte'
  import FolderBrowser from '../components/FolderBrowser.svelte'
  import JustifiedGrid from '../components/JustifiedGrid.svelte'
  import Lightbox from '../components/Lightbox.svelte'

  let st = $state(null)
  let form = $state({ path: '', name: '', template: '', naming: null, export_opts: null })
  let custom = $state(false)
  let err = $state('')
  let saving = $state(false)
  let sel = $state(null)
  let filter = $state('')          // '' | include | skip | confirm | <reason>
  let items = $state([])
  let open = $state(-1)
  let preview = $state(null)
  let busy = $state(false)
  let missing = $state(null)
  let pick = $state([])
  let persons = $state([])

  async function load() {
    st = await api.get('/api/library')
    if (st.library) form = { path: st.library.path, name: st.library.name, template: st.library.template, naming: { ...st.library.naming }, export_opts: { ...st.library.export_opts } }
    else if (!form.template) form.template = st.templates[0]
    custom = !!form.template && !st.templates.includes(form.template)
    sel = await api.get('/api/library/selection?limit=1')
    persons = (await api.get('/api/persons?show=named')).items
  }
  $effect(() => { app.dataVersion; load().catch((e) => (err = e.message)) })
  $effect(() => { media.value; untrack(() => { if (filter) showList(filter) }) })   // list of one decision / reason: only that type

  async function save() {
    saving = true; err = ''
    try { await api.put('/api/library', form); toast(t('library.saved'), { kind: 'success' }); preview = null; await load() }
    catch (e) { err = e.message }
    saving = false
  }
  async function showList(f) {
    filter = f
    const qs = f === 'include' || f === 'skip' ? `decision=${f}` : `reason=${f}`
    items = (await api.get(withMedia(`/api/library/selection?${qs}&limit=500`))).items
  }
  async function decide(f, bin) {
    await api.post('/api/bins/put', { ids: [f.id], bin, source: 'review' })
    app.binsVersion++
    toast(t(bin === 'keep' ? 'library.marked_include' : 'library.marked_skip'), { kind: 'success' })
    sel = await api.get('/api/library/selection?limit=1')
    if (filter) await showList(filter)
  }
  async function doPreview() {
    busy = true
    try { preview = await api.post('/api/library/plan', {}) } catch (e) { toast(e.message, { kind: 'error' }) }
    busy = false
  }
  async function doSync() {
    if (!preview) await doPreview()
    if (!preview) return
    if (!(await confirmDialog(t('library.sync'), t('library.sync_confirm', { n: num(preview.counts.new), u: num(preview.counts.updates), s: bytes(preview.bytes) }),
      { okLabel: t('library.sync') }))) return
    busy = true
    try {
      const r = await api.post('/api/library/sync', {})
      if (r.dry_run) toast(t('library.dry_done', { n: num(r.plan.counts.new) }), { kind: 'info', timeout: 8000 })
      else toast(t('library.sync_done', { n: num(r.copied), u: num(r.updated) }) + (r.errors.length ? ' ' + t('library.sync_errors', { n: r.errors.length, error: r.errors[0].error }) : ''),
        { kind: r.errors.length ? 'warn' : 'success', timeout: 8000 })
      preview = null
      bump()
    } catch (e) { toast(e.message, { kind: 'error', timeout: 8000 }) }
    busy = false
  }
  async function showMissing() {
    missing = (await api.get('/api/library/missing')).items
    pick = missing.filter((m) => m.available).map((m) => m.id)
  }
  async function restore() {
    try {
      const r = await api.post('/api/library/restore', { ids: pick })
      if (r.dry_run) toast(t('library.dry_restore', { n: num(pick.length) }), { kind: 'info', timeout: 8000 })
      else toast(t('library.restored', { n: num(r.restored) }), { kind: 'success' })
      missing = null
      bump()
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function setMain(p, v) {
    await api.put(`/api/persons/${p.id}`, { main: v })
    p.main = v
    preview = null
  }
  const reasonList = $derived(sel ? Object.entries(sel.reasons).sort((a, b) => b[1] - a[1]) : [])
  const noArchive = $derived(sel && !sel.archives.length)
</script>

<div class="page" data-testid="library-page">
  <div class="page-head">
    <div class="grow"><h1>{t('nav.library')}</h1><div class="sub">{t('library.sub')}</div></div>
    <MediaFilter counts={sel?.media_counts} />
  </div>

  {#if noArchive}
    <div class="card note" data-testid="library-no-archive"><Icon name="info" />{t('library.no_archive')} <a href="#/folders">{t('library.to_sources')}</a></div>
  {/if}

  <section class="card block" data-testid="library-target">
    <h2>{t('library.target')}</h2>
    <p class="small muted">{t('library.target_hint')}</p>
    <div class="grid">
      <div>
        <div class="small muted">{t('library.folder')}</div>
        <FolderBrowser bind:value={form.path} />
        <div class="small path" data-testid="library-path">{form.path || '–'}</div>
      </div>
      <div class="col">
        <label class="field">{t('library.name')}<input bind:value={form.name} data-testid="library-name" placeholder={t('library.name_ph')} /></label>
        <label class="field"><Term term="library_template">{t('library.template')}</Term>
          <select value={custom ? '*' : form.template} onchange={(e) => { if (e.target.value === '*') custom = true; else { custom = false; form.template = e.target.value } }} data-testid="library-template">
            {#each st?.templates || [] as tp}<option value={tp}>{t('library.tpl.' + tp.replaceAll(/[{}]/g, '').replaceAll(/[ /]/g, '_'))}</option>{/each}
            <option value="*">{t('library.tpl_custom')}</option>
          </select></label>
        {#if custom}<input bind:value={form.template} data-testid="library-template-custom" placeholder={'{year}/{date} {event}'} />{/if}
        <div class="small muted">{t('library.tokens')}</div>
        <details class="lnaming" data-testid="library-naming"><summary>{t('naming.title')}</summary>
          <NamingEditor bind:value={form.naming} previewUrl="/api/library/naming/preview" testid="library-naming-editor" /></details>
        <details class="lnaming" data-testid="library-exportopts"><summary>{t('exportopts.title')}</summary>
          <ExportOptions bind:value={form.export_opts} testid="library-exportopts-editor" /></details>
        {#if err}<div class="small err" data-testid="library-error">{err}</div>{/if}
        <div class="row"><button class="btn primary" disabled={saving || !form.path} title={!form.path ? t('library.why_path') : ''} onclick={save} data-testid="library-save">{t('common.save')}</button></div>
      </div>
    </div>
  </section>

  {#if sel}
  <section class="card block" data-testid="library-selection">
    <h2>{t('library.selection')}</h2>
    <p class="small muted">{t('library.selection_hint')}</p>
    <div class="row wrap chips">
      <button class="chip inc" class:on={filter === 'include'} onclick={() => showList('include')} data-testid="library-include">{t('preserve.include')}: <b>{num(sel.counts.include)}</b></button>
      <button class="chip skip" class:on={filter === 'skip'} onclick={() => showList('skip')} data-testid="library-skip">{t('preserve.skip')}: <b>{num(sel.counts.skip)}</b></button>
      <button class="chip" class:on={filter === 'confirm'} onclick={() => showList('confirm')} data-testid="library-confirm">{t('library.confirm')}: <b>{num(sel.counts.confirm)}</b></button>
      <span class="small muted">{t('library.size', { s: bytes(sel.counts.bytes) })}</span>
    </div>
    <div class="row wrap reasons">
      {#each reasonList as [r, n]}<button class="pill" class:on={filter === r} onclick={() => showList(r)} data-testid={`library-reason-${r}`}>{t('library.reason.' + r.replace(/^(suggestion|confirm)_.*/, '$1'))}{#if r.includes('_') && /^(suggestion|confirm)_/.test(r)} ({t('sugg.cat.' + r.split('_').slice(1).join('_'))}){/if}: {num(n)}</button>{/each}
    </div>
    {#if filter}
      {#if !items.length}<p class="muted small">{t('library.none')}</p>
      {:else}<JustifiedGrid items={items} onopen={(i) => (open = i)} testid="library-tile" />{/if}
    {/if}
  </section>
  {/if}

  <section class="card block" data-testid="library-preview-card">
    <h2>{t('library.preview')}</h2>
    <p class="small muted">{t('library.preview_hint')}</p>
    <div class="row">
      <button class="btn" onclick={doPreview} disabled={busy || !st?.library} title={!st?.library ? t('library.why_target') : ''} data-testid="library-preview">
        <Icon name="search" size={16} />{t('library.preview_btn')}</button>
      <button class="btn primary" onclick={doSync} disabled={busy || !st?.library} title={!st?.library ? t('library.why_target') : ''} data-testid="library-sync">
        <Icon name="copy" size={16} />{t('library.sync')}</button>
      {#if app.me?.dry_run}<span class="small muted" data-testid="library-dry-hint">{t('library.dry_hint')}</span>{/if}
    </div>
    {#if st?.library?.synced_at}<p class="small muted">{t('library.last_sync', { when: tsToDateTime(st.library.synced_at) })} · {t('library.copies', { n: num(st.counts.copies) })}</p>{/if}
    {#if preview}
      <div class="preview" data-testid="library-plan">
        <div class="kpis">
          <div><b data-testid="plan-new">{num(preview.counts.new)}</b><span>{t('library.p_new')}</span></div>
          <div><b data-testid="plan-bytes">{bytes(preview.bytes)}</b><span>{t('library.p_size')}</span></div>
          <div><b data-testid="plan-free" class:red={!preview.enough_space}>{preview.free == null ? '–' : bytes(preview.free)}</b><span>{t('library.p_free')}</span></div>
          <div><b>{num(preview.counts.videos)}</b><span>{t('library.p_videos')}</span></div>
          <div><b>{num(preview.counts.companions)}</b><span>{t('library.p_companions')}</span></div>
          <div><b data-testid="plan-updates">{num(preview.counts.updates)}</b><span>{t('library.p_updates')}</span></div>
          <div><b data-testid="plan-deleted">{num(preview.counts.deleted)}</b><span>{t('library.p_deleted')}</span></div>
          <div><b>{num(preview.counts.modified)}</b><span>{t('library.p_modified')}</span></div>
          {#if preview.counts.converted || preview.counts.opts_skipped}
            <div><b data-testid="plan-converted">{num(preview.counts.converted)}</b><span>{t('exportopts.k_converted')}</span></div>
            <div><b>{num(preview.counts.opts_skipped)}</b><span>{t('exportopts.k_skipped')}</span></div>
          {/if}
        </div>
        {#if preview.counts.sensitive}<p class="small warn" data-testid="plan-sensitive">{t('sensitive.export_note', { n: num(preview.counts.sensitive) })}
          <a href="#/suggestions?cat=sensitive">{t('sensitive.to_list')}</a></p>{/if}
        {#if preview.export_opts && preview.export_opts.preset !== 'original'}<p class="small" data-testid="plan-options">{t('exportopts.active', { p: t('exportopts.preset_' + preview.export_opts.preset) })}</p>{/if}
        {#if !preview.enough_space}<Why text={t('library.no_space_hint')} testid="plan-space" />{/if}
        <h3>{t('library.p_structure')}</h3>
        <div class="tree" data-testid="plan-structure">
          {#each preview.folders as fo}<div class="path small">{fo.folder} <span class="muted">({num(fo.n)})</span></div>{/each}
        </div>
        <details><summary class="small">{t('library.p_examples')}</summary>
          {#each preview.sample as s}<div class="path small" data-testid="plan-sample">{s}</div>{/each}</details>
      </div>
    {/if}
  </section>

  <section class="card block">
    <h2>{t('library.missing_title')}</h2>
    <p class="small muted">{t('library.missing_hint')}</p>
    <button class="btn" onclick={showMissing} disabled={!st?.library} data-testid="library-missing"><Icon name="undo" size={16} />{t('library.missing_btn')}</button>
  </section>

  <section class="card block" data-testid="library-persons">
    <h2><Term term="main_person">{t('library.main_title')}</Term></h2>
    <p class="small muted">{t('library.main_hint')}</p>
    {#if !persons.length}<p class="small muted">{t('library.main_none')}</p>{/if}
    <div class="row wrap">
      {#each persons as p (p.id)}
        <label class="pill" class:on={p.main}><input type="checkbox" checked={p.main} onchange={(e) => setMain(p, e.target.checked)} data-testid="library-main" />{p.name}</label>
      {/each}
    </div>
  </section>
</div>

{#if missing}
  <Modal title={t('library.missing_title')} onclose={() => (missing = null)} wide>
    {#if !missing.length}<p data-testid="missing-none">{t('library.missing_none')}</p>
    {:else}
      <p class="small muted">{t('library.missing_list', { n: num(missing.length) })}</p>
      <div class="mlist" data-testid="missing-list">
        {#each missing as m (m.id)}
          <label class="row small"><input type="checkbox" bind:group={pick} value={m.id} disabled={!m.available} />
            <span class="path">{m.rel}</span><span class="muted path">← {srcLabel(m.src)}</span>
            {#if !m.available}<span class="muted">({t('library.missing_gone')})</span>{/if}</label>
        {/each}
      </div>
      <div class="row"><span class="spacer"></span>
        <button class="btn primary" disabled={!pick.length} title={!pick.length ? t('why.select_first') : ''} onclick={restore} data-testid="missing-restore">{t('library.restore_n', { n: num(pick.length) })}</button></div>
    {/if}
  </Modal>
{/if}

{#if open >= 0 && items[open]}
  <Lightbox items={items} bind:index={open} onclose={() => (open = -1)}
    onkeep={(f) => decide(f, 'keep')} onremove={(f) => decide(f, 'remove')}>
    {#snippet extra(f)}
      <div class="small" data-testid="library-decision"><b>{f.decision === 'include' ? t('preserve.include') : t('preserve.skip')}</b> · {t('library.reason.' + f.reason.replace(/^(suggestion|confirm)_.*/, '$1'))}</div>
    {/snippet}
  </Lightbox>
{/if}

<style>
  .block { margin-bottom: 16px; padding: 14px 16px; }
  .note { display: flex; gap: 8px; align-items: center; padding: 12px 16px; margin-bottom: 16px; }
  .grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 20px; }
  .lnaming summary { cursor: pointer; font-size: .9rem; }
  .col { display: flex; flex-direction: column; gap: 8px; }
  .chips, .reasons { gap: 8px; margin: 8px 0; }
  .chip { border: 1px solid var(--border); background: var(--surface); border-radius: 999px; padding: 5px 12px; cursor: pointer; font: inherit; color: var(--text); }
  .chip.on { border-color: var(--ks-text); }
  .chip.inc b { color: var(--green); }
  .chip.skip b { color: var(--red); }
  .pill { display: inline-flex; align-items: center; gap: 5px; border: 1px solid var(--border); border-radius: 999px; padding: 3px 10px; cursor: pointer; font: inherit; font-size: .8rem; background: var(--surface); color: var(--text); }
  .pill.on { border-color: var(--ks-text); background: var(--surface-2); }
  .kpis { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 10px; margin: 10px 0; }
  .kpis div { display: flex; flex-direction: column; background: var(--bg-2); border-radius: var(--radius-sm); padding: 8px 10px; }
  .kpis b { font-size: 1.2rem; }
  .kpis b.red { color: var(--red); }
  .kpis span { font-size: .8rem; color: var(--muted); }
  .tree { max-height: 260px; overflow: auto; background: var(--bg-2); padding: 8px; border-radius: var(--radius-sm); }
  .mlist { max-height: 50vh; overflow: auto; display: flex; flex-direction: column; gap: 4px; margin: 8px 0; }
  .err { color: var(--red); }
  @media (max-width: 900px) { .grid { grid-template-columns: 1fr; } }
</style>
