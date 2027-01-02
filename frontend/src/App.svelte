<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import { onMount } from 'svelte'
  import { api } from './lib/api.js'
  import { app } from './lib/state.svelte.js'
  import { route } from './lib/router.svelte.js'
  import Sidebar from './components/Sidebar.svelte'
  import Topbar from './components/Topbar.svelte'
  import Toasts from './components/Toasts.svelte'
  import { applyUserChoice, getLocale, isExplicit, t } from './lib/i18n.js'
  import Icon from './components/Icon.svelte'
  import Dialogs from './components/Dialogs.svelte'
  import Login from './pages/Login.svelte'
  import Setup from './pages/Setup.svelte'
  import Overview from './pages/Overview.svelte'
  import Folders from './pages/Folders.svelte'
  import FolderView from './pages/FolderView.svelte'
  import Broken from './pages/Broken.svelte'
  import Dupes from './pages/Dupes.svelte'
  import Cleanup from './pages/Cleanup.svelte'
  import Log from './pages/Log.svelte'
  import Settings from './pages/Settings.svelte'
  import Events from './pages/Events.svelte'
  import Albums from './pages/Albums.svelte'
  import Structure from './pages/Structure.svelte'
  import People from './pages/People.svelte'
  import Person from './pages/Person.svelte'
  import Suggestions from './pages/Suggestions.svelte'
  import Review from './pages/Review.svelte'
  import Basket from './pages/Basket.svelte'
  import Kept from './pages/Kept.svelte'
  import Reviewed from './pages/Reviewed.svelte'
  import Library from './pages/Library.svelte'
  import Inbox from './pages/Inbox.svelte'
  import Stats from './pages/Stats.svelte'
  import Dates from './pages/Dates.svelte'
  import Swipe from './pages/Swipe.svelte'
  import Search from './pages/Search.svelte'
  import MapPage from './pages/Map.svelte'
  import Diagnose from './pages/Diagnose.svelte'
  import Help from './pages/Help.svelte'
  import Similar from './pages/Similar.svelte'
  import Tour from './components/Tour.svelte'
  import Shortcuts from './components/Shortcuts.svelte'
  import { preferSwipe } from './lib/mobile.js'
  import { go } from './lib/router.svelte.js'
  import Wizard from './components/Wizard.svelte'
  import BottomNav from './components/BottomNav.svelte'
  import AnalysisOff from './components/AnalysisOff.svelte'
  import { pageOff } from './lib/analysis.js'
  import { view, isPhoneView } from './lib/viewmode.svelte.js'

  const pages = {
    overview: Overview, folders: Folders, folder: FolderView, broken: Broken, dupes: Dupes,
    cleanup: Cleanup, log: Log, settings: Settings,
    people: People, person: Person, suggestions: Suggestions, review: Review, basket: Basket, kept: Kept, reviewed: Reviewed,
    events: Events, albums: Albums, structure: Structure, library: Library, inbox: Inbox, stats: Stats, dates: Dates, swipe: Swipe,
    search: Search, map: MapPage, diagnose: Diagnose, help: Help, similar: Similar,
  }
  const Page = $derived(pages[route.page] || Overview)
  // setup assistant: after the first login, as long as there is no source and it was not skipped
  // the wizard opens on a fresh instance (not done, no source yet) and stays open until it is
  // finished - adding the source in step 2 must not close it
  let showWizard = $state(false)
  $effect(() => {
    if (app.me && !app.me.wizard_done && !(app.me.libraries || []).length) showWizard = true
  })
  let navOpen = $state(false)
  const phone = $derived(view.width > 0 && view.mode && isPhoneView())
  let contentEl = $state()
  // narrow screens: grids of rows become cards; each cell gets the column title as its label.
  // They appear after their data loads, so they are labelled again (debounced) whenever the page changes.
  function tableLabels() {
    for (const tb of document.querySelectorAll('.content table')) {
      const heads = [...tb.querySelectorAll('thead th')].map((th) => th.textContent.trim())
      if (!heads.length) continue
      for (const tr of tb.querySelectorAll('tbody tr')) [...tr.children].forEach((td, i) => { if (heads[i] && td.dataset.label !== heads[i]) td.dataset.label = heads[i] })
    }
  }
  $effect(() => {
    if (!phone || !contentEl) return
    let tm = null
    const mo = new MutationObserver(() => { clearTimeout(tm); tm = setTimeout(tableLabels, 150) })
    mo.observe(contentEl, { childList: true, subtree: true })
    tableLabels()
    return () => { mo.disconnect(); clearTimeout(tm) }
  })

  let setup = $state(null)   // { needed, min_password } while not logged in
  async function loadMe() {
    try {
      app.me = await api.get('/api/me')
      // the saved language of the user wins; a choice made on the login page is saved for the user
      if (app.me.language) {
        if (applyUserChoice(app.me.language)) { location.reload(); return }
      } else if (isExplicit()) {
        api.put('/api/prefs', { language: getLocale() }).catch(() => {})
      }
      app.authed = true
      setup = null
    } catch (e) {
      setup = await api.get('/api/setup').catch(() => null)
      app.authed = false
    }
  }

  async function pollJob() {
    if (!app.authed) return
    try {
      const r = await api.get('/api/jobs/current')
      const prev = app.job
      app.job = r.job
      if (prev && r.job && prev.id === r.job.id && prev.status !== r.job.status && ['done', 'cancelled'].includes(r.job.status)) {
        app.dataVersion++
      }
    } catch (e) { /* ignore */ }
  }

  // phones start in the swipe view (once per visit, only from the start page; the choice of the
  // normal view is remembered per browser)
  const startPage = !location.hash || location.hash === '#/' || location.hash.startsWith('#/overview')
  let swipeChecked = false
  $effect(() => {
    if (app.authed && !swipeChecked) {
      swipeChecked = true
      const wizard = !app.me?.wizard_done && !(app.me?.libraries || []).length
      if (startPage && preferSwipe() && !wizard) go('swipe')
    }
  })

  // first-start tour (once, not on phones and not while the setup assistant is open)
  let tourChecked = false
  $effect(() => {
    if (app.authed && app.me && !tourChecked && !showWizard) {
      tourChecked = true
      if (!app.me.tour_done && !preferSwipe() && route.page !== 'swipe') app.tour = true
    }
  })
  // "?" = keyboard shortcuts of this page (not while typing)
  function helpKey(e) {
    if (e.key !== '?' || e.ctrlKey || e.metaKey || e.altKey) return
    if (/INPUT|TEXTAREA|SELECT/.test(e.target.tagName) || e.target.isContentEditable) return
    if (!app.authed) return
    e.preventDefault()
    app.shortcuts = !app.shortcuts
  }

  onMount(() => {
    loadMe()
    let timer
    const tick = async () => {
      await pollJob()
      const active = app.job && ['queued', 'running', 'paused'].includes(app.job.status)
      timer = setTimeout(tick, active ? 1500 : 6000)
    }
    tick()
    return () => clearTimeout(timer)
  })

  $effect(() => {
    route.page
    navOpen = false
    app.toTop = false
  })
</script>

{#if app.authed === false && setup?.needed}
  <Setup ondone={loadMe} minLength={setup.min_password} />
{:else if app.authed === false}
  <Login onlogin={loadMe} />
{:else if app.authed}
  <div class="shell" class:nav-open={navOpen} class:phone>
    <Sidebar onnavigate={() => (navOpen = false)} />
    <div class="backdrop" onclick={() => (navOpen = false)} role="presentation"></div>
    <div class="main">
      <Topbar ontogglenav={() => (navOpen = !navOpen)} />
      <div class="content" bind:this={contentEl} onscroll={() => (app.toTop = contentEl.scrollTop > 700)} data-testid="content">
        {#if showWizard}
          <Wizard ondone={() => (showWizard = false)} />
        {:else}
          {#key route.page}
            {@const off = pageOff(route.page)}
            {#if off}
              <div class="page"><div class="page-head"><h1>{t('nav.' + (route.page === 'person' ? 'people' : route.page))}</h1></div>
                <AnalysisOff id={off} /></div>
            {:else}
              <Page />
            {/if}
          {/key}
        {/if}
      </div>
      {#if phone}<BottomNav onmenu={() => (navOpen = !navOpen)} />{/if}
      {#if app.toTop}
        <button class="totop fade-in" onclick={() => contentEl.scrollTo({ top: 0, behavior: 'smooth' })} title={t('common.to_top')}
          aria-label={t('common.to_top')} data-testid="to-top"><Icon name="chevron" size={20} /></button>
      {/if}
    </div>
  </div>
{/if}
<svelte:window onkeydown={helpKey} />
{#if app.authed && app.tour}<Tour />{/if}
{#if app.authed && app.shortcuts}<Shortcuts />{/if}
<Toasts />
<Dialogs />

<style>
  /* only the content area scrolls; the sidebar stays (own scrolling only if it is taller than the window) */
  .shell { display: grid; grid-template-columns: var(--sidebar) 1fr; grid-template-rows: minmax(0, 1fr); height: 100vh; height: 100dvh; overflow: hidden; }
  .shell :global(aside.sidebar) { min-height: 0; height: 100%; }
  .main { display: flex; flex-direction: column; min-width: 0; min-height: 0; height: 100%; }
  .content { flex: 1; min-height: 0; overflow-y: scroll; overflow-x: hidden; position: relative;
    scrollbar-width: auto; scrollbar-color: var(--ks-muted, #8a8f94) var(--bg-2); }
  .content::-webkit-scrollbar { width: 12px; }
  .content::-webkit-scrollbar-track { background: var(--bg-2); }
  .content::-webkit-scrollbar-thumb { background: var(--ks-muted, #8a8f94); border-radius: 8px; border: 3px solid var(--bg-2); }
  .content::-webkit-scrollbar-thumb:hover { background: var(--text-2); }
  .backdrop { display: none; }
  /* "Back to top": lower right; the toasts move up above it while it is shown */
  .totop { position: fixed; right: 22px; bottom: 18px; z-index: 40; width: 44px; height: 44px; border-radius: 50%; border: 1px solid var(--border);
    background: var(--surface-2); color: var(--text); display: grid; place-items: center; cursor: pointer; box-shadow: var(--shadow); }
  .totop :global(svg) { transform: rotate(-90deg); }
  .totop:hover { background: var(--surface-3); }
  .shell.phone .content { padding-bottom: calc(64px + env(safe-area-inset-bottom)); }
  .shell.phone .totop { bottom: calc(74px + env(safe-area-inset-bottom)); }
  :global(html.ks-phone) .shell { grid-template-columns: 1fr; }
  :global(html.ks-phone) .shell :global(aside.sidebar) { position: fixed; z-index: 60; left: 0; top: 0; bottom: 0;
    transform: translateX(-100%); transition: transform .2s ease; box-shadow: var(--shadow); }
  :global(html.ks-phone) .shell.nav-open :global(aside.sidebar) { transform: none; }
  :global(html.ks-phone) .shell.nav-open .backdrop { display: block; position: fixed; inset: 0; background: rgba(0,0,0,.5); z-index: 50; }
  @media (max-width: 960px) {
    .shell { grid-template-columns: 1fr; }
    .shell :global(aside.sidebar) { position: fixed; z-index: 60; left: 0; top: 0; bottom: 0; transform: translateX(-100%);
      transition: transform .2s ease; box-shadow: var(--shadow); }
    .shell.nav-open :global(aside.sidebar) { transform: none; }
    .shell.nav-open .backdrop { display: block; position: fixed; inset: 0; background: rgba(0,0,0,.5); z-index: 50; }
  }
</style>
