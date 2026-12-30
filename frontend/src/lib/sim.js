// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Colour class and text for a candidate's similarity (see .sim in app.css).
export const SIM_LOW = 0.7
export function simClass(sim, threshold) {
  if (sim != null && sim >= threshold) return 'ok'
  if (sim != null && sim >= SIM_LOW) return 'mid'
  return 'low'
}
export const pct = (s) => (s == null ? '–' : `${Math.round(s * 100)} %`)
