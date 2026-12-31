<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // The newest note as one discreet line in the header of a full screen view, so it never
  // covers the image, the comparison or the buttons. Errors stay until closed.
  import { untrack } from 'svelte'
  import { app, dismiss, pauseToast, resumeToast, runToastAction } from '../lib/state.svelte.js'
  import { t } from '../lib/i18n.js'
  import Icon from './Icon.svelte'
  const tt = $derived(app.toasts[app.toasts.length - 1])
  // register as full screen view while mounted
  // (untracked: the effect must not depend on the counter it changes)
  $effect(() => { untrack(() => app.overlays++); return () => untrack(() => app.overlays--) })
</script>

{#if tt}
  <span class="ti {tt.kind}" data-testid="toast-inline" role="status" title={tt.sub || tt.text}
    onmouseenter={() => pauseToast(tt.id)} onmouseleave={() => resumeToast(tt.id)}>
    <span class="txt">{tt.text}{#if app.toasts.length > 1}<span class="more"> +{app.toasts.length - 1}</span>{/if}</span>
    {#if tt.link}<a class="lnk" href={tt.link.href} onclick={() => dismiss(tt.id)}>{tt.link.label}</a>{/if}
    {#if tt.action}<button class="lnk" onclick={() => runToastAction(tt)} data-testid="toast-inline-action">{tt.action.label}</button>{/if}
    <button class="x" onclick={() => dismiss(tt.id)} aria-label={t('common.close')}><Icon name="close" size={13} /></button>
  </span>
{/if}

<style>
  .ti { display: inline-flex; align-items: center; gap: 6px; max-width: 300px; min-width: 0; padding: 2px 4px 2px 10px; border-radius: 999px;
    font-size: .8rem; color: #ddd; background: #1c1e20; border: 1px solid #33363a; }
  .ti.success { border-color: rgba(60, 170, 90, .5); }
  .ti.error { border-color: var(--red); color: #fff; }
  .ti.warn { border-color: var(--ks-muted); }
  .txt { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
  .more { color: #999; }
  .lnk { background: none; border: none; color: var(--ks-text); cursor: pointer; font: inherit; text-decoration: underline; padding: 0; white-space: nowrap; }
  .x { background: none; border: none; color: #aaa; cursor: pointer; display: grid; place-items: center; padding: 2px; }
</style>
