// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Mobile swipe view: phones (touch, narrow screen) get it automatically, unless the user chose
// the normal view (remembered per browser). Desktop browsers always start with the normal view.
import { storeGet, storeSet } from './storage.js'

export function isPhone() {
  try {
    const touch = window.matchMedia('(pointer: coarse)').matches || navigator.maxTouchPoints > 0
    return touch && Math.min(window.innerWidth, window.innerHeight) <= 820
  } catch { return false }
}
export function preferSwipe() {
  const v = storeGet('ks-view')
  if (v === 'desktop') return false
  if (v === 'swipe') return true
  return isPhone()
}
export function setView(v) { storeSet('ks-view', v) }
