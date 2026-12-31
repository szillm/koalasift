// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Tiny hash router: #/page?key=value
import { setMedia } from './media.svelte.js'

// old addresses: the separate videos section is part of "Clean up" now (filter "Videos"):
// #/videos?filter=similar -> duplicates, other filters -> video hints on the suggestions page
function alias(r) {
  if (r.page !== 'videos') return r
  setMedia('video')
  const f = r.params.filter
  const page = f === 'similar' ? 'dupes' : 'suggestions'
  const params = f && f !== 'similar' ? { filter: f } : {}
  const qs = new URLSearchParams(params).toString()
  try { history.replaceState(null, '', `#/${page}${qs ? '?' + qs : ''}`) } catch { /* old browsers: the hash stays */ }
  return { page, params }
}

function parse() {
  const h = location.hash.replace(/^#\/?/, '')
  const [path, qs] = h.split('?')
  return alias({ page: path || 'overview', params: Object.fromEntries(new URLSearchParams(qs || '')) })
}

export const route = $state(parse())

window.addEventListener('hashchange', () => {
  const r = parse()
  route.page = r.page
  route.params = r.params
})

export function go(page, params = {}) {
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')).toString()
  location.hash = `#/${page}${qs ? '?' + qs : ''}`
}

export const folderLink = (folder) => `#/folder?path=${encodeURIComponent(folder)}`
