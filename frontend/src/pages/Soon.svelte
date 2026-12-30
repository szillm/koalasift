<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Info page for a planned area ("Coming soon"): what is planned. No function, no buttons.
  import { t } from '../lib/i18n.js'
  import { route } from '../lib/router.svelte.js'
  import Icon from '../components/Icon.svelte'
  import { app } from '../lib/state.svelte.js'
  const icon = { events: 'calendar', albums: 'album', structure: 'tree', videos: 'video' }
  const id = $derived(icon[route.page] ? route.page : 'events')
</script>

<div class="page">
  <div class="page-head">
    <div class="grow"><h1>{t('nav.' + id)} <span class="tag">{t('nav.soon')}</span></h1><div class="sub">{t('soon.note')}</div></div>
  </div>
  <section class="card soon" data-testid="soon-page" data-page={id}>
    <div class="ic"><Icon name={icon[id]} size={44} /></div>
    <div class="txt">
      <p>{t(`soon.${id}_1`)}</p>
      <p>{t(id === 'albums' && !app.me?.nextcloud ? 'soon.albums_2_plain' : `soon.${id}_2`)}</p>
    </div>
  </section>
</div>

<style>
  .tag { font-size: .8rem; font-weight: 500; vertical-align: middle; background: var(--surface-3); color: var(--muted);
    padding: 2px 10px; border-radius: 999px; margin-left: 8px; }
  .soon { display: flex; gap: 22px; align-items: flex-start; max-width: 760px; padding: 22px; }
  .ic { color: var(--muted); flex: none; }
  .txt p { margin: 0 0 12px; line-height: 1.6; color: var(--text-2); }
  .txt p:last-child { margin-bottom: 0; }
</style>
