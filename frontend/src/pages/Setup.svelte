<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import SourceLink from '../components/SourceLink.svelte'
  // First-run setup: shown only while the server reports that no user exists.
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import LangSwitch from '../components/LangSwitch.svelte'
  let { ondone, minLength = 10 } = $props()
  let username = $state('')
  let password = $state('')
  let password2 = $state('')
  let error = $state('')
  let busy = $state(false)

  const tooShort = $derived(password.length > 0 && password.length < minLength)
  const mismatch = $derived(password2.length > 0 && password !== password2)
  const valid = $derived(username.trim().length >= 3 && password.length >= minLength && password === password2)

  async function submit(e) {
    e.preventDefault()
    if (!valid) return
    busy = true
    error = ''
    try {
      await api.post('/api/setup', { username, password, password2 })
      ondone()
    } catch (err) {
      error = err.message
    }
    busy = false
  }
</script>

<div class="wrap">
  <form class="card" onsubmit={submit} data-testid="setup">
    <div class="langrow"><LangSwitch compact /></div>
    <div class="brand"><img src="/brand/koala.svg" alt="" width="112" height="112" /><h1 class="wordmark"><b>Koala</b><span>Sift</span></h1></div>
    <div class="intro">
      <h2>{t('setup.title')}</h2>
      <p class="muted small">{t('setup.intro')}</p>
    </div>
    <label>{t('login.user')}<input type="text" bind:value={username} autocomplete="username" minlength="3" maxlength="64" required /></label>
    <label>{t('login.password')}
      <input type="password" bind:value={password} autocomplete="new-password" required />
      <span class="hint" class:warn={tooShort}>{t('setup.min_length', { n: minLength })}</span>
    </label>
    <label>{t('setup.repeat')}
      <input type="password" bind:value={password2} autocomplete="new-password" required />
      {#if mismatch}<span class="hint warn">{t('setup.mismatch')}</span>{/if}
    </label>
    {#if error}<div class="err">{error}</div>{/if}
    <button class="btn primary big" disabled={busy || !valid}>{t('setup.submit')}</button>
  </form>
  <div class="srcfoot small muted">KoalaSift · AGPL-3.0 · <SourceLink /></div>
</div>

<style>
  .wrap { min-height: 100vh; display: grid; place-items: center; padding: 20px;
    background: radial-gradient(ellipse at top, var(--ks-surface) 0%, var(--bg) 60%); }
  form { width: min(400px, 100%); display: flex; flex-direction: column; gap: 16px; padding: 30px; }
  .brand { display: flex; flex-direction: column; align-items: center; gap: 12px; margin-bottom: 2px; }
  .brand h1 { font-size: 2rem; margin: 0; }
  .intro { text-align: center; }
  .intro h2 { margin: 0 0 6px; font-size: 1.1rem; }
  .intro p { margin: 0; line-height: 1.5; }
  .srcfoot { text-align: center; margin-top: 12px; }
  .langrow { display: flex; justify-content: flex-end; margin: -14px -14px -8px 0; }
  label { display: flex; flex-direction: column; gap: 6px; }
  .hint { font-size: .8rem; color: var(--muted); }
  .hint.warn { color: var(--text); font-weight: 500; }
  .err { color: var(--text); background: var(--ks-anthrazit); border-radius: var(--radius-sm); padding: 8px 12px; font-size: .9rem; }
</style>
