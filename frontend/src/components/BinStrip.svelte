<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // The two basket columns below the big view in review mode:
  // left "To remove" (red tint), right "Keep" (green tint), newest decision first.
  // A click on a picture jumps to it (if it is part of the current run) to decide again.
  //
  // With `resizable` (review mode) the area gets a splitter at its top edge (drag, or arrow keys
  // when focused; double-click resets), a collapse button and a preview size (S/M/L). The
  // previews always fill the available height: as many rows as fit, the tile size stretched so
  // no empty band is left. Height, collapsed state and size are remembered per browser.
  // `children` (e.g. the film strip) is rendered between the splitter and the columns, so the
  // splitter sits directly below the big view.
  import { binKey } from '../lib/sources.svelte.js'
  import { t } from '../lib/i18n.js'
  import { thumbUrl } from '../lib/api.js'
  import { num } from '../lib/format.js'
  import { untrack } from 'svelte'
  import Icon from './Icon.svelte'

  let { bins, current = null, onpick = null, oncheck, resizable = false, children = null } = $props()

  const KEY = 'ks.bins.'
  const SIZES = { s: 56, m: 84, l: 120 }      // target edge length of a preview in px
  const GAP = 4
  const MIN_H = 64                            // height of the preview area (without headers)
  const DEFAULT_H = 128

  function load(k, d) { try { const v = localStorage.getItem(KEY + k); return v === null ? d : JSON.parse(v) } catch { return d } }
  function save(k, v) { try { localStorage.setItem(KEY + k, JSON.stringify(v)) } catch { /* private mode / quota: not remembered */ } }

  let winH = $state(typeof window === 'undefined' ? 900 : window.innerHeight)
  // keep the big view usable: at most ~45 % of the window and never more than leaves ~420 px
  // for the title bar, film strip, headers and the big view itself (1366x768 -> about 345 px)
  const maxH = $derived(Math.max(MIN_H, Math.min(Math.round(winH * 0.45), winH - 420)))
  const clamp = (v) => Math.min(maxH, Math.max(MIN_H, Math.round(v)))

  // stored values are read once when the area appears (resizable does not change afterwards)
  const panel = untrack(() => resizable)
  let height = $state(panel ? load('h', DEFAULT_H) : 64)
  let collapsed = $state(panel ? !!load('collapsed', false) : false)
  let size = $state(panel ? (SIZES[load('size', 's')] ? load('size', 's') : 's') : 's')
  const h = $derived(resizable ? clamp(height) : 64)

  // measured height of one column's preview area -> rows and tile size. offsetHeight does not
  // change when a horizontal scrollbar appears; SB px are kept free for it, so rows never flip.
  const SB = 10
  let box = $state(0)
  const avail = $derived(Math.max(0, box - SB))
  const tile = $derived.by(() => {
    if (!resizable) return { rows: 1, px: 64 }
    const a = Math.max(0, avail)
    if (!a) return { rows: 1, px: Math.min(h, SIZES[size]) }
    // of the two row counts around the target size take the one whose tiles come closest to it
    // (by ratio), so S, M and L stay visibly different even in a low area
    const T = SIZES[size]
    const px = (r) => Math.floor((a - (r - 1) * GAP) / r)
    const r1 = Math.max(1, Math.floor((a + GAP) / (T + GAP)))
    const rows = px(r1 + 1) >= 24 && Math.abs(Math.log(px(r1 + 1) / T)) < Math.abs(Math.log(px(r1) / T)) ? r1 + 1 : r1
    return { rows, px: Math.max(24, px(rows)) }
  })
  // enough previews to fill several rows of both halves; the basket page shows everything
  const limit = $derived(resizable ? Math.max(60, tile.rows * 40) : 60)

  let drag = null
  function down(e) {
    if (e.button !== 0) return
    drag = { y: e.clientY, h }
    e.currentTarget.setPointerCapture(e.pointerId)
    e.preventDefault()
  }
  function move(e) {
    if (!drag) return
    height = clamp(drag.h - (e.clientY - drag.y))
  }
  function up() {
    if (!drag) return
    drag = null
    save('h', h)
  }
  function splitKey(e) {
    const step = e.shiftKey ? 40 : 12
    if (e.key === 'ArrowUp') height = clamp(h + step)
    else if (e.key === 'ArrowDown') height = clamp(h - step)
    else if (e.key === 'Home') height = maxH
    else if (e.key === 'End') height = MIN_H
    else return
    e.preventDefault(); e.stopPropagation()   // do not reach the review keys (← →)
    save('h', h)
  }
  function reset() { height = DEFAULT_H; save('h', DEFAULT_H) }
  function toggle(e) { collapsed = !collapsed; save('collapsed', collapsed); e.currentTarget.blur() }
  function setSize(s, e) { size = s; save('size', s); e.currentTarget.blur() }
</script>

<svelte:window onresize={() => (winH = window.innerHeight)} />

<div class="binsarea" class:resizable class:collapsed data-testid="bins-area">
  {#if resizable && !collapsed}
    <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
    <div class="split" class:dragging={!!drag} role="separator" aria-orientation="horizontal" tabindex="0"
      aria-valuemin={MIN_H} aria-valuemax={maxH} aria-valuenow={h} aria-label={t('bins.resize')} title={t('bins.resize')}
      onpointerdown={down} onpointermove={move} onpointerup={up} onpointercancel={up} onkeydown={splitKey} ondblclick={reset}
      data-testid="bins-splitter"><span class="grip"></span></div>
  {/if}
  {#if children}{@render children()}{/if}
  {#if resizable}
    <div class="bar">
      {#if collapsed}
        <span class="sum" data-testid="bins-collapsed-summary">
          <span class="dot remove"></span>{t(binKey('remove'))} <b>{num(bins.remove.length)}</b>
          <span class="sep">·</span>
          <span class="dot keep"></span>{t(binKey('keep'))} <b>{num(bins.keep.length)}</b>
        </span>
      {:else}
        <span class="ttl">{t('bins.title')}</span>
      {/if}
      <span class="sp"></span>
      {#if !collapsed}
        <span class="seg" role="group" aria-label={t('bins.size')} data-testid="bins-size">
          {#each ['s', 'm', 'l'] as s}
            <button class:on={size === s} onclick={(e) => setSize(s, e)} title={t('bins.size_' + s)} aria-pressed={size === s}
              data-testid={`bins-size-${s}`}>{t('bins.size_' + s + '_short')}</button>
          {/each}
        </span>
      {:else}
        <button class="btn primary small" onclick={oncheck} data-testid="bins-check-collapsed">{t('bins.check')}</button>
      {/if}
      <button class="tog" onclick={toggle} aria-expanded={!collapsed} title={collapsed ? t('bins.expand') : t('bins.collapse')}
        data-testid="bins-toggle"><span class="chev" class:up={collapsed}><Icon name="chevron" size={18} /></span></button>
    </div>
  {/if}
  {#if !collapsed}
    <div class="strip" style={resizable ? `height:${h}px` : ''}>
      {#each ['remove', 'keep'] as b}
        <div class="bin {b}" data-testid={`bin-${b}`}>
          <div class="head">
            <b>{t(binKey(b))}</b><span class="n" data-testid={`bin-${b}-count`}>{num(bins[b].length)}</span>
          </div>
          {#if b === 'remove'}
            <div class="thumbs" bind:offsetHeight={box}
              style={resizable ? `grid-template-rows:repeat(${tile.rows}, ${tile.px}px);grid-auto-columns:${tile.px}px` : ''}>
              {@render list(b)}
            </div>
          {:else}
            <div class="thumbs"
              style={resizable ? `grid-template-rows:repeat(${tile.rows}, ${tile.px}px);grid-auto-columns:${tile.px}px` : ''}>
              {@render list(b)}
            </div>
          {/if}
        </div>
      {/each}
      <button class="btn primary check" onclick={oncheck} data-testid="bins-check">{t('bins.check')}</button>
    </div>
  {/if}
</div>

{#snippet list(b)}
  {#each bins[b].slice(0, limit) as f (f.id)}
    <button class="th" class:cur={current && current.id === f.id} title={f.name} onclick={() => onpick && onpick(f)}>
      {#if thumbUrl(f)}<img src={thumbUrl(f)} alt="" loading="lazy" draggable="false" />{:else}<span class="noimg"><Icon name="broken" size={22} /></span>{/if}
      {#if f.media === 'video'}<span class="play"><Icon name="play" size={14} /></span>{/if}
    </button>
  {:else}
    <span class="empty small">{t('bins.empty_' + b)}</span>
  {/each}
{/snippet}

<style>
  .binsarea { display: flex; flex-direction: column; min-width: 0; }
  .split { height: 10px; margin-bottom: -4px; cursor: ns-resize; display: grid; place-items: center; touch-action: none;
    position: relative; z-index: 2; outline: none; }
  .grip { width: 44px; height: 4px; border-radius: 2px; background: #555; transition: background .15s; }
  .split:hover .grip, .split:focus-visible .grip, .split.dragging .grip { background: var(--ks-text, #ddd); }
  .split:focus-visible { box-shadow: inset 0 0 0 1px var(--ks-text, #ddd); }
  .bar { display: flex; align-items: center; gap: 8px; padding: 2px 10px 0; min-height: 28px; font-size: .82rem; color: #ccc; }
  .collapsed .bar { padding: 4px 10px; }
  .ttl { color: #aaa; }
  .sum { display: inline-flex; align-items: center; gap: 6px; color: #ddd; }
  .sum b { color: #fff; }
  .sep { color: #666; margin: 0 4px; }
  .dot { width: 9px; height: 9px; border-radius: 50%; display: inline-block; }
  .dot.remove { background: rgba(220, 60, 60, .8); }
  .dot.keep { background: rgba(60, 170, 90, .8); }
  .sp { flex: 1; }
  .seg { display: inline-flex; border: 1px solid #444; border-radius: 6px; overflow: hidden; }
  .seg button { background: transparent; border: 0; color: #bbb; font: inherit; font-size: .78rem; padding: 1px 8px; cursor: pointer; }
  .seg button + button { border-left: 1px solid #444; }
  .seg button.on { background: #333; color: #fff; }
  .tog { background: transparent; border: 0; color: #ccc; cursor: pointer; padding: 2px; border-radius: 6px; display: grid; place-items: center; }
  .tog:hover { background: #222; }
  .chev { display: grid; transform: rotate(90deg); transition: transform .15s; }
  .chev.up { transform: rotate(-90deg); }

  .strip { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto; gap: 8px; padding: 8px 10px; align-items: stretch; }
  .resizable .strip { padding-top: 4px; box-sizing: content-box; }
  .bin { border-radius: 10px; padding: 6px 8px; min-width: 0; min-height: 0; display: flex; flex-direction: column; gap: 4px; }
  .bin.remove { background: rgba(220, 60, 60, .16); border: 1px solid rgba(220, 60, 60, .35); }
  .bin.keep { background: rgba(60, 170, 90, .16); border: 1px solid rgba(60, 170, 90, .35); }
  .head { display: flex; gap: 8px; align-items: baseline; color: #eee; font-size: .85rem; flex: none; }
  .n { color: #bbb; }
  .thumbs { display: flex; gap: 4px; overflow-x: auto; min-height: 64px; align-items: center; }
  .resizable .thumbs { display: grid; grid-auto-flow: column; gap: 4px; flex: 1 1 0; min-height: 0; overflow-x: auto; overflow-y: hidden;
    align-items: stretch; align-content: start; justify-content: start; scrollbar-width: thin; }
  .th { flex: none; width: 64px; height: 64px; padding: 0; border: 2px solid transparent; border-radius: 6px; overflow: hidden;
    background: #222; cursor: pointer; position: relative; box-sizing: border-box; }
  .resizable .th { width: 100%; height: 100%; }
  .th.cur { border-color: var(--ks-text, #fff); }
  .th img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .th .play { position: absolute; inset: 0; display: grid; place-items: center; color: #fff; pointer-events: none; filter: drop-shadow(0 0 3px rgba(0,0,0,.8)); }
  .empty { color: #999; align-self: center; white-space: nowrap; }
  .resizable .empty { grid-row: 1 / -1; }
  .noimg { display: grid; place-items: center; width: 100%; height: 100%; color: #999; }
  .check { align-self: center; }
  @media (max-width: 820px) {
    .strip { grid-template-columns: 1fr 1fr; }
    .check { grid-column: 1 / -1; }
    .th { width: 48px; height: 48px; }
    .thumbs { min-height: 48px; }
    .resizable .strip { grid-template-rows: minmax(0, 1fr) auto; }
  }
</style>
