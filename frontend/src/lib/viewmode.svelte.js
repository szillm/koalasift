// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// View of this device: "auto" (phone layout on narrow screens), "mobile" or "desktop"; remembered
// per browser. Sets ks-phone / ks-tablet on <html>, which the layout and pages use.
import { storeGet, storeSet } from './storage.js'

const MODES = ['auto', 'mobile', 'desktop']
export const view = $state({ mode: MODES.includes(storeGet('ks-viewmode')) ? storeGet('ks-viewmode') : 'auto',
  width: typeof window !== 'undefined' ? window.innerWidth : 1280,
  tabletReview: storeGet('ks-tablet-review') === 'grid' ? 'grid' : 'swipe' })

function touch() {
  try { return window.matchMedia('(pointer: coarse)').matches || navigator.maxTouchPoints > 0 } catch { return false }
}
// phone: narrow screen (or chosen); tablet: touch device up to 1366 px (not when "desktop" is chosen)
export function isPhoneView() {
  if (view.mode === 'desktop') return false
  if (view.mode === 'mobile') return true
  return view.width < 700
}
export function isTabletView() {
  if (view.mode === 'desktop' || isPhoneView()) return false
  if (view.mode === 'mobile') return true
  return touch() && view.width <= 1366
}
export function setViewMode(m) {
  if (!MODES.includes(m)) return
  view.mode = m
  storeSet('ks-viewmode', m)
  apply()
}
export function setTabletReview(v) { view.tabletReview = v === 'grid' ? 'grid' : 'swipe'; storeSet('ks-tablet-review', view.tabletReview) }
export function apply() {
  if (typeof document === 'undefined') return
  const el = document.documentElement
  el.classList.toggle('ks-phone', isPhoneView())
  el.classList.toggle('ks-tablet', isTabletView())
  el.classList.toggle('ks-desktop-forced', view.mode === 'desktop')
}
if (typeof window !== 'undefined') {
  window.addEventListener('resize', () => { view.width = window.innerWidth; apply() })
  apply()
}
