<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // A technical term with a small info symbol: hover, focus or tap shows a short explanation.
  import { t } from '../lib/i18n.js'
  import { cleanupDir } from '../lib/state.svelte.js'
  import Icon from './Icon.svelte'
  let { term, children } = $props()
  let open = $state(false)
</script>

<span class="term">{@render children?.()}<button type="button" class="i" aria-label={t('term.what_is')}
    aria-expanded={open} data-testid={`term-${term}`} onclick={(e) => { e.preventDefault(); e.stopPropagation(); open = !open }}
    onblur={() => (open = false)}><Icon name="info" size={14} /></button>{#if open}<span class="tip" role="tooltip">{t(`term.${term}`, { dir: cleanupDir() })}</span>{/if}</span>

<style>
  .term { position: relative; display: inline-flex; align-items: center; gap: 3px; }
  .i { background: none; border: 0; padding: 0 2px; color: var(--text-2); cursor: help; display: inline-grid; place-items: center; }
  .i:hover, .i:focus-visible { color: var(--text); }
  .tip { position: absolute; z-index: 80; top: calc(100% + 6px); left: 0; width: max-content; max-width: min(320px, 80vw);
    background: var(--surface-3); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px;
    font-size: .82rem; font-weight: 400; line-height: 1.45; box-shadow: var(--shadow); white-space: normal; text-align: left; }
</style>
