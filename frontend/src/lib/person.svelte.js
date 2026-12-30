// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Global person filter: applies to all image views (folders, broken, duplicates, suggestions, review).
import { storeSet } from './storage.js'
const saved = (() => { try { return JSON.parse(localStorage.getItem('ks-person') || 'null') } catch { return null } })()

export const personFilter = $state({ id: saved?.id ?? null, name: saved?.name ?? null })

export function setPerson(p) {
  personFilter.id = p?.id ?? null
  personFilter.name = p ? (p.name || `Person ${p.id}`) : null
  storeSet('ks-person', JSON.stringify(personFilter.id ? { id: personFilter.id, name: personFilter.name } : null))
}

// appends &person=<id> to an API url when the filter is active
export function withPerson(url) {
  if (!personFilter.id) return url
  return url + (url.includes('?') ? '&' : '?') + 'person=' + personFilter.id
}
