<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import { backupNote } from '../lib/backup.js'
  // "Check": both basket columns side by side to scroll through. Pictures move to the
  // other column with the arrow button or by dragging (several at once when selected).
  // Click selects, double click opens the big view. The "To remove" column is then moved to the
  // cleanup folder in one batch (dry run, log and undo as everywhere else).
  import { srcLabel, binKey, isPreserved } from '../lib/sources.svelte.js'
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api, thumbUrl } from '../lib/api.js'
  import { app, cleanupDir, confirmDialog, perform, toast } from '../lib/state.svelte.js'
  import { media } from '../lib/media.svelte.js'
  import { scopeNote } from '../lib/media-scope.js'
  import { num } from '../lib/format.js'
  import Icon from './Icon.svelte'
  import Why from './Why.svelte'
  import JustifiedGrid from './JustifiedGrid.svelte'

  let { bins, hidden = { remove: 0, keep: 0 }, onchange, onopen, onclose } = $props()
  const sel = { remove: new SvelteSet(), keep: new SvelteSet() }
  let over = $state(null)
  const other = (b) => (b === 'remove' ? 'keep' : 'remove')

  async function move(ids, to) {
    if (!ids.length) return
    await api.post('/api/bins/put', { ids, bin: to })
    sel.remove.clear(); sel.keep.clear()
    onchange()
  }
  async function unbin(b) {
    const ids = [...sel[b]]
    if (!ids.length) return
    await api.post('/api/bins/put', { ids, bin: null })
    toast(t('bins.unbinned', { n: ids.length }), { kind: 'success' })
    sel[b].clear()
    onchange()
  }
  // pictures of archive (preserve) sources are never moved: they stay marked as "Skip"
  const movable = $derived(bins.remove.filter((f) => sel.remove.has(f.id) && !isPreserved(f.path)).map((f) => f.id))
  const keptBack = $derived(sel.remove.size - movable.length)
  async function apply() {
    const ids = movable
    if (!ids.length) return
    const prot = bins.remove.filter((f) => sel.remove.has(f.id) && f.protected).length
    const ok = await confirmDialog(t('bins.apply_title'), t('bins.apply_confirm', { n: num(ids.length), c: cleanupDir() }) +
      (prot ? '\n\n' + t('bins.apply_protected', { n: prot }) : '') + scopeNote() + (await backupNote()), { okLabel: t('bins.apply'), danger: true })
    if (!ok) return
    await perform((api) => api.post('/api/bins/apply', { ids }), { onDone: () => sel.remove.clear() })
    onchange()
  }
  async function finish() {
    // with a media type chosen, "all" means all of that type (the list shows only those)
    const ids = sel.keep.size ? [...sel.keep] : media.value !== 'all' ? bins.keep.map((f) => f.id) : []
    const n = ids.length || bins.keep.length
    if (!n) return
    const ok = await confirmDialog(t('bins.finish_title'), t('bins.finish_confirm', { n: num(n) }) + scopeNote(), { okLabel: t('bins.finish') })
    if (!ok) return
    const r = await api.post('/api/bins/finish', ids.length ? { ids } : {})
    toast(t('bins.finished', { n: r.count }), { kind: 'success' })
    sel.keep.clear()
    onchange()
  }
  // keys (when no big view is open): → or K moves the selection of "To remove" to "Keep",
  // ← or Del the selection of "Keep" to "To remove"
  function key(e) {
    if (document.querySelector('[data-testid="lightbox"]') || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return
    if ((e.key === 'ArrowRight' || e.key === 'k' || e.key === 'K') && sel.remove.size) move([...sel.remove], 'keep')
    else if ((e.key === 'ArrowLeft' || e.key === 'Delete') && sel.keep.size) move([...sel.keep], 'remove')
    else return
    e.preventDefault()
  }
  function selectAll(b) {
    if (sel[b].size === bins[b].length) sel[b].clear()
    else bins[b].forEach((f) => sel[b].add(f.id))
  }
  function dragStart(e, b, f) {
    const ids = sel[b].has(f.id) ? [...sel[b]] : [f.id]
    e.dataTransfer.setData('application/x-ks-ids', JSON.stringify({ from: b, ids }))
    e.dataTransfer.effectAllowed = 'move'
  }
  function drop(e, b) {
    e.preventDefault()
    over = null
    try {
      const d = JSON.parse(e.dataTransfer.getData('application/x-ks-ids') || '{}')
      if (d.from && d.from !== b) move(d.ids, b)
    } catch {}
  }
</script>

<svelte:window onkeydown={key} />
<div class="check" data-testid="bins-overview">
  <div class="row head">
    <h2 class="grow">{t('bins.check_title')}</h2>
    <button class="btn" onclick={onclose} data-testid="bins-close"><Icon name="close" size={18} />{t('bins.back')}</button>
  </div>
  <p class="small muted">{t('bins.check_hint', { dir: cleanupDir() })}</p>
  <div class="cols">
    {#each ['remove', 'keep'] as b}
      <section class="col {b}" class:over={over === b} data-testid={`check-${b}`}
        ondragover={(e) => { e.preventDefault(); over = b }} ondragleave={() => (over = null)} ondrop={(e) => drop(e, b)}>
        <div class="colhead">
          <b>{t(binKey(b))}</b><span class="muted" data-testid={`check-${b}-count`}>{num(bins[b].length)}</span>
          {#if sel[b].size}<span class="small">· {t('common.selected', { n: sel[b].size })}</span>{/if}
        </div>
        <div class="tools">
          <button class="btn small" onclick={() => selectAll(b)} disabled={!bins[b].length} data-testid={`check-${b}-all`}>
            {sel[b].size && sel[b].size === bins[b].length ? t('common.clear_selection') : t('sugg.select_all')}</button>
          <button class="btn small" onclick={() => move([...sel[b]], other(b))} disabled={!sel[b].size} title={!sel[b].size ? t('why.select_first') : ''} data-testid={`check-${b}-move`}>
            {b === 'remove' ? t(binKey('keep', 'to')) : t(binKey('remove', 'to'))}</button>
          <button class="btn small" onclick={() => unbin(b)} disabled={!sel[b].size} title={!sel[b].size ? t('why.select_first') : ''}>{t('bins.unbin')}</button>
          <span class="spacer"></span>
          {#if b === 'remove'}
            <button class="btn danger small" onclick={apply} disabled={!movable.length}
              title={!sel.remove.size ? t('why.select_first') : !movable.length ? t('preserve.why_apply') : ''} data-testid="check-apply">
              <Icon name="cleanup" size={16} />{t('bins.apply_n', { n: movable.length, dir: cleanupDir() })}</button>
          {:else}
            <button class="btn success small" onclick={finish} disabled={!bins.keep.length} data-testid="check-finish">
              <Icon name="check" size={16} />{sel.keep.size ? t('bins.finish_n', { n: sel.keep.size }) : t('bins.finish')}</button>
          {/if}
        </div>
        <!-- the hint keeps its space when hidden: tiles must not jump under the mouse (double click) -->
        {#if bins[b].length}<div class="whyslot" class:off={sel[b].size > 0}><Why text={t('why.select_first')} /></div>{/if}
        {#if b === 'remove' && keptBack > 0}<Why testid="check-preserved" text={t('preserve.kept_back', { n: keptBack })} />{/if}
        {#if bins[b].length}
          <div class="gridwrap" data-testid={`check-${b}-grid`}>
            <JustifiedGrid items={bins[b]} selected={sel[b]} clickSelects groupByDate={false} timeline={false} targetHeight={150}
              testid="check-tile" onopen={(i) => onopen(b, i)} ondragstart={(e, f) => dragStart(e, b, f)}
              tileTitle={(f) => (f.note ? `${srcLabel(f.folder)}\n${f.note}` : srcLabel(f.folder))}>
              {#snippet badge(f)}
                {#if f.protected}<span class="prot" title={t('bins.protected', { names: f.important.join(', ') })} data-testid="check-protected"><Icon name="shield" size={14} /></span>{/if}
                <button class="mv" title={b === 'remove' ? t(binKey('keep', 'to')) : t(binKey('remove', 'to'))} data-testid="check-tile-move"
                  onclick={(e) => { e.stopPropagation(); move(sel[b].has(f.id) ? [...sel[b]] : [f.id], other(b)) }}
                  ondblclick={(e) => e.stopPropagation()}>
                  <Icon name={b === 'remove' ? 'right' : 'left'} size={16} /></button>
              {/snippet}
            </JustifiedGrid>
          </div>
        {:else}
          <div class="empty small muted">{t('bins.empty_' + b)}</div>
        {/if}
        {#if hidden[b]}<div class="small muted">{t('bins.hidden', { n: hidden[b] })}</div>{/if}
      </section>
    {/each}
  </div>
</div>

<style>
  .head { align-items: center; gap: 10px; }
  .head h2 { margin: 0; font-size: 1.2rem; }
  .cols { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; align-items: start; }
  .col { border-radius: 14px; padding: 12px; display: flex; flex-direction: column; gap: 10px; min-width: 0; }
  .col.remove { background: rgba(220, 60, 60, .08); border: 1px solid rgba(220, 60, 60, .3); }
  .col.keep { background: rgba(60, 170, 90, .08); border: 1px solid rgba(60, 170, 90, .3); }
  .col.over { outline: 3px dashed var(--ks-anthrazit, #888); outline-offset: 2px; }
  .colhead { display: flex; gap: 8px; align-items: baseline; }
  .tools { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .spacer { flex: 1; }
  .gridwrap { min-height: 60px; }
  .whyslot.off { visibility: hidden; }
  .gridwrap :global(.prot) { z-index: 2; position: absolute; left: 6px; bottom: 6px; width: 22px; height: 22px; border-radius: 50%; background: rgba(60, 170, 90, .9);
    color: #fff; display: grid; place-items: center; }
  .gridwrap :global(.mv) { z-index: 2; position: absolute; right: 6px; bottom: 6px; width: 30px; height: 30px; border-radius: 50%; border: none; cursor: pointer;
    background: rgba(10, 11, 12, .7); color: #fff; display: grid; place-items: center; }
  .gridwrap :global(.mv:hover) { background: rgba(10, 11, 12, .95); }
  .empty { padding: 24px 0; text-align: center; }
  @media (max-width: 820px) { .cols { grid-template-columns: 1fr; } }
</style>
