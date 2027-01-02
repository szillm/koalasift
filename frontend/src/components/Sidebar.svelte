<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import SourceLink from './SourceLink.svelte'
  import { t } from '../lib/i18n.js'
  import { route } from '../lib/router.svelte.js'
  import { app } from '../lib/state.svelte.js'
  import Icon from './Icon.svelte'
  import { num } from '../lib/format.js'
  import { api } from '../lib/api.js'
  import { pageOff } from '../lib/analysis.js'
  import AnalysisOff from './AnalysisOff.svelte'

  let { onnavigate } = $props()
  // The whole flow: first clean up, then sort in.
  const sections = [
    { title: 'nav.section_clean', items: [
      { id: 'overview', icon: 'overview' },
      { id: 'inbox', icon: 'inbox' },
      { id: 'folders', icon: 'folder' },
      { id: 'broken', icon: 'broken' },
      { id: 'dupes', icon: 'dupes' },
      { id: 'people', icon: 'people' },
      { id: 'suggestions', icon: 'suggestions' },
      { id: 'review', icon: 'review' },
      { id: 'basket', icon: 'basket' },
      { id: 'reviewed', icon: 'check' },
      { id: 'kept', icon: 'shield' },
      { id: 'cleanup', icon: 'cleanup' },
    ] },
    { title: 'nav.section_sort', items: [
      { id: 'events', icon: 'calendar' },
      { id: 'map', icon: 'map' },
      { id: 'albums', icon: 'album' },
      { id: 'structure', icon: 'tree' },
      { id: 'library', icon: 'album' },
    ] },
  ]
  const tools = [
    { id: 'dates', icon: 'clock' },
    { id: 'stats', icon: 'bars' },
    { id: 'diagnose', icon: 'pulse' },
    { id: 'log', icon: 'log' },
    { id: 'settings', icon: 'settings' },
    { id: 'help', icon: 'help' },
  ]
  const active = $derived(route.page === 'folder' ? 'folders' : route.page === 'person' ? 'people' : route.page)
  const job = $derived(app.job)
  let basket = $state(0)
  $effect(() => {
    app.dataVersion; app.binsVersion; route.page
    if (app.authed) api.get('/api/bins/counts').then((c) => (basket = c.remove + c.keep)).catch(() => {})
  })
  const running = $derived(job && ['running', 'paused', 'queued'].includes(job.status))
  // inbox counter "X neu" and the notice about a new version (at most one check a day, server side)
  let inboxN = $state(0)
  let update = $state(null)
  $effect(() => {
    app.dataVersion; app.binsVersion; route.page
    if (app.authed) api.get('/api/inbox/count').then((r) => (inboxN = r.n)).catch(() => {})
  })
  $effect(() => { if (app.authed && app.me?.update_check === 'on') api.get('/api/updates').then((r) => (update = r)).catch(() => {}) })
  // planned areas ("Coming soon"), hidden with the setting show_soon
  const soon = [{ id: 'immich', icon: 'cloud' }, { id: 'icloud', icon: 'cloud' }]
  let offPop = $state(null)       // entry whose analysis is off: hint with the way to the settings
</script>

<aside class="sidebar">
  <a class="brand" href="#/overview" onclick={onnavigate}>
    <img src="/brand/koala.svg" alt="" width="42" height="42" data-testid="sidebar-logo" />
    <span class="wordmark"><b>Koala</b><span>Sift</span></span>
  </a>
  <nav data-testid="nav">
    {#each sections as sec}
      <div class="sec" data-testid="nav-section"><span>{t(sec.title)}</span></div>
      {#each sec.items as it}{@render link(it)}{/each}
    {/each}
    {#if app.me?.show_soon !== false}
      <div class="soonhead" data-testid="nav-soon"><span>{t('nav.soon')}</span></div>
      {#each soon as it}
        <span class="soonitem" title={t('soon.' + it.id + '_hint')} data-testid={`nav-soon-${it.id}`}><Icon name={it.icon} /><span>{t('soon.' + it.id)}</span></span>
      {/each}
    {/if}
    <div class="sep"></div>
    {#each tools as it}{@render link(it)}{/each}
  </nav>
  {#if update?.newer}
    <a class="update" href={update.notes || '#/settings'} target={update.notes ? '_blank' : undefined} rel="noopener" data-testid="update-hint"
      title={t('updates.how', { cmd: update.command })}>{t('updates.available', { v: update.latest })}</a>
  {/if}
  {#snippet link(it)}
    {@const off = pageOff(it.id)}
    {#if off}
      <div class="offwrap">
        <button type="button" class="navoff" aria-disabled="true" title={t('analysis.off', { name: t('analysis.name.' + off) })}
          onclick={() => (offPop = offPop === it.id ? null : it.id)} data-testid={`nav-${it.id}`} data-off="1">
          <Icon name={it.icon} /><span>{t('nav.' + it.id)}</span></button>
        {#if offPop === it.id}<AnalysisOff id={off} inline onclose={() => { offPop = null; onnavigate?.() }} />{/if}
      </div>
    {:else}
    <a href={`#/${it.id}`} class:active={active === it.id} onclick={onnavigate} data-testid={`nav-${it.id}`}>
      <Icon name={it.icon} />
      <span>{t('nav.' + it.id)}</span>
      {#if it.id === 'basket' && basket}<span class="count" data-testid="basket-count">{num(basket)}</span>{/if}
      {#if it.id === 'inbox' && inboxN}<span class="count new" data-testid="inbox-count">{t('inbox.n_new', { n: num(inboxN) })}</span>{/if}
    </a>
    {/if}
  {/snippet}
  {#if running}
    <a class="job" href={['faces', 'models'].includes(job.kind) ? '#/people' : ['classify', 'clipmodels'].includes(job.kind) ? '#/suggestions' : ['events', 'geonames'].includes(job.kind) ? '#/events' : '#/folders'} onclick={onnavigate}>
      <div class="row small"><span class="dot" class:paused={job.status !== 'running'}></span>
        {t('scan.kind.' + job.kind)} · {t('scan.status.' + job.status)}</div>
      {#if job.total}
        <div class="progress"><div style={`width:${Math.min(100, (job.done / job.total) * 100)}%`}></div></div>
        <div class="small muted">{num(job.done)} / {num(job.total)}</div>
      {:else}
        <div class="small muted">{job.phase || ''}</div>
      {/if}
    </a>
  {/if}
  <div class="foot small muted">{t('nav.version', { v: app.me?.version ?? '' })} · <SourceLink /></div>
</aside>

<style>
  .sidebar { background: var(--bg-2); border-right: 1px solid var(--border); display: flex; flex-direction: column; width: var(--sidebar);
    padding: 14px 12px; overflow-y: auto; }
  .brand { display: flex; align-items: center; gap: 10px; padding: 6px 10px 18px; color: var(--text); }
  .brand:hover { text-decoration: none; }
  nav { display: flex; flex-direction: column; gap: 2px; }
  nav a { display: flex; align-items: center; gap: 14px; padding: 10px 14px; border-radius: 0 999px 999px 0; margin-left: -12px; padding-left: 26px;
    color: var(--text-2); font-size: 0.95rem; transition: background .15s, color .15s; }
  nav a:hover { background: var(--surface); color: var(--text); text-decoration: none; }
  nav a.active { background: var(--ks-surface); color: var(--text); font-weight: 600; box-shadow: inset 3px 0 0 var(--ks-anthrazit); }
  .sec { display: flex; align-items: center; gap: 8px; margin: 14px 0 4px; padding: 0 2px 0 14px; font-size: .72rem; font-weight: 600;
    letter-spacing: .06em; text-transform: uppercase; color: var(--muted); }
  .sec:first-child { margin-top: 0; }
  .sep { height: 1px; background: var(--border); margin: 12px 0 8px 14px; }
  .soonhead { margin: 14px 0 4px; padding: 0 2px 0 14px; font-size: .72rem; font-weight: 600; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); }
  .offwrap { position: relative; }
  .navoff { display: flex; align-items: center; gap: 14px; width: calc(100% + 12px); padding: 10px 14px 10px 26px; margin-left: -12px;
    background: none; border: 0; font: inherit; color: var(--muted); opacity: .55; cursor: not-allowed; text-align: left; }
  .offwrap :global(.pop) { left: 0; right: 8px; top: 100%; width: auto; }
  .soonitem { display: flex; align-items: center; gap: 14px; padding: 7px 14px 7px 26px; margin-left: -12px; color: var(--muted); opacity: .6; cursor: default; font-size: .92rem; }
  .update { display: block; margin: 8px 12px; padding: 6px 10px; border-radius: 8px; font-size: .8rem; background: var(--surface); color: var(--text); }
  .count.new { background: var(--ks-accent, #2a7); color: #fff; }
  .count { margin-left: auto; font-size: .75rem; background: var(--surface-3); padding: 1px 8px; border-radius: 999px; color: var(--text); }
  .job { margin-top: 18px; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; display: flex; flex-direction: column; gap: 8px; color: var(--text); }
  .job:hover { text-decoration: none; border-color: var(--ks-muted); }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ks-text); box-shadow: 0 0 0 3px var(--accent-soft); animation: pulse 1.6s infinite; }
  .dot.paused { background: var(--ks-muted); box-shadow: none; animation: none; }
  @keyframes pulse { 50% { opacity: .45 } }
  .foot { margin-top: auto; padding: 16px 10px 4px; }
</style>
