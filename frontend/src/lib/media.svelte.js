// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Media type filter "All / Photos / Videos" of the list and sorting pages. One choice for all
// pages, remembered per browser. Live photo pairs (picture + .MOV) are one picture entry: they
// count as photos and the video travels with them. The server filters with ?media=image|video.
import { storeSet } from './storage.js'

const TYPES = ['all', 'image', 'video']
const saved = (() => { try { const v = localStorage.getItem('ks-media'); return TYPES.includes(v) ? v : 'all' } catch { return 'all' } })()

export const media = $state({ value: saved })

export function setMedia(v) {
  media.value = TYPES.includes(v) ? v : 'all'
  storeSet('ks-media', media.value)
}

export const isVideo = (f) => (f?.media || 'image') === 'video'
export const mediaOk = (f) => media.value === 'all' || (media.value === 'video') === isVideo(f)

// appends &media=image|video to an API url when a type is chosen
export function withMedia(url) {
  if (media.value === 'all') return url
  return url + (url.includes('?') ? '&' : '?') + 'media=' + media.value
}

export function countMedia(items) {
  let v = 0
  for (const f of items || []) if (isVideo(f)) v++
  const n = (items || []).length
  return { all: n, image: n - v, video: v }
}
