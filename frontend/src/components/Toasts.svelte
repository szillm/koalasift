<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Notes in the lower right corner: narrow, at most 3 at a time. While a full screen view
  // (big image, compare) is open they are shown in its header instead (ToastInline).
  import { app, dismiss, pauseToast, resumeToast, runToastAction } from '../lib/state.svelte.js'
  import { t } from '../lib/i18n.js'
  import Icon from './Icon.svelte'
  const shown = $derived(app.overlays > 0 ? [] : app.toasts.slice(-3))
</script>

<div class="toasts" class:raised={app.toTop} aria-live="polite" data-testid="toasts">
  {#each shown as tt (tt.id)}
    <div class="toast {tt.kind} fade-in" data-testid="toast" role="status"
      onmouseenter={() => pauseToast(tt.id)} onmouseleave={() => resumeToast(tt.id)}>
      <div class="grow">
        <div class="text">{tt.text}</div>
        {#if tt.sub}<div class="small sub">{tt.sub}</div>{/if}
      </div>
      {#if tt.link}<a class="small lnk" href={tt.link.href} onclick={() => dismiss(tt.id)} data-testid="toast-link">{tt.link.label}</a>{/if}
      {#if tt.action}
        <button class="btn small" onclick={() => runToastAction(tt)} data-testid="toast-action"><Icon name="undo" size={14} />{tt.action.label}</button>
      {/if}
      <button class="icon-btn x" onclick={() => dismiss(tt.id)} aria-label={t('common.close')} title={t('common.close')}><Icon name="close" size={16} /></button>
    </div>
  {/each}
</div>

<style>
  .toasts { position: fixed; right: 16px; bottom: 16px; z-index: 200; display: flex; flex-direction: column; gap: 6px;
    width: min(340px, calc(100vw - 32px)); pointer-events: none; transition: bottom .15s; }
  .toasts.raised { bottom: 74px; }
  .toast { pointer-events: auto; display: flex; align-items: center; gap: 8px; background: var(--surface-2); border: 1px solid var(--border);
    border-left: 3px solid var(--accent); border-radius: var(--radius-sm); padding: 7px 6px 7px 12px; box-shadow: var(--shadow); font-size: .9rem; }
  .toast.success { border-left-color: var(--ks-text); }
  .toast.error { border-left-color: var(--red); }
  .toast.warn { border-left-color: var(--ks-muted); }
  .text { line-height: 1.3; }
  .sub { color: var(--muted); margin-top: 1px; }
  .x { width: 28px; height: 28px; }
  .lnk { white-space: nowrap; }
</style>
