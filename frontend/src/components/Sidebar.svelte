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

  let { onnavigate } = $props()
  // The whole flow: first clean up, then sort in.
  const sections = [
    { title: 'nav.section_clean', items: [
      { id: 'overview', icon: 'overview' },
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
      { id: 'albums', icon: 'album' },
      { id: 'structure', icon: 'tree' },
      { id: 'library', icon: 'album' },
    ] },
    { title: 'nav.section_more', items: [
      { id: 'videos', icon: 'video' },
    ] },
  ]
  const tools = [
    { id: 'log', icon: 'log' },
    { id: 'settings', icon: 'settings' },
  ]
  const active = $derived(route.page === 'folder' ? 'folders' : route.page === 'person' ? 'people' : route.page)
  const job = $derived(app.job)
  let basket = $state(0)
  $effect(() => {
    app.dataVersion; app.binsVersion; route.page
    if (app.authed) api.get('/api/bins/counts').then((c) => (basket = c.remove + c.keep)).catch(() => {})
  })
  const running = $derived(job && ['running', 'paused', 'queued'].includes(job.status))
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
    <div class="sep"></div>
    {#each tools as it}{@render link(it)}{/each}
  </nav>
  {#snippet link(it)}
    <a href={`#/${it.id}`} class:active={active === it.id} onclick={onnavigate} data-testid={`nav-${it.id}`}>
      <Icon name={it.icon} />
      <span>{t('nav.' + it.id)}</span>
      {#if it.id === 'basket' && basket}<span class="count" data-testid="basket-count">{num(basket)}</span>{/if}
    </a>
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
  .count { margin-left: auto; font-size: .75rem; background: var(--surface-3); padding: 1px 8px; border-radius: 999px; color: var(--text); }
  .job { margin-top: 18px; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; display: flex; flex-direction: column; gap: 8px; color: var(--text); }
  .job:hover { text-decoration: none; border-color: var(--ks-muted); }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ks-text); box-shadow: 0 0 0 3px var(--accent-soft); animation: pulse 1.6s infinite; }
  .dot.paused { background: var(--ks-muted); box-shadow: none; animation: none; }
  @keyframes pulse { 50% { opacity: .45 } }
  .foot { margin-top: auto; padding: 16px 10px 4px; }
</style>
