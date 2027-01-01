<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Side panel (albums, info) that becomes a bottom sheet in the phone layout: a round button
  // opens it from below; on tablets and desktops the content stays where it is.
  import { t } from '../lib/i18n.js'
  import Icon from './Icon.svelte'
  let { label, icon = 'album', children, testid = 'sheet', cls = '' } = $props()
  let open = $state(false)
</script>

<button class="btn primary sheet-fab" onclick={() => (open = !open)} data-testid={`${testid}-fab`} aria-expanded={open}><Icon name={icon} size={18} />{label}</button>
{#if open}<div class="sheet-back" onclick={() => (open = false)} role="presentation"></div>{/if}
<aside class={`sheet-host ${cls}`} class:open data-testid={testid}>
  {#if open}<div class="sheet-head"><b>{label}</b><button class="icon-btn" onclick={() => (open = false)} aria-label={t('common.close')}><Icon name="close" /></button></div>{/if}
  {@render children()}
</aside>

<style>
  .sheet-head { display: none; }
  :global(html.ks-phone) .sheet-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
</style>
