<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Reason shown below a disabled button, optionally with a way out
  // ("Face model not loaded yet" + "Load now", link to the folders, ...).
  let { text, action = null, onaction = null, href = null, link = null, testid = 'why' } = $props()
</script>

{#if text}
  <div class="why small" data-testid={testid} role="note">
    <span>{text}</span>
    {#if action && onaction}<button class="lnk" onclick={onaction}>{action}</button>{/if}
    {#if href && link}<a href={href}>{link}</a>{/if}
  </div>
{/if}

<style>
  .why { color: var(--text-2); display: flex; flex-wrap: wrap; gap: 4px 8px; align-items: baseline; line-height: 1.35; }
  .why::before { content: 'ⓘ'; color: var(--muted); }
  .lnk { background: none; border: none; padding: 0; color: var(--ks-text, var(--text)); text-decoration: underline; cursor: pointer; font: inherit; }
</style>
