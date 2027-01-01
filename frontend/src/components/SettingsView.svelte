<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // View of this device (remembered in this browser only): automatic, phone layout or desktop;
  // on tablets: review by swiping or in the grid.
  import { t } from '../lib/i18n.js'
  import { view, setViewMode, setTabletReview } from '../lib/viewmode.svelte.js'
  const MODES = ['auto', 'mobile', 'desktop']
</script>

<section class="card settings-section" data-testid="settings-view">
  <h2>{t('view.title')}</h2>
  <p class="small muted">{t('view.note')}</p>
  <div class="opts" role="radiogroup" aria-label={t('view.title')}>
    {#each MODES as m}
      <label class="opt"><input type="radio" name="ks-viewmode" checked={view.mode === m} onchange={() => setViewMode(m)} data-testid={`view-${m}`} />
        <span><b>{t('view.' + m)}</b><br /><span class="small muted">{t('view.' + m + '_hint')}</span></span></label>
    {/each}
  </div>
  <div class="opts" role="radiogroup" aria-label={t('view.tablet')}>
    <span class="small">{t('view.tablet')}</span>
    <label class="opt inline"><input type="radio" name="ks-tabrev" checked={view.tabletReview === 'swipe'} onchange={() => setTabletReview('swipe')} data-testid="view-tablet-swipe" />{t('view.tablet_swipe')}</label>
    <label class="opt inline"><input type="radio" name="ks-tabrev" checked={view.tabletReview === 'grid'} onchange={() => setTabletReview('grid')} data-testid="view-tablet-grid" />{t('view.tablet_grid')}</label>
  </div>
</section>

<style>
  .opts { display: flex; flex-direction: column; gap: 8px; }
  .opt { display: flex; gap: 10px; align-items: flex-start; cursor: pointer; }
  .opt.inline { align-items: center; }
  .opt input { margin-top: 3px; }
</style>
