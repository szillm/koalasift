<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // One image on a dark stage: contain-fit, zoom by wheel / double click / pinch, pan by drag,
  // horizontal swipe (when not zoomed) for navigation. scale/tx/ty are bindable so two stages
  // can share one zoom state (comparison view).
  import { t } from '../lib/i18n.js'
  import { originalUrl, previewUrl, thumbUrl } from '../lib/api.js'
  let {
    item, scale = $bindable(1), tx = $bindable(0), ty = $bindable(0),
    onswipe = null, label = null, testid = 'zoom-stage',
  } = $props()
  let stage = $state()
  const pointers = new Map()
  let drag = null
  let pinch = null

  // Fast clicking: the big picture is requested only once the item has stayed for a moment
  // (SETTLE ms). Until then - and until it has loaded - the thumbnail of the NEW item is shown,
  // never the previous picture. Every item gets its own <img> element ({#key}), so a late
  // load of an older item can never replace the current one; leaving an item aborts its load.
  const SETTLE = 110
  let settledId = $state(null)
  $effect(() => {
    const id = item?.id
    settledId = null
    if (id == null) return
    const tm = setTimeout(() => (settledId = id), SETTLE)
    return () => clearTimeout(tm)
  })
  const src = $derived(item && settledId === item.id ? (scale > 1.01 ? originalUrl(item) : previewUrl(item)) : null)
  let loadedSrc = $state(null)
  let badSrc = $state(null)   // picture could not be rendered (undecodable broken file)
  function abortOnDestroy(img) {
    return { destroy() { img.removeAttribute('src') } }
  }

  export function zoomAt(factor, cx, cy) {
    if (!stage || item?.media === 'video') return
    const r = stage.getBoundingClientRect()
    const px = (cx ?? r.left + r.width / 2) - r.left - r.width / 2
    const py = (cy ?? r.top + r.height / 2) - r.top - r.height / 2
    const ns = Math.min(16, Math.max(1, scale * factor))
    const k = ns / scale
    tx = px - (px - tx) * k
    ty = py - (py - ty) * k
    scale = ns
    if (scale <= 1.001) { scale = 1; tx = 0; ty = 0 }
  }
  export function reset() { scale = 1; tx = 0; ty = 0 }

  function wheel(e) { e.preventDefault(); zoomAt(Math.exp(-e.deltaY * 0.0015), e.clientX, e.clientY) }
  function dbl(e) { scale > 1 ? reset() : zoomAt(3, e.clientX, e.clientY) }
  function down(e) {
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
    e.currentTarget.setPointerCapture(e.pointerId)
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()]
      pinch = { d: Math.hypot(a.x - b.x, a.y - b.y) }
      drag = null
    } else if (pointers.size === 1) {
      drag = scale > 1 ? { x: e.clientX - tx, y: e.clientY - ty } : { swipe: e.clientX, y: e.clientY }
    }
  }
  function move(e) {
    if (!pointers.has(e.pointerId)) return
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
    if (pinch && pointers.size === 2) {
      const [a, b] = [...pointers.values()]
      const d = Math.hypot(a.x - b.x, a.y - b.y)
      if (pinch.d > 0) zoomAt(d / pinch.d, (a.x + b.x) / 2, (a.y + b.y) / 2)
      pinch.d = d
    } else if (drag && drag.swipe === undefined) {
      tx = e.clientX - drag.x
      ty = e.clientY - drag.y
    }
  }
  function up(e) {
    if (drag?.swipe !== undefined && pointers.size === 1 && onswipe) {
      const dx = e.clientX - drag.swipe
      if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(e.clientY - drag.y)) onswipe(dx < 0 ? 1 : -1)
    }
    pointers.delete(e.pointerId)
    if (pointers.size < 2) pinch = null
    if (!pointers.size) drag = null
  }
</script>

{#if item?.media === 'video'}
  <!-- videos: the browser's own player streams the original (HTTP range requests); no zoom / pan -->
  <div class="stage" bind:this={stage} data-testid={testid} data-item={item.id} data-media="video">
    {#key item.id}
      {#if settledId === item.id}
        <video class="vid" controls preload="metadata" playsinline src={originalUrl(item)} poster={previewUrl(item)} data-testid="video-player"
          onloadedmetadata={(e) => { if (item.at) e.currentTarget.currentTime = item.at }}
          onerror={() => (badSrc = 'video:' + item.id)}><track kind="captions" /></video>
      {:else if item.thumb}<img class="ph" src={thumbUrl(item)} alt="" draggable="false" />{/if}
    {/key}
    {#if badSrc === 'video:' + item.id}<div class="bad" data-testid="stage-noimg">{t('videos.not_playable')}</div>{/if}
    {#if label}<div class="label">{@render label()}</div>{/if}
  </div>
{:else}
<div class="stage" bind:this={stage} data-testid={testid} data-item={item?.id} onwheel={wheel} ondblclick={dbl}
  onpointerdown={down} onpointermove={move} onpointerup={up} onpointercancel={up} role="presentation"
  style={`cursor:${scale > 1 ? 'grab' : 'zoom-in'}`}>
  {#if item}
    {#key item.id}
      {#if item.thumb}<img class="ph" class:under={loadedSrc && loadedSrc === src} src={thumbUrl(item)} alt="" draggable="false" data-testid="stage-thumb" />{/if}
      {#if src}
        <img class="main" class:shown={loadedSrc === src} {src} alt={item.name} draggable="false" data-id={item.id} use:abortOnDestroy
          onload={(e) => { if (e.currentTarget.getAttribute('src') === src) loadedSrc = src }}
          onerror={(e) => { if (e.currentTarget.getAttribute('src') === src) badSrc = src }}
          style={`transform: translate(${tx}px, ${ty}px) scale(${scale})`} />
      {/if}
    {/key}
    {#if src && badSrc === src}<div class="bad" data-testid="stage-noimg">{t('grid.not_displayable_long')}</div>{/if}
  {/if}
  {#if label}<div class="label">{@render label()}</div>{/if}
</div>
{/if}

<style>
  .vid { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; background: #000; }
  .bad { position: absolute; inset: 0; display: grid; place-items: center; color: #aaa; text-align: center; padding: 20px; pointer-events: none; }
  .stage { position: relative; overflow: hidden; touch-action: none; user-select: none; background: #0a0b0c;
    min-width: 0; min-height: 0; width: 100%; height: 100%; }
  .stage img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; }
  .ph { filter: blur(1.5px); }                       /* the new picture's thumbnail until the big one is there */
  .ph.under { visibility: hidden; }
  .main { opacity: 0; transition: transform .06s linear; transform-origin: center center; will-change: transform; }
  .main.shown { opacity: 1; }
  .label { position: absolute; left: 12px; top: 12px; z-index: 2; display: flex; gap: 8px; align-items: center;
    background: rgba(10, 11, 12, .72); padding: 6px 10px; border-radius: 999px; font-size: .85rem; }
</style>
