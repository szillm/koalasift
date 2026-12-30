<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Language switch EN / DE: on the login and setup page (stored in the browser) and in the
  // settings (stored for the user). The page reloads so everything is shown in the new language.
  import { LANGS, getLocale, setLocale, t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app } from '../lib/state.svelte.js'

  let { compact = false } = $props()
  const current = getLocale()

  async function choose(lang) {
    if (lang === current) return
    setLocale(lang)
    if (app.authed) {
      try { await api.put('/api/prefs', { language: lang }) } catch { /* reload anyway */ }
    }
    location.reload()
  }
</script>

<div class="langs" class:compact role="group" aria-label={t('lang.label')} data-testid="lang-switch">
  {#each LANGS as l}
    <button type="button" class="lang" class:on={l === current} aria-pressed={l === current}
      data-testid={`lang-${l}`} onclick={() => choose(l)} title={t(`lang.${l}`)}>{l.toUpperCase()}</button>
  {/each}
</div>

<style>
  .langs { display: inline-flex; border: 1px solid var(--border); border-radius: 999px; overflow: hidden; }
  .lang { background: transparent; border: 0; color: var(--text-2); padding: 5px 12px; font: inherit; font-size: .82rem; cursor: pointer; }
  .lang.on { background: var(--surface-3); color: var(--text); font-weight: 600; }
  .lang:hover:not(.on) { background: var(--surface-2); }
  .compact .lang { padding: 3px 9px; }
</style>
