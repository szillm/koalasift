<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Page "Cleanup": everything in the cleanup folder as a picture grid, grouped by day and kind of
  // action, with origin, reason, time and size. Restore (back to the original path via the
  // log) or delete permanently (double confirmation). Dry-run plans are listed separately.
  import { srcLabel } from '../lib/sources.svelte.js'
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, bump, cleanupDir, confirmDialog, perform, showDryRun, toast } from '../lib/state.svelte.js'
  import { bytes, num, tsToDateTime } from '../lib/format.js'
  import { folderOptions } from '../lib/folders.js'
  import Icon from '../components/Icon.svelte'
  import Modal from '../components/Modal.svelte'
  import ActionBar from '../components/ActionBar.svelte'
  import JustifiedGrid from '../components/JustifiedGrid.svelte'
  import Lightbox from '../components/Lightbox.svelte'
  import ToastInline from '../components/ToastInline.svelte'
  import Why from '../components/Why.svelte'
  import MediaFilter from '../components/MediaFilter.svelte'
  import { media } from '../lib/media.svelte.js'

  let occ = $state(null)
  let dirs = $state([])
  let kept = $state([])     // archive sources: originals kept in the data folder after a replace
  let data = $state(null)
  let folders = $state([])
  let folder = $state('')
  let source = $state('')
  let since = $state('')
  let until = $state('')
  let open = $state(-1)
  let dryOpen = $state(-1)
  let compare = $state(null)
  let purgeTargets = $state(null)     // { paths, files, bytes, label }
  let checked = $state(false)
  let typed = $state('')
  let sshResult = $state(null)
  let selDirs = $state([])
  const selected = new SvelteSet()
  const c = $derived(cleanupDir())
  // confirmation word of the chosen language (the server accepts the English and the German one)
  const PURGE_WORD = t('cleanup.purge_word')

  const img = (p, s) => `/api/cleanup/img?path=${encodeURIComponent(p)}&s=${s}`
  const qs = $derived(new URLSearchParams(Object.entries({ folder, source, since, until, media: media.value === 'all' ? '' : media.value })
    .filter(([, v]) => v)).toString())
  $effect(() => { folderOptions().then((r) => (folders = r)) })
  $effect(() => {
    app.dataVersion
    api.get('/api/occ').then((r) => (occ = r))
    api.get('/api/cleanup').then((r) => (dirs = r.items))
    api.get('/api/cleanup/replaced').then((r) => (kept = r.items)).catch(() => {})
    const q = qs
    api.get('/api/cleanup/items?' + q).then((r) => {
      if (q !== qs) return
      for (const it of r.items) { it.thumb_url = img(it.path, 's'); it.preview_url = img(it.path, 'l'); it.original_url = it.preview_url }
      data = r
      selected.clear()
    }).catch((e) => toast(e.message, { kind: 'error' }))
  })
  const items = $derived(data?.items ?? [])
  const selItems = $derived(items.filter((i) => selected.has(i.id)))
  const filtered = $derived(!!(folder || source || since || until || media.value !== 'all'))
  const groupBy = (it) => ({ key: it.group, label: it.group_label })

  async function copy(text) {
    try { await navigator.clipboard.writeText(text); toast(t('cleanup.copied'), { kind: 'success' }) }
    catch { toast(t('cleanup.copy_failed'), { kind: 'warn' }) }
  }
  async function occDone() { await api.post('/api/occ/clear'); bump() }
  async function occRun() {
    try { sshResult = (await api.post('/api/occ/run')).results; bump() } catch (e) { toast(e.message, { kind: 'error' }) }
  }

  async function restoreOriginal(k) {
    if (!(await confirmDialog(t('cleanup.archive_restore'), t('cleanup.archive_confirm', { path: srcLabel(k.path) }),
      { okLabel: t('cleanup.archive_restore'), danger: true }))) return
    try { await api.post(`/api/actions/${k.action_id}/undo`, {}) }
    catch (e) { toast(e.message, { kind: 'error' }); return }
    toast(t('cleanup.archive_restored'), { kind: 'success' })
    bump()
  }

  async function restore(list) {
    if (!list.length) return
    const repl = list.filter((i) => i.kind === 'replace').length
    const unknown = list.filter((i) => !i.action_id).length
    const ok = await confirmDialog(t('cleanup.restore_title'),
      t('cleanup.restore_confirm', { n: num(list.length - unknown) }) + (repl ? ' ' + t('cleanup.restore_replaced', { n: num(repl) }) : '')
      + (unknown ? ' ' + t('cleanup.restore_unknown', { n: num(unknown) }) : ''),
      { okLabel: t('cleanup.restore'), danger: repl > 0 })
    if (!ok) return
    let r
    try { r = await api.post('/api/cleanup/restore', { paths: list.map((i) => i.path), replaced_ok: repl > 0 }) }
    catch (e) { toast(e.message, { kind: 'error' }); return }
    if (r.dry_run) {
      await showDryRun({ plan: r.plan.map((p) => ({ src: p.path, dst: p.orig })), errors: r.errors })
      return
    }
    const n = r.done.length
    if (n) toast(t('cleanup.restored', { n: num(n) }), { kind: 'success', group: 'cleanup-restored', n, plural: (k) => t('cleanup.restored', { n: num(k) }), sub: app.me?.nextcloud ? t('done.occ') : undefined })
    for (const e of r.errors) toast(`${e.path.split('/').pop()}: ${e.error}`, { kind: 'error' })
    open = -1
    compare = null
    bump()
  }

  function askPurge(list, label) {
    const paths = []
    for (const i of list) { paths.push(i.path); if (i.companion) paths.push(i.companion) }
    purgeTargets = { paths, files: paths.length, bytes: list.reduce((s, i) => s + i.size, 0), label }
    checked = false
    typed = ''
  }
  function askPurgeDirs() {
    const sel = dirs.filter((d) => selDirs.includes(d.path))
    purgeTargets = { paths: sel.map((d) => d.path), files: sel.reduce((s, d) => s + d.files, 0), bytes: sel.reduce((s, d) => s + d.bytes, 0),
      label: sel.map((d) => d.path).join(', ') }
    checked = false
    typed = ''
  }
  async function purge() {
    const paths = purgeTargets.paths
    purgeTargets = null
    await perform((api) => api.post('/api/cleanup/purge', { paths, confirm: typed }), { undo: false })
    selDirs = []; typed = ''; checked = false; open = -1
  }
  async function clearDry() { await api.post('/api/cleanup/dry/clear'); bump() }
  function noDisplay(e) {
    const d = document.createElement('div')
    d.className = 'nodisp'
    d.textContent = t('grid.not_displayable_long')
    e.currentTarget.replaceWith(d)
  }
</script>

<div class="page">
  <div class="page-head"><div class="grow"><h1>{t('cleanup.title')}</h1><div class="sub">{t(app.me?.nextcloud ? 'cleanup.sub_nc' : 'cleanup.sub', { c })}</div></div>
    <MediaFilter counts={data?.media_counts} /></div>

  {#if data}
    <section class="card summary" data-testid="cleanup-summary">
      <div class="tot"><b data-testid="cleanup-total">{t('cleanup.total', { n: num(data.total.files), s: bytes(data.total.bytes) })}</b>
        {#if filtered}<span class="small muted">{t('cleanup.filtered')}</span>{/if}</div>
      <div class="chips">
        {#each data.groups as g}
          <span class="chip" data-testid="cleanup-group">{g.day} · {g.label}: <b>{num(g.files)}</b> · {bytes(g.bytes)}</span>
        {/each}
      </div>
    </section>
  {/if}
  <div class="sticky-head" data-testid="sticky-head">
  {#if data}
    <section class="card filters" data-testid="cleanup-filters">
      <label class="field">{t('cleanup.f_folder')}
        <input list="ks-clean-folders" bind:value={folder} placeholder={t('review.all_folders')} data-testid="cleanup-folder" />
        <datalist id="ks-clean-folders">{#each folders as f}<option value={f}></option>{/each}</datalist>
      </label>
      <label class="field">{t('cleanup.f_reason')}
        <select bind:value={source} data-testid="cleanup-source">
          <option value="">{t('cleanup.all_reasons')}</option>
          {#each ['replaced', 'review', 'suggestion', 'person', 'dupes', 'broken', 'manual', 'basket', 'other', 'unknown'] as s}
            <option value={s}>{t('cleanup.src.' + s)}</option>
          {/each}
        </select>
      </label>
      <label class="field">{t('cleanup.f_since')}<input type="date" bind:value={since} /></label>
      <label class="field">{t('cleanup.f_until')}<input type="date" bind:value={until} /></label>
    </section>
  {/if}

  <ActionBar count={selected.size} onclear={() => selected.clear()}>
    <button class="btn" onclick={() => restore(selItems)} data-testid="cleanup-restore"><Icon name="undo" size={18} />{t('cleanup.restore')}</button>
    <button class="btn danger" onclick={() => askPurge(selItems, t('cleanup.n_selected', { n: num(selItems.length) }))} data-testid="cleanup-purge-sel">
      <Icon name="cleanup" size={18} />{t('cleanup.purge')}</button>
  </ActionBar>
  </div>

  {#if data?.dry.items.length}
    <section class="card dry" data-testid="cleanup-dry">
      <div class="row"><h2 class="grow">{t('cleanup.dry_title', { n: num(data.dry.items.length) })}</h2>
        <button class="btn small" onclick={clearDry} data-testid="cleanup-dry-clear">{t('cleanup.dry_clear')}</button></div>
      <p class="small muted">{t('cleanup.dry_hint', { c })}</p>
      <JustifiedGrid items={data.dry.items} groupByDate={false} targetHeight={130} onopen={(i) => (dryOpen = i)}>
        {#snippet badge(it)}<span class="tag would">{t('cleanup.would_move')} · {it.source_label}</span>{/snippet}
      </JustifiedGrid>
    </section>
  {/if}


  {#if !data}
    <div class="empty">{t('common.loading')}</div>
  {:else if !items.length}
    <div class="empty" data-testid="cleanup-empty"><Icon name="cleanup" size={48} />
      <h2>{filtered ? t('cleanup.none_filtered') : t('cleanup.empty', { c })}</h2></div>
  {:else}
    <div class="row small muted bar">
      <span>{t('cleanup.grid_hint')}</span><span class="spacer"></span>
      <button class="btn small" onclick={() => { selected.clear(); items.forEach((i) => selected.add(i.id)) }} data-testid="cleanup-all">{t('sugg.select_all')}</button>
    </div>
    <div data-testid="cleanup-grid">
      <JustifiedGrid {items} {selected} {groupBy} targetHeight={180} onopen={(i) => (open = i)}>
        {#snippet badge(it)}
          {#if it.kind === 'replace'}
            <span class="tag repl">{t('cleanup.replaced')}</span>
            {#if it.copy_thumb}<img class="copy" src={`/api/thumb/${it.copy_sha}.webp`} alt="" title={t('cleanup.healthy_copy')} />{/if}
          {:else if it.kind === 'unknown'}<span class="tag">{t('cleanup.src.unknown')}</span>{/if}
        {/snippet}
      </JustifiedGrid>
    </div>
  {/if}

  {#if kept.length}
  <section class="card block" data-testid="archive-backups">
    <h2>{t('cleanup.archive_title', { n: num(kept.length) })}</h2>
    <p class="muted small">{t('cleanup.archive_hint')}</p>
    <table class="table">
      <thead><tr><th>{t('cleanup.archive_file')}</th><th>{t('cleanup.archive_copy')}</th><th>{t('common.size')}</th><th></th></tr></thead>
      <tbody>
        {#each kept as k}
          <tr data-testid="archive-backup">
            <td><div class="path">{srcLabel(k.path)}</div><div class="small muted">{tsToDateTime(k.ts)} · {k.reason}</div></td>
            <td><div class="path small">{srcLabel(k.copy_from || '')}</div></td>
            <td>{bytes(k.bytes)}</td>
            <td><button class="btn small" disabled={!k.present} title={!k.present ? t('cleanup.archive_missing') : ''}
              onclick={() => restoreOriginal(k)} data-testid="archive-restore"><Icon name="undo" size={16} />{t('cleanup.archive_restore')}</button></td>
          </tr>
        {/each}
      </tbody>
    </table>
  </section>
  {/if}

  {#if app.me?.nextcloud}
  <section class="card block" data-testid="occ-section">
    <h2>{t('cleanup.occ_title')}</h2>
    <p class="muted small" data-testid="occ-why">{t('occ.why')}</p>
    {#if occ && occ.commands.length}
      <p class="muted">{t('cleanup.occ_hint')}</p>
      <pre class="cmd">{occ.commands.join('\n')}</pre>
      <div class="row wrap">
        <button class="btn" onclick={() => copy(occ.commands.join('\n'))}><Icon name="copy" size={16} />{t('cleanup.occ_copy')}</button>
        <button class="btn success" onclick={occDone}><Icon name="check" size={16} />{t('cleanup.occ_done')}</button>
        {#if occ.ssh_enabled}<button class="btn" onclick={occRun}>{t('cleanup.occ_run')}</button>{/if}
      </div>
      {#if sshResult}{#each sshResult as r}<pre class="cmd small">{r.command + '\n→ ' + r.rc + '\n' + r.out}</pre>{/each}{/if}
    {:else}
      <p class="muted">{t('cleanup.occ_none')}</p>
    {/if}
  </section>
  {:else}
  <p class="muted small" data-testid="other-apps-hint">{t('occ.other_apps')}</p>
  {/if}

  <section class="card block">
    <h2>{t('cleanup.folders', { c })}</h2>
    {#if !dirs.length}
      <p class="muted">{t('cleanup.empty', { c })}</p>
    {:else}
      <table class="table">
        <thead><tr><th></th><th>{t('common.folder')}</th><th>{t('cleanup.files')}</th><th>{t('common.size')}</th></tr></thead>
        <tbody>
          {#each dirs as it}
            <tr>
              <td><input type="checkbox" bind:group={selDirs} value={it.path} /></td>
              <td><div>{it.name}</div><div class="path">{srcLabel(it.path)}</div></td>
              <td>{num(it.files)}</td><td>{bytes(it.bytes)}</td>
            </tr>
          {/each}
        </tbody>
      </table>
      <div class="row" style="margin-top: 12px">
        {#if app.me?.nextcloud}<span class="muted small">{t('cleanup.nc_alt')}</span>{/if}
        <span class="spacer"></span>
        {#if !selDirs.length}<span class="small muted">{t('why.select_folders')}</span>{/if}
        <button class="btn danger" disabled={!selDirs.length} title={!selDirs.length ? t('why.select_folders') : ''} onclick={askPurgeDirs}><Icon name="cleanup" size={18} />{t('cleanup.purge')}</button>
      </div>
    {/if}
  </section>
</div>

{#if open >= 0 && items[open]}
  <Lightbox {items} bind:index={open} onclose={() => (open = -1)}>
    {#snippet actions(f)}
      {#if f.kind === 'replace' && f.copy_id}<button class="btn small" onclick={() => (compare = f)} data-testid="cleanup-compare"><Icon name="swap" size={16} />{t('cleanup.compare')}</button>{/if}
      <button class="btn small" onclick={() => restore([f])} disabled={!f.action_id} title={!f.action_id ? t('cleanup.restore_unknown', { n: 1 }) : ''} data-testid="cleanup-restore-one"><Icon name="undo" size={16} />{t('cleanup.restore')}</button>
      <button class="btn danger small" onclick={() => askPurge([f], f.name)}><Icon name="cleanup" size={16} />{t('cleanup.purge')}</button>
    {/snippet}
    {#snippet extra(f)}
      <div class="meta" data-testid="cleanup-meta">
        <div class="small muted">{t('cleanup.orig')}</div><div class="path">{f.orig ? srcLabel(f.orig) : t('cleanup.orig_unknown')}</div>
        {#if f.reason}<div class="small muted">{t('cleanup.reason')}</div><div>{f.reason}</div>{/if}
        <div class="small muted">{t('cleanup.when')}</div><div>{tsToDateTime(f.ts)}</div>
        <div class="small muted">{t('common.size')}</div><div>{bytes(f.size)}</div>
        <div class="small muted">{t('cleanup.kind')}</div><div>{f.group_label.split(' · ').slice(1).join(' · ')}</div>
        {#if f.kind === 'replace'}
          <div class="small muted">{t('cleanup.healthy_copy')}</div><div class="path">{srcLabel(f.orig)}</div>
          <div class="small muted">{t('cleanup.copy_from')}: {f.copy_from}</div>
          {#if f.copy_id}<img class="copyimg" src={`/api/preview/${f.copy_id}?v=${(f.copy_sha || '').slice(0, 16)}`} alt="" />{/if}
        {/if}
        {#if f.companion}<div class="small muted">+ {t('dry.live_video')} {f.companion.split('/').pop()}</div>{/if}
      </div>
    {/snippet}
  </Lightbox>
{/if}

{#if data && dryOpen >= 0 && data.dry.items[dryOpen]}
  <Lightbox items={data.dry.items} bind:index={dryOpen} onclose={() => (dryOpen = -1)}>
    {#snippet extra(f)}
      <div class="meta"><div class="small muted">{t('cleanup.would_move')}</div><div class="path">{f.src}</div>
        <div class="path muted">→ {f.dst}</div><div class="small">{f.reason}</div><div class="small muted">{tsToDateTime(f.ts)}</div></div>
    {/snippet}
  </Lightbox>
{/if}

{#if compare}
  <div class="cmp fade-in" data-testid="cleanup-compare-view">
    <header class="cbar">
      <button class="icon-btn" onclick={() => (compare = null)} aria-label={t('common.close')}><Icon name="close" /></button>
      <div class="grow name">{compare.name}</div>
      <ToastInline />
      <button class="btn small" onclick={() => restore([compare])}><Icon name="undo" size={16} />{t('cleanup.restore')}</button>
    </header>
    <div class="sides">
      <figure><img src={img(compare.path, 'l')} alt="" onerror={noDisplay} />
        <figcaption>{t('cleanup.broken_orig')} · {srcLabel(compare.path)}</figcaption></figure>
      <figure><img src={`/api/preview/${compare.copy_id}?v=${(compare.copy_sha || '').slice(0, 16)}`} alt="" /><figcaption>{t('cleanup.healthy_copy')} · {compare.orig}</figcaption></figure>
    </div>
  </div>
{/if}

{#if purgeTargets}
  <Modal title={t('cleanup.purge_title')} onclose={() => (purgeTargets = null)}>
    <p>{t('cleanup.purge_text', { n: num(purgeTargets.files), s: bytes(purgeTargets.bytes) })}</p>
    <div class="path">{purgeTargets.label}</div>
    <label class="row"><input type="checkbox" bind:checked={checked} data-testid="purge-check" />{t('cleanup.purge_check')}</label>
    <label>{t('cleanup.purge_type', { word: PURGE_WORD })}<input type="text" bind:value={typed} style="width:100%; margin-top:6px" data-testid="purge-type" /></label>
    <div class="row"><span class="spacer"></span>
      <button class="btn" onclick={() => (purgeTargets = null)}>{t('common.cancel')}</button>
      <button class="btn danger" disabled={!checked || typed !== PURGE_WORD} onclick={purge} data-testid="purge-run">{t('cleanup.purge')}</button>
    </div>
    {#if !checked || typed !== PURGE_WORD}<Why text={t('why.purge_confirm', { word: PURGE_WORD })} />{/if}
  </Modal>
{/if}

<style>
  .block { margin: 18px 0; display: flex; flex-direction: column; gap: 10px; }
  .summary { padding: 12px 16px; display: flex; flex-direction: column; gap: 8px; margin-bottom: 12px; }
  .tot { display: flex; gap: 10px; align-items: baseline; }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; }
  .chip { font-size: .85rem; padding: 3px 10px; border-radius: 999px; background: var(--surface-2); border: 1px solid var(--border); }
  .filters { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; align-items: end; padding: 14px; margin-bottom: 12px; }
  .dry { padding: 14px; margin-bottom: 14px; border-style: dashed; }
  .bar { margin-bottom: 8px; gap: 6px; }
  .tag { position: absolute; left: 6px; bottom: 6px; font-size: .72rem; padding: 2px 7px; border-radius: 999px; background: rgba(0, 0, 0, .65); color: #eee; z-index: 2; }
  .tag.repl { background: rgba(60, 170, 90, .8); color: #fff; }
  .tag.would { background: rgba(80, 80, 80, .85); }
  .copy { position: absolute; right: 6px; bottom: 6px; width: 38%; max-width: 90px; aspect-ratio: 1; object-fit: cover; border: 2px solid rgba(60, 170, 90, .9);
    border-radius: 4px; z-index: 2; opacity: 1 !important; }
  .meta { display: flex; flex-direction: column; gap: 2px; margin-top: 10px; }
  .copyimg { width: 100%; border-radius: 6px; margin-top: 6px; border: 2px solid rgba(60, 170, 90, .7); }
  .cmd { background: var(--ks-surface-2); border: 1px solid var(--border); border-radius: var(--radius-sm); padding: 12px; white-space: pre-wrap; word-break: break-all;
    font-family: var(--mono); font-size: .82rem; margin: 0; user-select: all; }
  .cmp { position: fixed; inset: 0; z-index: 125; background: #0a0b0c; display: grid; grid-template-rows: auto minmax(0, 1fr); }
  .cbar { display: flex; align-items: center; gap: 10px; padding: 8px 12px; border-bottom: 1px solid var(--border); }
  .cbar .name { font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
  .cmp .icon-btn { color: #ddd; }
  .sides { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; min-height: 0; }
  .sides figure { margin: 0; display: grid; grid-template-rows: minmax(0, 1fr) auto; min-height: 0; }
  .sides img { width: 100%; height: 100%; object-fit: contain; min-height: 0; }
  .sides :global(.nodisp) { display: grid; place-items: center; color: #aaa; }
  .sides figcaption { font-size: .8rem; color: #aaa; padding: 6px 10px; word-break: break-all; }
</style>
