<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, confirmDialog, toast } from '../lib/state.svelte.js'
  import { tsToDateTime } from '../lib/format.js'
  import Icon from '../components/Icon.svelte'

  let items = $state([])
  let total = $state(0)
  let limit = $state(200)
  let tab = $state('actions')
  let notices = $state([])

  $effect(() => { app.dataVersion; app.toasts.length; if (tab === 'notices') api.get('/api/notices').then((r) => (notices = r.items)) })

  $effect(() => {
    app.dataVersion
    api.get(`/api/actions?limit=${limit}`).then((r) => { items = r.items; total = r.total })
  })

  // group consecutive actions by batch
  const batches = $derived.by(() => {
    const out = []
    for (const a of items) {
      const last = out[out.length - 1]
      if (last && last.id === a.batch_id) last.items.push(a)
      else out.push({ id: a.batch_id, label: a.batch_label, items: [a] })
    }
    return out
  })

  async function undo(a) {
    try { await api.post(`/api/actions/${a.id}/undo`); toast(t('done.undone'), { kind: 'success' }) }
    catch (e) { toast(e.message, { kind: 'error', timeout: 8000 }) }
    app.dataVersion++
  }
  async function undoBatch(b) {
    const n = b.items.filter((a) => a.status === 'done' && a.kind !== 'undo' && a.kind !== 'purge').length
    if (!(await confirmDialog(t('log.undo_batch'), t('log.undo_batch_confirm', { n })))) return
    const r = await api.post(`/api/batches/${b.id}/undo`)
    toast(t('log.undone_n', { n: r.undone }) + (r.errors.length ? t('log.undo_errors', { n: r.errors.length, error: r.errors[0].error }) : ''), { kind: r.errors.length ? 'warn' : 'success', timeout: 8000 })
    app.dataVersion++
  }
  const undoable = (a) => a.status === 'done' && ['move', 'replace', 'reset', 'organize', 'redate'].includes(a.kind)
  const statusClass = { done: 'neutral', failed: 'neutral', undone: '', planned: '', purged: '' }
</script>

<div class="page">
  <div class="page-head">
    <div class="grow"><h1>{t('log.title')}</h1><div class="sub">{t('log.sub')}</div></div>
    <a class="btn" href="/api/actions/export.csv">{t('log.export')} CSV</a>
    <a class="btn" href="/api/actions/export.json">{t('log.export')} JSON</a>
  </div>
  <div class="tabs logtabs" role="tablist">
    <button class:active={tab === 'actions'} onclick={() => (tab = 'actions')} data-testid="log-tab-actions">{t('log.tab_actions')}</button>
    <button class:active={tab === 'notices'} onclick={() => (tab = 'notices')} data-testid="log-tab-notices">{t('log.tab_notices')}</button>
  </div>
  {#if tab === 'notices'}
    {#if !notices.length}<div class="empty">{t('log.notices_empty')}</div>
    {:else}
      <section class="card"><table class="table" data-testid="log-notices"><tbody>
        {#each notices as n}
          <tr>
            <td class="nowrap small muted">{tsToDateTime(n.ts)}</td>
            <td><span class="badge {n.kind === 'error' ? 'neutral' : ''}">{t('log.nkind.' + n.kind)}</span></td>
            <td class="grow">{n.text}{#if n.count > 1}<span class="muted small"> · {n.count}×</span>{/if}{#if n.sub}<div class="small muted">{n.sub}</div>{/if}</td>
          </tr>
        {/each}
      </tbody></table></section>
    {/if}
  {:else if !items.length}
    <div class="empty">{t('log.empty')}</div>
  {:else}
    {#each batches as b}
      <section class="card batch">
        <div class="row">
          <b>{b.label || t('log.batch_n', { id: b.id })}</b>
          <span class="muted small">#{b.id} · {tsToDateTime(b.items[b.items.length - 1].ts)}</span>
          <span class="spacer"></span>
          {#if b.items.filter(undoable).length > 1}
            <button class="btn small" onclick={() => undoBatch(b)}><Icon name="undo" size={16} />{t('log.undo_batch')}</button>
          {/if}
        </div>
        <table class="table">
          <tbody>
            {#each b.items as a}
              <tr>
                <td class="nowrap small muted">{tsToDateTime(a.ts)}</td>
                <td><span class="badge">{t('log.kind.' + a.kind)}</span></td>
                <td class="grow">
                  <div class="path">{a.src}</div>
                  {#if a.dst}<div class="path muted">→ {a.dst}</div>{/if}
                  {#if a.kind === 'replace'}<div class="path muted">{t('log.replacement', { path: a.extra.copy_from })}</div>{/if}
                  <div class="small muted">{a.reason}{a.error ? ' – ' + a.error : ''}</div>
                </td>
                <td><span class="badge {statusClass[a.status] || ''}">{t('log.status.' + a.status)}</span></td>
                <td>{#if undoable(a)}<button class="btn small ghost" onclick={() => undo(a)}><Icon name="undo" size={16} />{t('common.undo')}</button>{/if}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </section>
    {/each}
    {#if total > items.length}<div class="row" style="justify-content:center"><button class="btn" onclick={() => (limit += 500)}>{t('common.load_more')}</button></div>{/if}
  {/if}
</div>

<style>
  .batch { margin-bottom: 14px; display: flex; flex-direction: column; gap: 8px; }
  .nowrap { white-space: nowrap; }
  .logtabs { display: inline-flex; margin-bottom: 14px; }
</style>
