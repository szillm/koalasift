<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import { t } from '../lib/i18n.js'
  import Icon from './Icon.svelte'
  let { count, onclear, children } = $props()
</script>

{#if count > 0}
  <div class="abar fade-in">
    <button class="icon-btn" onclick={onclear} title={t('common.clear_selection')}><Icon name="close" /></button>
    <b>{t('common.selected', { n: count })}</b>
    <span class="spacer"></span>
    {@render children()}
  </div>
{/if}

<style>
  .abar { position: sticky; top: 0; z-index: 15; display: flex; align-items: center; gap: 10px; padding: 10px 16px; margin: -8px 0 12px;
    background: var(--surface-2); border: 1px solid var(--border); border-radius: var(--radius); box-shadow: var(--shadow); flex-wrap: wrap; }
</style>
