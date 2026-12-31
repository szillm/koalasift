// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Putting pictures into albums from the album sidebar, drag and drop and the shortcuts: the
// same note with undo everywhere; sorted-out pictures are left out (check_skipped).
import { t } from './i18n.js'
import { api } from './api.js'
import { toast } from './state.svelte.js'
import { num } from './format.js'
import { storeSet } from './storage.js'

export const DRAG_TYPE = 'application/x-koalasift-ids'

// albums changed (added pictures, shortcut, new album): the album lists reload, the page below
// (review mode, events) keeps its place
export const albumsTick = $state({ v: 0 })

// start of a drag: the dragged picture, or the whole selection when the picture is part of it
export function dragIds(e, ids) {
  try {
    e.dataTransfer.setData(DRAG_TYPE, JSON.stringify(ids))
    e.dataTransfer.setData('text/plain', t('sidebar.drag_n', { n: ids.length }))
    e.dataTransfer.effectAllowed = 'copy'
  } catch { /* some browsers refuse custom types: drag and drop is then not available */ }
}

export const DRAG_EVENT = 'application/x-koalasift-event'

export function dragEvent(e, ev) {
  try {
    e.dataTransfer.setData(DRAG_EVENT, String(ev.id))
    e.dataTransfer.setData('text/plain', ev.title || '')
    e.dataTransfer.effectAllowed = 'copy'
  } catch { /* see dragIds */ }
}

export function draggedEvent(e) {
  try { return Number(e.dataTransfer.getData(DRAG_EVENT)) || null } catch { return null }
}

export function draggedIds(e) {
  try { return JSON.parse(e.dataTransfer.getData(DRAG_TYPE) || '[]').map(Number).filter(Boolean) } catch { return [] }
}

export function rememberAlbum(a) {
  let recent = []
  try { recent = JSON.parse(localStorage.getItem('ks-recent-albums') || '[]') } catch { recent = [] }
  recent = [a.id, ...recent.filter((x) => x !== a.id)].slice(0, 20)
  storeSet('ks-recent-albums', JSON.stringify(recent))
}

export async function addToAlbum(a, ids, event = null) {
  try {
    const r = await api.post(`/api/albums/${a.id}/items`, event ? { event, check_skipped: true } : { add: ids, check_skipped: true })
    const undo = r.added_ids || []
    const left = r.skipped_ids?.length ? ' ' + t('sidebar.skipped_left', { n: num(r.skipped_ids.length) }) : ''
    const msg = r.added ? (!event && ids.length === 1 ? t('albums.added_one', { name: a.name }) : t('sidebar.added_n', { n: num(r.added), name: a.name }))
      : r.skipped_ids?.length ? t('sidebar.only_skipped') : t('albums.already_in', { name: a.name })
    toast(msg + (r.added ? left : ''), {
      kind: r.added ? 'success' : 'warn',
      action: undo.length ? { label: t('common.undo'), run: async () => {
        await api.post(`/api/albums/${a.id}/items`, { remove: undo })
        toast(t('albums.undone', { name: a.name }))
        albumsTick.v++
      } } : null })
    albumsTick.v++
    return r
  } catch (e) { toast(e.message, { kind: 'error' }); return null }
}
