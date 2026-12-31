<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // "All 1,240 · Photos 1,180 · Videos 60": the media type filter in the page header (same place
  // on every list page). counts = { all, image, video } before the filter. Keys (optional, only
  // when no big view, dialog or text field has the focus): F = photos, V = videos, Shift+A = all.
  // keys=false where a key would collide with the page's own shortcuts.
  import { t } from '../lib/i18n.js'
  import { num } from '../lib/format.js'
  import { media, setMedia } from '../lib/media.svelte.js'
  let { counts = null, keys = true } = $props()

  function key(e) {
    if (!keys || e.ctrlKey || e.metaKey || e.altKey) return
    if (/INPUT|TEXTAREA|SELECT/.test(e.target.tagName) || e.target.isContentEditable) return
    if (document.querySelector('[data-testid="lightbox"], [data-testid="dupe-compare"], [data-testid="compare"], .modal, [data-testid="album-picker"], .overlay')) return
    if ((e.key === 'f' || e.key === 'F') && !e.shiftKey) setMedia('image')
    else if ((e.key === 'v' || e.key === 'V') && !e.shiftKey) setMedia('video')
    else if (e.key === 'A' && e.shiftKey) setMedia('all')
    else return
    e.preventDefault()
  }
</script>

<svelte:window onkeydown={key} />
<div class="mf" role="group" aria-label={t('media.label')} data-testid="media-filter" data-value={media.value}>
  {#each ['all', 'image', 'video'] as m}
    <button class="seg" class:on={media.value === m} aria-pressed={media.value === m} onclick={() => setMedia(m)}
      title={keys ? t('media.key_' + m) : ''} data-testid={`media-${m}`}>
      {t('media.' + m)}{#if counts}<span class="n">{num(counts[m] ?? 0)}</span>{/if}
    </button>
  {/each}
</div>

<style>
  .mf { display: inline-flex; border: 1px solid var(--border); border-radius: 999px; overflow: hidden; flex-shrink: 0; align-self: center; }
  .seg { background: none; border: 0; color: var(--text-2); font: inherit; font-size: .85rem; padding: 6px 12px; cursor: pointer;
    white-space: nowrap; display: inline-flex; gap: 6px; align-items: baseline; }
  .seg + .seg { border-left: 1px solid var(--border); }
  .seg.on { background: var(--surface-3); color: var(--text); font-weight: 600; }
  .seg:hover:not(.on) { background: var(--surface-2); }
  .n { font-size: .78rem; color: var(--muted); font-weight: 400; }
  .seg.on .n { color: var(--text-2); }
</style>
