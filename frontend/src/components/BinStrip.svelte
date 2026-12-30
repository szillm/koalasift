<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // The two basket columns below the big view in review mode:
  // left "To remove" (red tint), right "Keep" (green tint), newest decision first.
  // A click on a picture jumps to it (if it is part of the current run) to decide again.
  import { t } from '../lib/i18n.js'
  import { thumbUrl } from '../lib/api.js'
  import { num } from '../lib/format.js'
  import Icon from './Icon.svelte'

  let { bins, current = null, onpick = null, oncheck } = $props()
</script>

<div class="strip">
  {#each ['remove', 'keep'] as b}
    <div class="bin {b}" data-testid={`bin-${b}`}>
      <div class="head">
        <b>{t('bins.' + b)}</b><span class="n" data-testid={`bin-${b}-count`}>{num(bins[b].length)}</span>
      </div>
      <div class="thumbs">
        {#each bins[b].slice(0, 60) as f (f.id)}
          <button class="th" class:cur={current && current.id === f.id} title={f.name} onclick={() => onpick && onpick(f)}>
            {#if thumbUrl(f)}<img src={thumbUrl(f)} alt="" loading="lazy" />{:else}<span class="noimg"><Icon name="broken" size={22} /></span>{/if}
            {#if f.media === 'video'}<span class="play"><Icon name="play" size={14} /></span>{/if}
          </button>
        {:else}
          <span class="empty small">{t('bins.empty_' + b)}</span>
        {/each}
      </div>
    </div>
  {/each}
  <button class="btn primary check" onclick={oncheck} data-testid="bins-check">{t('bins.check')}</button>
</div>

<style>
  .strip { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto; gap: 8px; padding: 8px 10px; align-items: stretch; }
  .bin { border-radius: 10px; padding: 6px 8px; min-width: 0; display: flex; flex-direction: column; gap: 4px; }
  .bin.remove { background: rgba(220, 60, 60, .16); border: 1px solid rgba(220, 60, 60, .35); }
  .bin.keep { background: rgba(60, 170, 90, .16); border: 1px solid rgba(60, 170, 90, .35); }
  .head { display: flex; gap: 8px; align-items: baseline; color: #eee; font-size: .85rem; }
  .n { color: #bbb; }
  .thumbs { display: flex; gap: 4px; overflow-x: auto; min-height: 64px; align-items: center; }
  .th { flex: none; width: 64px; height: 64px; padding: 0; border: 2px solid transparent; border-radius: 6px; overflow: hidden;
    background: #222; cursor: pointer; }
  .th.cur { border-color: var(--ks-text, #fff); }
  .th img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .th { position: relative; }
  .th .play { position: absolute; inset: 0; display: grid; place-items: center; color: #fff; pointer-events: none; filter: drop-shadow(0 0 3px rgba(0,0,0,.8)); }
  .empty { color: #999; }
  .noimg { display: grid; place-items: center; width: 100%; height: 100%; color: #999; }
  .check { align-self: center; }
  @media (max-width: 820px) {
    .strip { grid-template-columns: 1fr 1fr; }
    .check { grid-column: 1 / -1; }
    .th { width: 48px; height: 48px; }
    .thumbs { min-height: 48px; }
  }
</style>
