// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Global UI state: session, toasts, dialogs, running job.
import { t } from './i18n.js'

export const app = $state({
  authed: null, // null = unknown, false = login screen
  sourceUrl: 'https://github.com/szillm/koalasift', // AGPL section 13 link, set from /api/health
  me: null,
  job: null,
  stats: null,
  toasts: [],
  toTop: false, // the "back to top" button is shown (toasts sit above it)
  overlays: 0, // open full screen views (big image, compare): toasts go into their header
  dialog: null, // { kind: 'ack' | 'dry' | 'confirm', ... , resolve }
  dataVersion: 0, // bump to make pages reload after actions
  binsVersion: 0, // bump after basket changes (sidebar counter)
  tour: false, // first-start tour shown
  shortcuts: false, // "?" overview of the keyboard shortcuts
})

// Toasts: small notes in the lower right corner (in the big views: one line in the header).
// Plain notes vanish after ~3 s (pause while hovered), errors stay until closed. The same note
// shortly after another one is merged ("5 images replaced"). Every note also goes to the log.
const TOAST_MS = 3000
const timers = new Map()   // id -> { handle, left, started }
let toastId = 0

function arm(item, ms) {
  disarm(item.id)
  if (item.kind === 'error') return              // errors stay until closed
  timers.set(item.id, { handle: setTimeout(() => dismiss(item.id), ms), left: ms, started: Date.now() })
}
function disarm(id) {
  const tm = timers.get(id)
  if (tm) clearTimeout(tm.handle)
  timers.delete(id)
}
export function pauseToast(id) {
  const tm = timers.get(id)
  if (!tm) return
  clearTimeout(tm.handle)
  tm.left = Math.max(800, tm.left - (Date.now() - tm.started))
  tm.handle = null
}
export function resumeToast(id) {
  const tm = timers.get(id)
  if (!tm || tm.handle) return
  tm.started = Date.now()
  tm.handle = setTimeout(() => dismiss(id), tm.left)
}

async function logNotice(item, merged) {
  try {
    const { api } = await import('./api.js')
    await api.post('/api/notices', { kind: item.kind, text: item.text, sub: item.sub || '', group: item.key, merged })
  } catch { /* the note itself is shown anyway */ }
}

// opts: kind (info|success|warn|error), sub, action {label, run}, group (merge key),
// n (amount for merging, default 1), plural (n) => text for merged notes, batches (undo ids)
export function toast(text, opts = {}) {
  const kind = opts.kind || 'info'
  const key = opts.group || kind + '|' + text
  const prev = app.toasts.find((x) => x.key === key)
  if (prev) {
    prev.count += 1
    prev.n += opts.n ?? 1
    prev.text = prev.plural ? prev.plural(prev.n) : `${prev.base} (${prev.count}×)`
    if (opts.sub) prev.sub = opts.sub
    if (opts.batches?.length) prev.batches = [...(prev.batches || []), ...opts.batches]
    if (opts.action && !prev.batches) prev.action = opts.action
    arm(prev, prev.action ? TOAST_MS + 2000 : TOAST_MS)
    logNotice({ ...prev, text }, true)
    return prev.id
  }
  const id = ++toastId
  const item = { id, key, kind, base: text, text, sub: opts.sub || null, action: opts.action || null,
    plural: opts.plural || null, count: 1, n: opts.n ?? 1, batches: opts.batches || null, link: opts.link || null }
  app.toasts.push(item)
  arm(app.toasts[app.toasts.length - 1], item.action || item.batches ? TOAST_MS + 2000 : TOAST_MS)
  logNotice(item, false)
  return id
}
export function dismiss(id) {
  disarm(id)
  const i = app.toasts.findIndex((x) => x.id === id)
  if (i >= 0) app.toasts.splice(i, 1)
}
// run a toast's action: undo all merged batches, or the single action
export async function runToastAction(tt) {
  dismiss(tt.id)
  if (tt.batches?.length) {
    const { api } = await import('./api.js')
    let errors = 0
    for (const b of [...tt.batches].reverse()) {
      try { const r = await api.post(`/api/batches/${b}/undo`); errors += r.errors?.length || 0 }
      catch (e) { errors++; toast(e.message, { kind: 'error' }) }
    }
    toast(t('done.undone') + (errors ? ' – ' + t('done.errors', { n: errors }) : ''), { kind: errors ? 'warn' : 'success' })
    bump()
  } else tt.action?.run()
}

function openDialog(d) {
  return new Promise((resolve) => {
    app.dialog = { ...d, resolve: (v) => { app.dialog = null; resolve(v) } }
  })
}

export const askAck = () => openDialog({ kind: 'ack' })
export const showDryRun = (result) => openDialog({ kind: 'dry', result })
export const confirmDialog = (title, text, opts = {}) =>
  openDialog({ kind: 'confirm', title, text, danger: !!opts.danger, okLabel: opts.okLabel, cancelLabel: opts.cancelLabel })

// Name of the cleanup folder on disk (from the server; the fallback is only used before /api/me is loaded).
export const cleanupDir = () => app.me?.cleanup_dirname || '_KoalaSift-Cleanup'

export function bump() { app.dataVersion++ }
// true if two API answers carry the same data (used to skip re-rendering unchanged lists)
export function sameJSON(a, b) {
  if (a === b) return true
  if (!a || !b) return false
  try { return JSON.stringify(a) === JSON.stringify(b) } catch { return false }
}

// Runs a file action and handles dry-run display, toast and undo.
export async function perform(apiCall, { onDone, undo = true } = {}) {
  const { api } = await import('./api.js')
  let res
  try {
    res = await apiCall(api)
  } catch (e) {
    if (!e.cancelled && e.message !== 'login') toast(e.message, { kind: 'error', timeout: 8000 })
    return null
  }
  if (res?.dry_run) {
    await showDryRun(res)
    return res
  }
  const n = res?.done?.length
  // archive (preserve) sources: not an error, the pictures are only marked as "Skip"
  const preserved = res?.preserved || 0
  const errList = (res?.errors || []).filter((e) => !e.preserved)
  const errors = errList.length
  const text = n === 0 && preserved ? t('done.preserved', { n: preserved })
    : n != null ? t('done.removed', { n, c: cleanupDir() }) : t('done.replaced')
  const batchId = res?.batch_id
  const replaced = n == null
  toast(text, {
    kind: errors ? 'warn' : 'success',
    sub: errors ? t('done.errors', { n: errors }) + ': ' + errList.map((e) => e.error).slice(0, 2).join('; ')
      : preserved && n ? t('done.preserved', { n: preserved }) : app.me?.nextcloud ? t('done.occ') : undefined,
    group: errors || preserved ? null : replaced ? 'done-replaced' : 'done-removed',
    n: replaced ? 1 : n,
    plural: replaced ? (k) => t('done.replaced_n', { n: k }) : (k) => t('done.removed', { n: k, c: cleanupDir() }),
    batches: undo && batchId ? [batchId] : null,
    action: undo && batchId ? { label: t('common.undo') } : null,
    link: replaced && !errors ? { label: t('done.view_cleanup'), href: '#/cleanup' } : null,
  })
  bump()
  onDone && onDone(res)
  return res
}

// Reason text when a button is disabled because another job is running (or null).
export function jobBusyReason(t) {
  const j = app.job
  if (!j || !['queued', 'running', 'paused'].includes(j.status)) return null
  return t('why.job', { kind: t('scan.kind.' + j.kind), status: t('scan.status.' + j.status) })
}

