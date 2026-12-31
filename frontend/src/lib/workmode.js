// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Work mode (header switch and overview cards): "Clean up" or "Keep & Curate". It is the
// default mode of all sources; sources may differ (marked in the source list). The dry run
// stays a separate safety switch and applies to both modes.
import { t } from './i18n.js'
import { api } from './api.js'
import { app, cleanupDir, confirmDialog, toast } from './state.svelte.js'

export const MODES = ['cleanup', 'preserve']

export async function setWorkMode(mode) {
  if (!MODES.includes(mode) || app.me?.work_mode === mode) return false
  const text = t('workmode.confirm_' + mode, { dir: cleanupDir() }) + (app.me?.dry_run ? '\n\n' + t('workmode.confirm_dry') : '')
  const ok = await confirmDialog(t('workmode.confirm_title_' + mode), text,
    { danger: mode === 'cleanup', okLabel: t('workmode.switch_to_' + mode) })
  if (!ok) return false
  try {
    const r = await api.put('/api/work-mode', { mode })
    app.me = await api.get('/api/me')
    app.dataVersion++
    toast(t('workmode.switched_' + mode) + (r.differs.length ? ' ' + t('workmode.still_differ', { names: r.differs.join(', ') }) : ''),
      { kind: 'success' })
    return true
  } catch (e) { toast(e.message, { kind: 'error' }); return false }
}
