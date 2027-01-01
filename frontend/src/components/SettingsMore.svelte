<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Settings: MQTT status for Home Assistant (optional) and "Reset index" with the choice of
  // what to keep (a backup is written first).
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, toast } from '../lib/state.svelte.js'
  import { num, tsToDateTime } from '../lib/format.js'

  let mq = $state(null)
  let mqPass = $state('')
  let testRes = $state(null)
  let rs = $state(null)
  let keep = $state({ decisions: true, albums: true, persons: true })
  let word = $state('')
  let resetOpen = $state(false)
  $effect(() => {
    api.get('/api/mqtt').then((r) => (mq = r)).catch(() => {})
  })
  function body() {
    const b = { on: mq.on, host: mq.host, port: Number(mq.port) || 1883, tls: mq.tls, prefix: mq.prefix, discovery: mq.discovery, user: mq.user }
    if (mqPass) b.password = mqPass
    return b
  }
  async function saveMq() {
    try { mq = { ...mq, ...(await api.put('/api/mqtt', body())) }; mqPass = ''; toast(t('settings.saved'), { kind: 'success' }) } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function testMq() {
    testRes = null
    try { await api.post('/api/mqtt/test', body()); testRes = { ok: true } } catch (e) { testRes = { ok: false, msg: e.message } }
  }
  async function openReset() {
    rs = await api.get('/api/index/reset')
    word = ''
    resetOpen = true
  }
  async function doReset() {
    try {
      const r = await api.post('/api/index/reset', { keep: Object.keys(keep).filter((k) => keep[k]), confirm: word })
      toast(t('reset.done', { name: r.backup }), { kind: 'success' })
      resetOpen = false
      app.dataVersion++
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
</script>

{#if mq}
  <section class="card settings-section" data-testid="settings-mqtt">
    <h2>{t('mqtt.title')}</h2>
    <div class="small muted">{t('mqtt.hint')}</div>
    <label class="row chk"><input type="checkbox" bind:checked={mq.on} data-testid="mqtt-on" />{t('mqtt.on')}</label>
    <div class="grid2">
      <label class="field">{t('mqtt.host')}<input bind:value={mq.host} placeholder="192.168.1.10" data-testid="mqtt-host" /></label>
      <label class="field">{t('mqtt.port')}<input type="number" bind:value={mq.port} data-testid="mqtt-port" /></label>
      <label class="field">{t('mqtt.user')}<input bind:value={mq.user} autocomplete="off" data-testid="mqtt-user" /></label>
      <label class="field">{t('mqtt.password')}<input type="password" bind:value={mqPass} autocomplete="new-password"
        placeholder={mq.has_password ? t('backup.password_kept') : ''} data-testid="mqtt-password" /></label>
      <label class="field">{t('mqtt.prefix')}<input bind:value={mq.prefix} data-testid="mqtt-prefix" /></label>
    </div>
    <label class="row chk"><input type="checkbox" bind:checked={mq.tls} data-testid="mqtt-tls" />{t('mqtt.tls')}</label>
    <label class="row chk"><input type="checkbox" bind:checked={mq.discovery} data-testid="mqtt-discovery" />{t('mqtt.discovery')}</label>
    <div class="row">
      <button class="btn" onclick={saveMq} data-testid="mqtt-save">{t('common.save')}</button>
      <button class="btn" onclick={testMq} data-testid="mqtt-test">{t('mqtt.test')}</button>
    </div>
    {#if testRes}<div class="small" class:ok={testRes.ok} class:bad={!testRes.ok} data-testid={testRes.ok ? 'mqtt-test-ok' : 'mqtt-test-fail'}>{testRes.ok ? t('mqtt.test_ok') : testRes.msg}</div>{/if}
    {#if mq.last_ok}<div class="small muted" data-testid="mqtt-last">{t('mqtt.last_ok', { at: tsToDateTime(mq.last_ok) })}</div>{/if}
    {#if mq.last_error}<div class="small bad">{t('mqtt.last_error', { e: mq.last_error })}</div>{/if}
    <div class="small muted">{t('mqtt.privacy')}</div>
  </section>
{/if}

<section class="card settings-section" data-testid="settings-indexreset">
  <h2>{t('reset.title')}</h2>
  <div class="small muted">{t('reset.hint')}</div>
  {#if !resetOpen}
    <div class="row"><button class="btn danger" onclick={openReset} data-testid="reset-open">{t('reset.open')}</button></div>
  {:else if rs}
    <div class="small">{t('reset.now', { files: num(rs.files), d: num(rs.decisions), a: num(rs.albums), p: num(rs.persons) })}</div>
    <div class="small"><b>{t('reset.keep')}</b></div>
    {#each rs.keep as k}
      <label class="row chk"><input type="checkbox" bind:checked={keep[k]} data-testid={`reset-keep-${k}`} />{t('reset.keep_' + k)}</label>
    {/each}
    <div class="small warn" data-testid="reset-lost">{t('reset.lost')}{#each rs.keep.filter((k) => !keep[k]) as k}, {t('reset.keep_' + k)}{/each}</div>
    <div class="small muted">{t('reset.always')}</div>
    <label class="field">{t('reset.type', { word: rs.word })}<input bind:value={word} data-testid="reset-word" /></label>
    <div class="row">
      <button class="btn danger" onclick={doReset} disabled={word.trim().toLowerCase() !== rs.word.toLowerCase()} data-testid="reset-go">{t('reset.go')}</button>
      <button class="btn" onclick={() => (resetOpen = false)}>{t('common.cancel')}</button>
    </div>
  {/if}
</section>

<style>
  .chk { gap: 8px; align-items: center; }
  .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 8px 14px; }
  .ok { color: var(--green, #3fa37b); }
  .bad, .warn { color: var(--amber, #e9a23b); }
  @media (max-width: 700px) { .grid2 { grid-template-columns: 1fr; } }
</style>
