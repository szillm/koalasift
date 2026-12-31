// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Warning before big actions (basket, replace, writing dates into originals) when the last
// backup is older than the configured number of days. Only a note in the confirmation: it never
// blocks, and without a setup in the settings there is no note at all.
import { api } from './api.js'
import { t } from './i18n.js'

export async function backupNote() {
  try {
    const s = await api.get('/api/backup/status')
    if (!s.configured || !s.stale) return ''
    if (s.error && s.last == null) return '\n\n⚠ ' + t('backup.warn_unknown')
    if (s.last == null) return '\n\n⚠ ' + t('backup.warn_none')
    return '\n\n⚠ ' + t('backup.warn_old', { days: Math.floor(s.age_days), max: s.days })
  } catch { return '' }
}
