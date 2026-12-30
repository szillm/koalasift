// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Sources ("libraries"): source name in front of every path, and the global source filter.
import { storeSet } from './storage.js'
import { app } from './state.svelte.js'

const saved = localStorage.getItem('ks-src')
// prefix of the chosen source, or null = all sources
export const sourceFilter = $state({ prefix: saved === null ? null : saved })

export function setSource(prefix) {
  sourceFilter.prefix = prefix ?? null
  if (prefix === null || prefix === undefined) localStorage.removeItem('ks-src')
  else storeSet('ks-src', prefix)
  app.dataVersion++                      // every page reloads its list
}

const libs = () => app.me?.libraries || []

// the source a stored path belongs to (longest prefix)
export function sourceOf(path) {
  let best = null
  for (const l of libs()) {
    if (l.prefix === '' || path === l.prefix || path?.startsWith(l.prefix + '/')) {
      if (!best || l.prefix.length > best.prefix.length) best = l
    }
  }
  return best
}

// "USB drive · /DCIM/2019/x.jpg"
export function srcLabel(path) {
  if (path == null) return ''
  const l = sourceOf(path)
  if (!l) return path
  const rest = l.prefix ? path.slice(l.prefix.length) : '/' + path
  return `${l.name} · ${rest || '/'}`
}

export function isOffline(path) {
  const l = sourceOf(path)
  return !!l && l.online === false
}
