<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import { backupNote } from '../lib/backup.js'
  import { sessionSet } from '../lib/storage.js'
  import { isPreserved, srcLabel } from '../lib/sources.svelte.js'
  import { SvelteSet } from 'svelte/reactivity'
  import { untrack } from 'svelte'
  import { t } from '../lib/i18n.js'
  import { api, thumbUrl } from '../lib/api.js'
  import { app, cleanupDir, confirmDialog, perform, showDryRun, toast } from '../lib/state.svelte.js'
  import { num } from '../lib/format.js'
  import { simClass, pct } from '../lib/sim.js'
  import Modal from '../components/Modal.svelte'
  import { previewUrl } from '../lib/api.js'
  import Icon from '../components/Icon.svelte'
  import MediaFilter from '../components/MediaFilter.svelte'
  import { media, withMedia } from '../lib/media.svelte.js'
  import { scopeNote } from '../lib/media-scope.js'
  import CompareView from '../components/CompareView.svelte'
  import Lightbox from '../components/Lightbox.svelte'
  import JustifiedGrid from '../components/JustifiedGrid.svelte'
  import ActionBar from '../components/ActionBar.svelte'
  import { personFilter, withPerson } from '../lib/person.svelte.js'
  import { route } from '../lib/router.svelte.js'

  const TABS = ['with', 'unsure', 'without', 'suspect', 'accepted']
  // Explicit ?tab= wins; otherwise the first non-empty tab is chosen once the counts are known.
  let tab = $state(TABS.includes(route.params.tab) ? route.params.tab : null)
  let data = $state(null)
  let cur = $state(-1)          // index into list (detail view)
  let detail = $state(null)     // { file, candidates }
  let chosen = $state(null)     // candidate id
  let lb = $state(null)         // lightbox items
  let lbIndex = $state(0)
  const selected = new SvelteSet()

  // Loads the current tab. Called explicitly on tab change and whenever data changes (dataVersion).
  let seq = 0
  async function load() {
    const my = ++seq
    const kind = tab || 'with'
    const r = await api.get(withMedia(withPerson(`/api/broken?kind=${kind}`)))
    if (my !== seq) return            // a newer request is underway
    if (!tab) {
      const c = r.counts
      tab = c.with ? 'with' : c.unsure ? 'unsure' : c.without ? 'without' : c.suspect ? 'suspect' : c.accepted ? 'accepted' : 'with'
      if (tab !== kind) return load()
    }
    r.kind = kind
    data = r
    if (cur >= r.items.length) cur = r.items.length - 1
    if (cur >= 0) loadDetail()
  }
  function setTab(k) {
    if (k === tab) return
    tab = k
    closeDetail()
    selected.clear()
    load()
  }
  $effect(() => {
    app.dataVersion
    personFilter.id
    media.value
    untrack(() => { selected.clear(); load() })
  })

  async function openDetail(i) { cur = i; await loadDetail() }
  async function loadDetail() {
    const f = data.items[cur]
    if (!f) { detail = null; return }
    const d = await api.get(`/api/broken/${f.id}/candidates`)
    detail = d
    chosen = d.candidates.find((c) => !c.rejected)?.id ?? d.candidates[0]?.id ?? null
  }
  function closeDetail() { cur = -1; detail = null }
  function step(d) {
    const n = cur + d
    if (n >= 0 && n < data.items.length) openDetail(n)
    else if (d > 0) closeDetail()
  }
  // replacing below the threshold: confirm each one (unless switched off for this session)
  let unsure = $state(null)          // { file, cand, noask, resolve }
  const NOASK = 'ks-unsure-noask'
  function askUnsure(file, cand) {
    return new Promise((resolve) => { unsure = { file, cand, noask: false, resolve } })
  }
  function closeUnsure(ok) {
    if (ok && unsure.noask) sessionSet(NOASK, '1')
    const r = unsure.resolve
    unsure = null
    r(ok)
  }
  async function replace() {
    const c = detail.candidates.find((x) => x.id === chosen)
    if (!c) return
    const block = data.items[cur]?.replace_block
    if (block) { toast(block, { kind: 'warn' }); return }
    let confirm = false
    if (c.rejected) {
      if (sessionStorage.getItem(NOASK) !== '1' && !(await askUnsure(detail.file, c))) return
      confirm = true
    }
    // archive sources ("Bewahren & Sortieren"): replacing is rarely needed there
    if (!c.rejected && isPreserved(detail.file.path)
      && !(await confirmDialog(t('broken.replace'), t('broken.preserve_note'), { okLabel: t('broken.replace') }))) return
    const bnote = await backupNote()             // no recent backup: ask once more (never blocks)
    if (bnote && !(await confirmDialog(t('broken.replace'), t('backup.confirm_anyway') + bnote))) return
    await perform((api) => api.post('/api/actions/replace', { broken_id: detail.file.id, candidate_id: chosen, confirm_unsure: confirm }))
  }
  async function replaceAll() {
    // with a media type chosen only pictures / videos of that type are replaced
    const n = media.value === 'all' ? data.counts.with : (await api.get(withMedia(withPerson('/api/broken?kind=with')))).items.length
    const ok = await confirmDialog(t('broken.bulk_title'), t('broken.bulk_confirm', { n: num(n), u: num(data.counts.unsure), dir: cleanupDir() })
      + ((app.me?.libraries || []).some((l) => l.mode === 'preserve') ? '\n\n' + t('broken.preserve_note_bulk') : '') + scopeNote() + (await backupNote()), { okLabel: t('broken.bulk') })
    if (!ok) return
    let r
    try { r = await api.post(withMedia(withPerson('/api/actions/replace_bulk')), {}) } catch (e) { toast(e.message, { kind: 'error' }); return }
    if (r.dry_run) { await showDryRun({ plan: r.plan, errors: r.errors }); return }
    toast(t('done.replaced_n', { n: num(r.done.length) }), {
      kind: r.errors.length ? 'warn' : 'success', group: 'done-replaced', n: r.done.length,
      plural: (k) => t('done.replaced_n', { n: num(k) }),
      sub: (r.skipped_unsure.length ? t('broken.bulk_skipped', { n: num(r.skipped_unsure.length) }) + ' ' : '') + (r.errors.length ? r.errors[0].error : ''),
      batches: r.batches, action: r.batches.length ? { label: t('common.undo') } : null,
      link: r.done.length ? { label: t('done.view_cleanup'), href: '#/cleanup' } : null,
    })
    app.dataVersion++
  }
  async function accept(ids, on = true) {
    await api.post('/api/actions/flag', { ids, flag: 'broken_ok', on })
    toast(on ? t('broken.marked_ok') : t('broken.unmarked'), { kind: 'success' })
    selected.clear()
    app.dataVersion++
  }
  async function remove(ids) {
    await perform((api) => api.post('/api/actions/remove', { ids, reason: '@broken', source: 'broken' }),
      { onDone: () => selected.clear() })
  }
</script>

<div class="page">
  <div class="page-head">
    <div class="grow"><h1>{t('broken.title')}</h1><div class="sub">{t('broken.sub')}</div></div>
    <MediaFilter counts={data?.media_counts} />
    {#if data}
      <div class="tabs">
        {#each TABS as k}
          <button class:active={tab === k} onclick={() => setTab(k)} data-testid={`tab-${k}`}>{t('broken.tab.' + k)} · {num(data.counts[k])}</button>
        {/each}
      </div>
    {/if}
  </div>
  {#if tab === 'suspect' && data?.kind === 'suspect'}<p class="small muted hint">{t('broken.suspect_hint')}</p>{/if}

  {#if !data || data.kind !== tab}
    <div class="empty" data-testid="broken-loading">{t('common.loading')}</div>
  {:else if !data.items.length}
    {@const total = data.counts.with + data.counts.unsure + data.counts.without + data.counts.suspect + data.counts.accepted}
    <div class="empty" data-testid="broken-empty">
      <Icon name={total ? 'info' : 'check'} size={48} />
      {#if !total}
        <h2>{t('broken.empty')}</h2>
      {:else}
        <h2>{t('broken.empty_tab.' + tab)}</h2>
        {#if tab === 'with' && data.counts.without}<p>{t('broken.hint_no_backup')}</p>{/if}
        <div class="row wrap" style="justify-content:center">
          {#each TABS.filter((k) => k !== tab && data.counts[k]) as k}
            <button class="btn" onclick={() => setTab(k)}>{t('broken.show_tab', { tab: t('broken.tab.' + k), n: num(data.counts[k]) })}</button>
          {/each}
        </div>
      {/if}
    </div>
  {:else if tab === 'with' || tab === 'unsure'}
    {#if tab === 'unsure'}<p class="small muted hint" data-testid="unsure-hint">{t('broken.unsure_hint')}</p>{/if}
    {#if tab === 'with'}
      <div class="row bulk"><span class="small muted grow">{t('broken.bulk_hint', { u: num(data.counts.unsure) })}</span>
        <button class="btn success" onclick={replaceAll} data-testid="replace-all"><Icon name="swap" size={18} />{t('broken.bulk')} ({num(data.counts.with)})</button></div>
    {/if}
    <div class="list">
      {#each data.items as f, i (f.id)}
        <button class="item card" onclick={() => openDetail(i)}>
          <img src={thumbUrl(f)} alt="" class="th" />
          <Icon name="right" />
          <img src={thumbUrl(f.best)} alt="" class="th" />
          <div class="meta">
            <div class="name">{f.name} <span class="badge neutral">{t('integrity.' + f.integrity)}</span></div>
            <div class="path">{srcLabel(f.path)}</div>
            <div class="small muted">{f.integrity_detail || ''}</div>
            <div class="small">{t('broken.best')} <span class="path">{srcLabel(f.best.path)}</span> <span class="sim {simClass(f.best.similarity, data.min_similarity ?? 0.9)}" data-testid="best-similarity">{t(f.best.method === 'bytes' ? 'broken.similarity_bytes' : 'broken.similarity', { p: pct(f.best.similarity) })}</span>
              {#if f.best.rejected}<span class="small muted">· {t('broken.below')}</span>{/if}</div>
          </div>
        </button>
      {/each}
    </div>
  {:else}
    <ActionBar count={selected.size} onclear={() => selected.clear()}>
      {#if tab !== 'accepted'}
        <button class="btn success" onclick={() => accept([...selected])}><Icon name="check" size={18} />{t('broken.accept')}</button>
      {:else}
        <button class="btn" onclick={() => accept([...selected], false)}>{t('broken.unaccept')}</button>
      {/if}
      <button class="btn danger" onclick={() => remove([...selected])}><Icon name="cleanup" size={18} />{t('common.remove')}</button>
    </ActionBar>
    <JustifiedGrid items={data.items} {selected} groupByDate={false} onopen={(i) => (tab === 'without' ? openDetail(i) : (lb = data.items, lbIndex = i))} />
  {/if}
</div>

{#if detail && cur >= 0}
  <CompareView {detail} block={data.items[cur]?.replace_block || ''} position={cur + 1} total={data.items.length} bind:chosen
    minSimilarity={detail.min_similarity} accepted={data.items[cur]?.accepted}
    onclose={closeDetail} onprev={() => step(-1)} onnext={() => step(1)} onreplace={replace}
    onaccept={() => accept([detail.file.id], !data.items[cur].accepted)} onremove={() => remove([detail.file.id])} />
{/if}

{#if lb}
  <Lightbox items={lb} bind:index={lbIndex} onclose={() => (lb = null)}
    onremove={tab !== 'with' ? (f) => { remove([f.id]); lb = null } : null} />
{/if}

{#if unsure}
  <Modal title={t('broken.unsure_title')} wide onclose={() => closeUnsure(false)}>
    <div class="usides" data-testid="unsure-confirm">
      <figure><img src={previewUrl(unsure.file)} alt="" /><figcaption>{t('broken.broken_file')} · {srcLabel(unsure.file.path)}</figcaption></figure>
      <figure><img src={previewUrl(unsure.cand)} alt="" /><figcaption>{t('broken.candidate')} · {srcLabel(unsure.cand.path)}</figcaption></figure>
    </div>
    <p><span class="sim {simClass(unsure.cand.similarity, detail?.min_similarity ?? 0.9)}">{t(unsure.cand.method === 'bytes' ? 'broken.similarity_bytes' : 'broken.similarity', { p: pct(unsure.cand.similarity) })}</span>
      <span class="muted small">{t('broken.unsure_threshold', { p: Math.round((detail?.min_similarity ?? 0.9) * 100) })}</span></p>
    <p>{t('broken.unsure_warn')}</p>
    {#if isPreserved(unsure.file.path)}<p class="small" data-testid="preserve-note">{t('broken.preserve_note')}</p>
    {:else}<p class="small muted">{t('broken.replace_explain', { c: cleanupDir() })}</p>{/if}
    <label class="row small"><input type="checkbox" bind:checked={unsure.noask} data-testid="unsure-noask" />{t('broken.unsure_noask')}</label>
    <div class="row" style="justify-content:flex-end; gap:8px">
      <button class="btn" onclick={() => closeUnsure(false)} data-testid="unsure-cancel">{t('common.cancel')}</button>
      <button class="btn danger" onclick={() => closeUnsure(true)} data-testid="unsure-ok"><Icon name="swap" size={18} />{t('broken.unsure_ok')}</button>
    </div>
  </Modal>
{/if}

<style>
  .hint { margin: -8px 0 14px; max-width: 900px; }
  .bulk { margin: -6px 0 12px; gap: 12px; }
  .usides { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .usides figure { margin: 0; }
  .usides img { width: 100%; height: 52vh; object-fit: contain; background: #0a0b0c; border-radius: 6px; }
  .usides figcaption { font-size: .78rem; color: var(--muted); word-break: break-all; margin-top: 4px; }
  .list { display: flex; flex-direction: column; gap: 10px; }
  .item { display: flex; align-items: center; gap: 12px; text-align: left; color: var(--text); cursor: pointer; padding: 10px; font: inherit; }
  .item:hover { border-color: var(--ks-anthrazit); }
  .th { width: 120px; height: 90px; object-fit: cover; border-radius: var(--radius-sm); background: var(--surface-2); flex-shrink: 0; }
  .meta { min-width: 0; display: flex; flex-direction: column; gap: 3px; }
  .name { font-weight: 600; display: flex; gap: 8px; align-items: center; }
  @media (max-width: 900px) { .th { width: 80px; height: 64px; } }
</style>
