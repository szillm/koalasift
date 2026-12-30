<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import SourceLink from '../components/SourceLink.svelte'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import LangSwitch from '../components/LangSwitch.svelte'
  let { onlogin } = $props()
  let username = $state('')
  let password = $state('')
  let error = $state('')
  let busy = $state(false)

  async function submit(e) {
    e.preventDefault()
    busy = true
    error = ''
    try {
      await api.post('/api/login', { username, password })
      onlogin()
    } catch (err) {
      error = err.message
      if (err.status === 409) onlogin()   // no user yet: App switches to the setup page
    }
    busy = false
  }
</script>

<div class="wrap">
  <form class="card" onsubmit={submit}>
    <div class="langrow"><LangSwitch compact /></div>
    <div class="brand"><img src="/brand/koala.svg" alt="" width="112" height="112" /><h1 class="wordmark"><b>Koala</b><span>Sift</span></h1></div>
    <label>{t('login.user')}<input type="text" bind:value={username} autocomplete="username" required /></label>
    <label>{t('login.password')}<input type="password" bind:value={password} autocomplete="current-password" required /></label>
    {#if error}<div class="err">{error}</div>{/if}
    <button class="btn primary big" disabled={busy}>{t('login.submit')}</button>
  </form>
  <div class="srcfoot small muted">KoalaSift · AGPL-3.0 · <SourceLink /></div>
</div>

<style>
  .wrap { min-height: 100vh; display: grid; place-items: center; padding: 20px;
    background: radial-gradient(ellipse at top, var(--ks-surface) 0%, var(--bg) 60%); }
  form { width: min(380px, 100%); display: flex; flex-direction: column; gap: 16px; padding: 30px; }
  .brand { display: flex; flex-direction: column; align-items: center; gap: 12px; justify-content: center; margin-bottom: 6px; }
  .brand h1 { font-size: 2rem; margin: 0; }
  .srcfoot { text-align: center; margin-top: 12px; }
  .langrow { display: flex; justify-content: flex-end; margin: -14px -14px -8px 0; }
  label { display: flex; flex-direction: column; gap: 6px; }
  .err { color: var(--text); background: var(--ks-anthrazit); border-radius: var(--radius-sm); padding: 8px 12px; font-size: .9rem; }
</style>
