// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Texts in English and German. The language comes from (first match):
// the user's saved choice (server, /api/me) or the choice made on the login page (localStorage),
// KS_DEFAULT_LANGUAGE (server), the browser language, English.
// Switching reloads the page, so every component is rendered in the new language.
import de from './locales/de.json'
import en from './locales/en.json'

const dictionaries = { en, de }
export const LANGS = ['en', 'de']
const STORE = 'ks-locale'

function browserLang() {
  const list = (typeof navigator !== 'undefined' && (navigator.languages || [navigator.language])) || []
  for (const l of list) {
    const c = String(l || '').slice(0, 2).toLowerCase()
    if (dictionaries[c]) return c
  }
  return ''
}

const stored = typeof localStorage !== 'undefined' ? localStorage.getItem(STORE) : null
let locale = dictionaries[stored] ? stored : browserLang() || 'en'
let explicit = !!dictionaries[stored]

/** Server default (KS_DEFAULT_LANGUAGE) applies when nobody chose a language in this browser. */
export function applyServerDefault(lang) {
  if (!explicit && dictionaries[lang] && lang !== locale) locale = lang
}

/** The user's saved choice from /api/me: returns true when the page must be reloaded. */
export function applyUserChoice(lang) {
  if (!dictionaries[lang]) return false
  explicit = true
  if (typeof localStorage !== 'undefined') localStorage.setItem(STORE, lang)
  if (lang !== locale) { locale = lang; return true }
  return false
}

export function setLocale(lang) {
  if (!dictionaries[lang]) return
  if (typeof localStorage !== 'undefined') localStorage.setItem(STORE, lang)
  locale = lang
  explicit = true
}

export function t(key, params = {}) {
  let s = dictionaries[locale][key] ?? dictionaries.en[key] ?? key
  for (const [k, v] of Object.entries(params)) s = s.replaceAll(`{${k}}`, String(v))
  return s
}

export function getLocale() { return locale }
/** True when someone chose a language in this browser (login page, settings). */
export const isExplicit = () => explicit
export const intlLocale = () => (locale === 'de' ? 'de-DE' : 'en-GB')
