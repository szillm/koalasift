// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
import { intlLocale, t } from './i18n.js'

export function bytes(n) {
  if (n == null) return '–'
  const u = ['B', 'KB', 'MB', 'GB', 'TB']
  let i = 0
  let v = Number(n)
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++ }
  return `${v.toLocaleString(intlLocale(), { maximumFractionDigits: v < 10 && i > 0 ? 1 : 0 })} ${u[i]}`
}

export const num = (n) => (n == null ? '–' : Number(n).toLocaleString(intlLocale()))

export function duration(sec) {
  if (sec == null) return '–'
  sec = Math.round(sec)
  if (sec < 60) return `${sec} s`
  const m = Math.round(sec / 60)
  if (m < 60) return `${m} min`
  const h = Math.floor(m / 60)
  return `${h} h ${m % 60} min`
}

export function dateTime(iso) {
  if (!iso) return '–'
  const d = new Date(iso)
  if (isNaN(d)) return iso
  return d.toLocaleString(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' })
}

export function dateLong(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  return d.toLocaleDateString(intlLocale(), { weekday: 'short', day: 'numeric', month: 'long', year: 'numeric' })
}

export function tsToDateTime(ts) {
  if (!ts) return '–'
  return new Date(ts * 1000).toLocaleString(intlLocale(), { dateStyle: 'medium', timeStyle: 'medium' })
}

export function relTime(ts) {
  if (!ts) return ''
  const diff = Date.now() / 1000 - ts
  if (diff < 90) return t('time.just_now')
  if (diff < 3600) return t('time.min_ago', { n: Math.round(diff / 60) })
  if (diff < 86400) return t('time.h_ago', { n: Math.round(diff / 3600) })
  return tsToDateTime(ts)
}

export function resolution(f) {
  if (!f || !f.width) return '–'
  const mp = (f.width * f.height) / 1e6
  return `${f.width} × ${f.height} (${mp.toLocaleString(intlLocale(), { maximumFractionDigits: 1 })} MP)`
}

export const camera = (f) => [f?.make, f?.model].filter(Boolean).join(' ') || null

// video length as m:ss (h:mm:ss from one hour on)
export function clock(sec) {
  if (sec == null) return ''
  sec = Math.max(0, Math.round(sec))
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = String(sec % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`
}
