// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Remembering UI choices must never break a page: private windows and full quotas make
// localStorage.setItem throw, then the choice is simply not remembered.
export function storeSet(key, value) {
  try { localStorage.setItem(key, value) } catch { /* not remembered */ }
}
export function sessionSet(key, value) {
  try { sessionStorage.setItem(key, value) } catch { /* not remembered */ }
}
export function storeGet(key) {
  try { return localStorage.getItem(key) } catch { return null }
}
