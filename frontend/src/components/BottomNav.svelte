<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Phone layout: the main areas at the bottom of the screen, the rest in the menu.
  import { t } from '../lib/i18n.js'
  import { route } from '../lib/router.svelte.js'
  import Icon from './Icon.svelte'
  let { onmenu } = $props()
  const items = [
    { id: 'swipe', label: 'nav.m_review', icon: 'review', also: ['review'] },
    { id: 'cleanup', label: 'nav.cleanup', icon: 'cleanup', also: ['suggestions', 'dupes', 'broken', 'basket'] },
    { id: 'albums', label: 'nav.albums', icon: 'album', also: [] },
    { id: 'inbox', label: 'nav.inbox', icon: 'inbox', also: [] },
  ]
  const active = $derived(items.find((i) => i.id === route.page || i.also.includes(route.page))?.id)
</script>

<nav class="bnav" data-testid="bottom-nav" aria-label={t('nav.main')}>
  {#each items as it}
    <a href={`#/${it.id}`} class:active={active === it.id} data-testid={`bnav-${it.id}`}><Icon name={it.icon} size={22} /><span>{t(it.label)}</span></a>
  {/each}
  <button onclick={onmenu} data-testid="bnav-menu"><Icon name="menu" size={22} /><span>{t('nav.more')}</span></button>
</nav>

<style>
  .bnav { position: fixed; left: 0; right: 0; bottom: 0; z-index: 45; display: grid; grid-template-columns: repeat(5, 1fr);
    background: rgba(22, 25, 27, .96); border-top: 1px solid var(--border); padding-bottom: env(safe-area-inset-bottom); }
  .bnav a, .bnav button { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 2px; min-height: 56px;
    color: var(--text-2); font-size: .72rem; background: none; border: 0; font-family: inherit; cursor: pointer; text-decoration: none; }
  .bnav a.active { color: var(--text); font-weight: 600; }
  .bnav a.active :global(svg) { color: var(--accent); }
</style>
