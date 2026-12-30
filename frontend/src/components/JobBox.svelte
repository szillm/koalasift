<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Progress and pause / resume / cancel of the running job, if it is one of `kinds`.
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, toast } from '../lib/state.svelte.js'
  import { duration, num } from '../lib/format.js'
  import Icon from './Icon.svelte'

  let { kinds } = $props()
  const job = $derived(app.job && kinds.includes(app.job.kind) ? app.job : null)
  const active = $derived(job && ['queued', 'running', 'paused'].includes(job.status))
  const pct = $derived(job?.total ? Math.min(100, (job.done / job.total) * 100) : 0)
  async function control(action) {
    try { await api.post('/api/jobs/control', { action }) } catch (e) { toast(e.message, { kind: 'error' }) }
  }
</script>

{#if job}
  <div class="jobbox" data-testid="jobbox">
    <div class="row"><b>{t('scan.kind.' + job.kind)} · {t('scan.status.' + job.status)}</b><span class="spacer"></span>
      {#if job.errors}<span class="badge neutral">{t('scan.errors', { n: job.errors })}</span>{/if}</div>
    {#if job.phase && active}<div class="small muted">{job.phase}</div>{/if}
    {#if job.total && active}
      <div class="progress"><div style={`width:${pct}%`}></div></div>
      <div class="row small"><span>{num(job.done)} / {num(job.total)}</span><span class="spacer"></span>
        {#if job.eta_seconds && job.status === 'running'}<span class="muted">{t('scan.eta', { t: duration(job.eta_seconds) })}</span>{/if}</div>
    {/if}
    {#if job.message}<div class="small muted">{job.message}</div>{/if}
    {#if active}
      <div class="row">
        {#if job.status === 'paused'}
          <button class="btn primary small" onclick={() => control('resume')}><Icon name="play" size={16} />{t('scan.resume')}</button>
        {:else}
          <button class="btn small" onclick={() => control('pause')}><Icon name="pause" size={16} />{t('scan.pause')}</button>
        {/if}
        <button class="btn ghost small" onclick={() => control('cancel')}><Icon name="stop" size={16} />{t('scan.cancel')}</button>
      </div>
    {/if}
  </div>
{/if}

<style>
  .jobbox { background: var(--bg-2); border-radius: var(--radius-sm); padding: 12px; display: flex; flex-direction: column; gap: 8px; }
</style>
