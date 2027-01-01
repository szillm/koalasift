<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // "?" opens the keyboard shortcuts of the current page (plus the ones that work everywhere).
  import { t } from '../lib/i18n.js'
  import { app } from '../lib/state.svelte.js'
  import { route } from '../lib/router.svelte.js'

  const GRID = ['grid_select', 'grid_open']
  const PAGES = {
    review: ['review_keep', 'review_remove', 'review_next', 'review_prev', 'review_info', 'review_zoom', 'review_album', 'review_albumkey', 'review_similar', 'review_close'],
    swipe: ['swipe_right', 'swipe_left', 'swipe_up', 'swipe_info', 'swipe_undo'],
    dupes: ['dupes_pick', 'dupes_keep', 'dupes_remove', 'dupes_only', 'dupes_play', 'dupes_apply', 'dupes_basket', 'dupes_group'],
    basket: ['basket_keep', 'basket_remove'],
    albums: GRID, inbox: GRID, events: GRID, suggestions: [...GRID, 'sugg_not', 'unsure_answer', 'review_similar'],
    similar: GRID,
    map: ['map_box'],
    search: ['search_go', ...GRID],
  }
  const COMMON = ['media_photos', 'media_videos', 'media_all', 'help', 'close']
  const list = $derived(PAGES[route.page] || [])
  function key(e) { if (e.key === 'Escape') app.shortcuts = false }
</script>

<svelte:window onkeydown={key} />
<div class="ov" role="presentation" onclick={(e) => { if (e.target === e.currentTarget) app.shortcuts = false }}>
  <div class="card dlg" role="dialog" aria-modal="true" aria-label={t('keys.title')} data-testid="shortcuts">
    <h2>{t('keys.title')}</h2>
    {#if list.length}
      <h3>{t('keys.this_page')}</h3>
      <dl data-testid="shortcuts-page">{#each list as k}<dt>{t('keys.k_' + k)}</dt><dd>{t('keys.d_' + k)}</dd>{/each}</dl>
    {/if}
    <h3>{t('keys.everywhere')}</h3>
    <dl>{#each COMMON as k}<dt>{t('keys.k_' + k)}</dt><dd>{t('keys.d_' + k)}</dd>{/each}</dl>
    <button class="btn" onclick={() => (app.shortcuts = false)} data-testid="shortcuts-close">{t('common.close')}</button>
  </div>
</div>

<style>
  .ov { position: fixed; inset: 0; z-index: 290; background: rgba(0, 0, 0, .5); display: grid; place-items: center; }
  .dlg { width: min(520px, 94vw); max-height: 86vh; overflow: auto; padding: 18px; }
  dl { display: grid; grid-template-columns: 140px 1fr; gap: 6px 12px; margin: 6px 0 12px; }
  dt { font-family: monospace; background: var(--surface-2); border-radius: 6px; padding: 1px 8px; justify-self: start; }
</style>
