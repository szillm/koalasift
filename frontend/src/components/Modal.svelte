<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  let { title = '', onclose, children, wide = false } = $props()
  function key(e) { if (e.key === 'Escape') onclose?.() }
</script>

<svelte:window onkeydown={key} />
<div class="overlay fade-in" onclick={(e) => e.target === e.currentTarget && onclose?.()} role="presentation">
  <div class="modal" class:wide role="dialog" aria-modal="true">
    {#if title}<h2>{title}</h2>{/if}
    {@render children()}
  </div>
</div>

<style>
  .overlay { position: fixed; inset: 0; background: rgba(0, 0, 0, .6); z-index: 150; display: grid; place-items: center; padding: 16px; }
  .modal { background: var(--surface); border: 1px solid var(--border); border-radius: 16px; padding: 24px; width: min(520px, 100%);
    max-height: calc(100vh - 32px); overflow: auto; box-shadow: var(--shadow); display: flex; flex-direction: column; gap: 14px; }
  .modal.wide { width: min(980px, 100%); }
</style>
