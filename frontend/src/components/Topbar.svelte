<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import SourceFilter from './SourceFilter.svelte'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app } from '../lib/state.svelte.js'
  import { go, route } from '../lib/router.svelte.js'
  import Icon from './Icon.svelte'
  import PersonFilter from './PersonFilter.svelte'
  import { MODES, setWorkMode } from '../lib/workmode.js'

  let { ontogglenav } = $props()
  let q = $state(route.page === 'folder' || route.page === 'search' ? route.params.q || '' : '')
  const dry = $derived(app.me?.dry_run)
  const wm = $derived(app.me?.work_mode || 'cleanup')

  function search(e) {
    e.preventDefault()
    if (q.trim().length >= 2) go('search', { q: q.trim() })     // content search, with a link to the file names
  }
  async function logout() {
    await api.post('/api/logout')
    app.authed = false
  }
</script>

<header class="topbar">
  <button class="icon-btn menu" onclick={ontogglenav} aria-label={t('top.menu')}><Icon name="menu" /></button>
  <form class="search" onsubmit={search}>
    <Icon name="search" size={18} />
    <input type="search" placeholder={t('top.search')} bind:value={q} data-testid="top-search" />
  </form>
  <div class="spacer"></div>
  <SourceFilter />
  <PersonFilter />
  <div class="wm" role="group" aria-label={t('workmode.label')} data-testid="workmode">
    {#each MODES as m}
      <button class="seg" class:on={wm === m} aria-pressed={wm === m} title={t('workmode.hint_' + m)}
        onclick={() => setWorkMode(m)} data-testid={`workmode-${m}`}>{t('workmode.' + m)}</button>
    {/each}
  </div>
  <a href="#/settings" class="mode" class:dry title={dry ? t('top.dryrun_hint') : ''}>
    <span class="dot"></span>{dry ? t('top.dryrun') : t('top.live')}
  </a>
  <button class="icon-btn" title={t('login.logout')} onclick={logout}><Icon name="logout" /></button>
</header>

<style>
  .topbar { height: var(--topbar); display: flex; align-items: center; gap: 12px; padding: 0 18px; border-bottom: 1px solid var(--border);
    background: rgba(22, 25, 27, .88); backdrop-filter: blur(10px); position: sticky; top: 0; z-index: 20; flex-shrink: 0; }
  .search { display: flex; align-items: center; gap: 8px; background: var(--surface); border: 1px solid var(--border); border-radius: 999px;
    padding: 0 14px; height: 40px; width: min(520px, 100%); color: var(--muted); }
  .search:focus-within { border-color: var(--accent); }
  .search input { border: none; background: transparent; box-shadow: none; flex: 1; padding: 0; height: 100%; }
  .search input:focus { box-shadow: none; }
  .mode { display: inline-flex; align-items: center; gap: 8px; font-size: .85rem; padding: 6px 12px; border-radius: 999px;
    background: var(--ks-anthrazit); color: var(--ks-text); white-space: nowrap; }
  .mode .dot { width: 8px; height: 8px; border-radius: 50%; background: currentColor; }
  .mode.dry { background: var(--amber-soft); color: var(--amber); }
  .mode:hover { text-decoration: none; filter: brightness(1.1); }
  .wm { display: inline-flex; border: 1px solid var(--border); border-radius: 999px; overflow: hidden; flex-shrink: 0; }
  .seg { background: none; border: 0; color: var(--text-2); font: inherit; font-size: .85rem; padding: 6px 12px; cursor: pointer; white-space: nowrap; }
  .seg.on { background: var(--surface-3); color: var(--text); font-weight: 600; }
  .seg:hover:not(.on) { background: var(--surface-2); }
  .menu { display: none; }
  @media (max-width: 960px) { .menu { display: inline-grid; } }
  @media (max-width: 760px) { .seg { font-size: .75rem; padding: 6px 8px; } }
  @media (max-width: 600px) { .mode { font-size: 0; padding: 8px; } .mode .dot { width: 10px; height: 10px; } }
</style>
