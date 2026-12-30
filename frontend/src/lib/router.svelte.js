// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Tiny hash router: #/page?key=value
function parse() {
  const h = location.hash.replace(/^#\/?/, '')
  const [path, qs] = h.split('?')
  return { page: path || 'overview', params: Object.fromEntries(new URLSearchParams(qs || '')) }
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
