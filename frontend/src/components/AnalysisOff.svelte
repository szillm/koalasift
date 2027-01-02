<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // An area whose analysis is switched off: what is missing and where to switch it on.
  // inline: small hint (popover of a greyed-out tab / menu entry); else a page panel.
  import { t } from '../lib/i18n.js'
  import { settingsLink } from '../lib/analysis.js'
  import Icon from './Icon.svelte'
  let { id, inline = false, onclose } = $props()
</script>

<div class:card={!inline} class:panel={!inline} class:pop={inline} data-testid={inline ? 'analysis-off-pop' : 'analysis-off'} role={inline ? 'dialog' : undefined}>
  <div class="row"><Icon name="info" size={18} /><b>{t('analysis.off', { name: t('analysis.name.' + id) })}</b></div>
  {#if !inline}<p class="muted small">{t('analysis.desc.' + id)}</p>{/if}
  <div class="row">
    <a class="btn primary small" href={settingsLink(id)} onclick={() => onclose?.()} data-testid="analysis-off-enable">{t('analysis.enable_in_settings')}</a>
    {#if inline}<button class="btn small" onclick={() => onclose?.()}>{t('common.close')}</button>{/if}
  </div>
</div>

<style>
  .panel { max-width: 640px; display: flex; flex-direction: column; gap: 10px; margin-top: 12px; }
  .pop { position: absolute; z-index: 60; background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
    padding: 12px; box-shadow: var(--shadow); display: flex; flex-direction: column; gap: 10px; width: min(320px, calc(100vw - 24px)); }
  .row { gap: 8px; flex-wrap: wrap; }
</style>
