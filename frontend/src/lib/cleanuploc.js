// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Change the location of a cleanup folder (one source or the default for all): preview what lies
// there now, ask whether it moves along (copy + checksum on another drive) or stays, then apply.
import { api } from './api.js'
import { t } from './i18n.js'
import { bytes, num } from './format.js'
import { app, confirmDialog, showDryRun, toast } from './state.svelte.js'

export async function changeCleanupLocation(source, dir) {
  const body = { source, dir }
  let pv
  try { pv = await api.post('/api/cleanup/location', { ...body, preview: true }) }
  catch (e) { toast(e.message, { kind: 'error' }); return false }
  const files = pv.plan.reduce((a, p) => a + p.files, 0)
  const size = pv.plan.reduce((a, p) => a + p.bytes, 0)
  const slow = pv.plan.some((p) => p.files && !p.same_drive)
  let move = false
  if (files) {
    move = await confirmDialog(t('cleanuploc.move_title'),
      t('cleanuploc.move_text', { n: num(files), size: bytes(size) }) + (slow ? ' ' + t('cleanuploc.slow') : ''),
      { okLabel: t('cleanuploc.move_ok'), cancelLabel: t('cleanuploc.stay') })
    if (move === null) return false
  }
  let r
  try { r = await api.post('/api/cleanup/location', { ...body, move }) }
  catch (e) { toast(e.message, { kind: 'error' }); return false }
  if (r.dry_run) { await showDryRun({ plan: r.plan.map((p) => ({ path: p.from, dst: p.to, files: p.files, bytes: p.bytes })) }); return false }
  if (r.errors?.length) { toast(t('cleanuploc.move_failed', { n: num(r.errors.length) }), { kind: 'error' }); return false }
  toast(move ? t('cleanuploc.moved', { n: num(r.moved) }) : t('settings.saved'), { kind: 'success' })
  app.dataVersion++
  return true
}
