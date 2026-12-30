// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Folder choices for filter fields: library roots and their scanned sub folders.
import { api } from './api.js'

export async function folderOptions() {
  const r = await api.get('/api/tree')
  const out = []
  for (const root of r.items) {
    out.push(root.path)
    const c = await api.get(`/api/tree?path=${encodeURIComponent(root.path)}`)
    for (const x of c.items) if (x.scanned) out.push(x.path)
  }
  return out
}
