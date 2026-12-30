// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
import { mount } from 'svelte'
// Inter (SIL Open Font License), bundled locally - no external font requests
import '@fontsource/inter/300.css'
import '@fontsource/inter/400.css'
import '@fontsource/inter/500.css'
import '@fontsource/inter/700.css'
import './app.css'
import App from './App.svelte'
import { applyServerDefault, getLocale } from './lib/i18n.js'
import { app } from './lib/state.svelte.js'

// the server may preset a language (KS_DEFAULT_LANGUAGE) for browsers without a choice
async function start() {
  try {
    const h = await fetch('/api/health', { credentials: 'same-origin' }).then((r) => r.json())
    applyServerDefault(h.default_language)
    if (h.source_url) app.sourceUrl = h.source_url
  } catch { /* offline: browser language */ }
  document.documentElement.lang = getLocale()
  mount(App, { target: document.getElementById('app') })
}
start()
