// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Which analyses are switched on (backend analysis.py keeps the same lists): areas whose
// analysis is off are greyed out and explain how to switch it on.
import { app } from './state.svelte.js'

export const PARTS = ['base', 'exact', 'similar', 'broken', 'failed', 'junk', 'sensitive', 'ocr', 'faces', 'clip', 'places', 'dates', 'video']
// pages (sidebar entries, direct addresses) and the analysis they need
export const PAGES = { broken: 'broken', people: 'faces', person: 'faces', dates: 'dates', similar: 'clip' }
// tabs of the suggestions page
export const SUGG = { meme: 'junk', screenshot: 'junk', greeting: 'junk', document: 'junk', whatsapp: 'junk', unsure: 'junk',
  failed: 'failed', poor: 'failed', sensitive: 'sensitive' }
// tabs of the duplicates page
export const DUPES = { exact: 'exact', similar: 'similar' }

/** On (globally or for at least one source)? Unknown (older server, not loaded yet): on. */
export function partOn(id) {
  const a = app.me?.analysis
  return !id || !a || a[id] !== false
}

/** The analysis a page needs, when it is switched off; else null. */
export function pageOff(page) {
  if (page === 'dupes') return !partOn('exact') && !partOn('similar') ? 'similar' : null
  const id = PAGES[page]
  return id && !partOn(id) ? id : null
}

export const settingsLink = (id) => `#/settings?analysis=${id}`
