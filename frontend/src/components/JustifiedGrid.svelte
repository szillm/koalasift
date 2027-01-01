<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Justified (block) layout without cropping, grouped by date, virtualized.
  import { onMount } from 'svelte'
  import { SvelteSet } from 'svelte/reactivity'
  import { thumbUrl } from '../lib/api.js'
  import { clock, dateLong } from '../lib/format.js'
  import { t } from '../lib/i18n.js'
  import Icon from './Icon.svelte'

  let { items = [], selected, onopen, groupByDate = true, targetHeight = 220, badge = null, groupBy = null, timeline = true,
        clickSelects = false, ondragstart = null, tileTitle = null, testid = null } = $props()
  // clickSelects: a click selects (shift = range), a double click opens (basket);
  // ondragstart(event, item): tiles can be dragged; tileTitle(item): tooltip (e.g. folder path)
  // tiles whose picture cannot be shown (undecodable broken originals): placeholder instead
  const failed = new SvelteSet()

  let el = $state()
  let width = $state(0)
  let scrollTop = $state(0)
  let viewH = $state(800)
  let offsetTop = $state(0)
  let lastClicked = -1
  const GAP = 4
  const HEADER = 48

  const layout = $derived.by(() => {
    const blocks = []
    const tiles = []
    if (!width) return { blocks, tiles, height: 0 }
    const H = width < 600 ? Math.max(110, targetHeight * 0.6) : targetHeight
    let y = 0
    const groups = []
    if (groupBy) {
      // custom groups, e.g. day + kind of action: groupBy(item) -> { key, label }
      let cur = null
      items.forEach((it, i) => {
        const g = groupBy(it)
        if (!cur || cur.key !== g.key) { cur = { key: g.key, label: g.label, list: [] }; groups.push(cur) }
        cur.list.push(i)
      })
    } else if (groupByDate) {
      let cur = null
      items.forEach((it, i) => {
        const key = it.taken_at ? it.taken_at.slice(0, 10) : 'none'
        if (!cur || cur.key !== key) { cur = { key, list: [] }; groups.push(cur) }
        cur.list.push(i)
      })
    } else {
      groups.push({ key: null, list: items.map((_, i) => i) })
    }
    for (const g of groups) {
      if (g.key !== null) {
        blocks.push({ y, label: g.label ?? (g.key === 'none' ? t('common.no_date') : dateLong(g.key)), key: g.key })
        y += HEADER
      }
      let row = []
      let sum = 0
      const flush = (last) => {
        if (!row.length) return
        const avail = width - GAP * (row.length - 1)
        let h = last ? Math.min(H, avail / sum) : avail / sum
        let x = 0
        for (const i of row) {
          const it = items[i]
          const ar = it.width && it.height ? it.width / it.height : 1.5
          const w = ar * h
          tiles.push({ i, x, y, w, h })
          x += w + GAP
        }
        y += h + GAP
        row = []
        sum = 0
      }
      for (const i of g.list) {
        const it = items[i]
        const ar = Math.max(0.25, Math.min(5, it.width && it.height ? it.width / it.height : 1.5))
        row.push(i)
        sum += ar
        if (sum * H + GAP * (row.length - 1) >= width) flush(false)
      }
      flush(true)
      y += 12
    }
    return { blocks, tiles, height: y }
  })

  const visible = $derived.by(() => {
    const top = scrollTop - offsetTop - 1200
    const bottom = scrollTop - offsetTop + viewH + 1200
    return layout.tiles.filter((tl) => tl.y + tl.h >= top && tl.y <= bottom)
  })

  let scrollerEl = null
  let barTop = $state(70)
  onMount(() => {
    const scroller = el.closest('.content') || window
    scrollerEl = scroller
    const update = () => {
      scrollTop = scroller.scrollTop ?? window.scrollY
      viewH = scroller.clientHeight ?? window.innerHeight
      const r = el.getBoundingClientRect()
      const sr = scroller.getBoundingClientRect ? scroller.getBoundingClientRect() : { top: 0 }
      offsetTop = r.top - sr.top + scrollTop
      barTop = Math.max(0, sr.top) + 10
    }
    update()
    scroller.addEventListener('scroll', update, { passive: true })
    window.addEventListener('resize', update)
    const ro = new ResizeObserver(update)
    ro.observe(el)
    return () => { scroller.removeEventListener('scroll', update); window.removeEventListener('resize', update); ro.disconnect() }
  })

  // timeline at the right edge (years / months to jump to) for long, date grouped grids
  const MONTHS = t('grid.months').split(',')
  const marks = $derived.by(() => {
    if (!timeline || groupBy || !groupByDate || !layout.height) return []
    const out = []
    let lastM = null
    for (const b of layout.blocks) {
      if (!b.key || b.key === 'none') continue
      const m = b.key.slice(0, 7)
      if (m === lastM) continue
      lastM = m
      out.push({ y: b.y, year: m.slice(0, 4), month: Number(m.slice(5, 7)), key: m })
    }
    return out
  })
  const showTimeline = $derived(marks.length >= 2 && layout.height > viewH * 2.5)
  const yearMarks = $derived(marks.filter((m, i) => i === 0 || marks[i - 1].year !== m.year))
  const pos = (y) => `${(y / layout.height) * 100}%`
  function jump(y) {
    const top = offsetTop + y - 8
    if (scrollerEl === window) window.scrollTo({ top }); else scrollerEl?.scrollTo({ top })
  }
  let hover = $state(null)

  function toggle(i, e) {
    if (!selected) return
    const id = items[i].id
    if (e?.shiftKey && lastClicked >= 0) {
      const [a, b] = [Math.min(lastClicked, i), Math.max(lastClicked, i)]
      const on = !selected.has(id)
      for (let k = a; k <= b; k++) on ? selected.add(items[k].id) : selected.delete(items[k].id)
    } else {
      selected.has(id) ? selected.delete(id) : selected.add(id)
    }
    lastClicked = i
  }

  // touch: a long press selects (then every tap toggles, as with a selection on the desktop)
  let pressTimer = null
  let pressed = false
  function pressStart(i, e) {
    if (!selected || e.pointerType !== 'touch') return
    pressed = false
    clearTimeout(pressTimer)
    pressTimer = setTimeout(() => { pressed = true; toggle(i, e); navigator.vibrate?.(15) }, 500)
  }
  function pressEnd() { clearTimeout(pressTimer) }
  function click(i, e) {
    if (pressed) { pressed = false; return }        // the long press already selected
    if (clickSelects || (selected && (selected.size > 0 || e.shiftKey || e.ctrlKey || e.metaKey))) toggle(i, e)
    else onopen?.(i)
  }
  function dbl(i) { if (clickSelects) onopen?.(i) }
</script>

{#if showTimeline}
  <nav class="timeline" style={`top:${barTop}px`} data-testid="timeline" aria-label={t('grid.timeline')}
    onmouseleave={() => (hover = null)}>
    <div class="track">
      <div class="here" style={`top:${pos(Math.max(0, Math.min(layout.height, scrollTop - offsetTop)))}`}></div>
      {#each marks as m}
        <button class="m" style={`top:${pos(m.y)}`} onclick={() => jump(m.y)} onmouseenter={() => (hover = m)}
          title={`${MONTHS[m.month - 1]} ${m.year}`} aria-label={`${MONTHS[m.month - 1]} ${m.year}`}></button>
      {/each}
      {#each yearMarks as m}
        <button class="y" style={`top:${pos(m.y)}`} onclick={() => jump(m.y)} data-testid="timeline-year">{m.year}</button>
      {/each}
      {#if hover}<span class="tip" style={`top:${pos(hover.y)}`}>{MONTHS[hover.month - 1]} {hover.year}</span>{/if}
    </div>
  </nav>
{/if}
<div class="grid" class:withtl={showTimeline} bind:this={el} bind:clientWidth={width} style={`height:${layout.height}px`}>
  {#each layout.blocks as b}
    <div class="head" style={`top:${b.y}px`}>{b.label}</div>
  {/each}
  {#each visible as tl (items[tl.i].id)}
    {@const it = items[tl.i]}
    <div class="tile" class:sel={selected?.has(it.id)} class:selmode={clickSelects} style={`left:${tl.x}px;top:${tl.y}px;width:${tl.w}px;height:${tl.h}px`}
      onclick={(e) => click(tl.i, e)} ondblclick={() => dbl(tl.i)} role="button"
      onpointerdown={(e) => pressStart(tl.i, e)} onpointerup={pressEnd} onpointercancel={pressEnd} onpointermove={(e) => { if (Math.abs(e.movementX) + Math.abs(e.movementY) > 6) pressEnd() }}
      oncontextmenu={(e) => { if (pressed) e.preventDefault() }} tabindex={clickSelects ? 0 : -1}
      onkeydown={(e) => { if (clickSelects && (e.key === ' ' || e.key === 'Enter')) { e.preventDefault(); e.key === 'Enter' ? onopen?.(tl.i) : toggle(tl.i, e) } }}
      draggable={ondragstart ? 'true' : undefined} ondragstart={ondragstart ? (e) => ondragstart(e, it) : undefined}
      title={tileTitle ? tileTitle(it) : undefined} data-testid={testid}>
      {#if thumbUrl(it) && !failed.has(it.id)}
        <img src={thumbUrl(it)} alt="" loading="lazy" decoding="async" draggable="false" onload={(e) => e.currentTarget.classList.add('loaded')}
          onerror={() => failed.add(it.id)} />
      {:else}
        <div class="noimg" data-testid="tile-noimg"><Icon name="broken" size={28} /><span class="small">{t('grid.not_displayable')}</span></div>
      {/if}
      {#if it.integrity && it.integrity !== 'ok'}<span class="flag" title={it.integrity_detail}><Icon name="warn" size={14} /></span>{/if}
      {#if it.media === 'video'}<span class="vid" data-testid="video-badge"><Icon name="play" size={12} />{clock(it.duration)}</span>{/if}
      {#if badge}{@render badge(it)}{/if}
      {#if selected}
        <button class="check" onclick={(e) => { e.stopPropagation(); toggle(tl.i, e) }} aria-label={t('grid.select')}>
          <Icon name="check" size={16} />
        </button>
      {/if}
    </div>
  {/each}
</div>

<style>
  .grid { position: relative; width: 100%; }
  .grid.withtl { width: calc(100% - 52px); }
  .timeline { position: fixed; right: 18px; bottom: 80px; width: 44px; z-index: 30; }
  .track { position: absolute; inset: 0 0 0 0; border-right: 2px solid var(--border); }
  .m { position: absolute; right: -4px; width: 8px; height: 8px; margin-top: -4px; border-radius: 50%; border: none; padding: 0;
    background: var(--ks-muted, #888); cursor: pointer; opacity: .6; }
  .m:hover { opacity: 1; transform: scale(1.4); }
  .y { position: absolute; right: 8px; transform: translateY(-50%); background: var(--bg); border: none; color: var(--text-2); font: inherit;
    font-size: .72rem; padding: 1px 3px; cursor: pointer; border-radius: 4px; }
  .y:hover { color: var(--text); background: var(--surface-2); }
  .here { position: absolute; right: -2px; width: 14px; height: 2px; background: var(--ks-text); }
  .tip { position: absolute; right: 52px; transform: translateY(-50%); white-space: nowrap; background: var(--surface-2); border: 1px solid var(--border);
    padding: 2px 8px; border-radius: 6px; font-size: .8rem; pointer-events: none; }
  .head { position: absolute; left: 0; height: 48px; display: flex; align-items: center; font-weight: 600; font-size: .95rem; color: var(--text); }
  .tile { position: absolute; overflow: hidden; background: var(--surface-2); cursor: pointer; border-radius: 2px; transition: transform .12s; }
  .tile img { width: 100%; height: 100%; object-fit: cover; display: block; opacity: 0; transition: opacity .25s; }
  .tile img:global(.loaded) { opacity: 1; }
  .tile::after { content: ''; position: absolute; inset: 0; background: linear-gradient(to bottom, rgba(0,0,0,.45), transparent 35%); opacity: 0; transition: opacity .15s; pointer-events: none; }
  .tile:hover::after, .tile.sel::after { opacity: 1; }
  .tile.sel { transform: scale(0.94); border-radius: 8px; outline: 3px solid var(--accent); }
  .noimg { width: 100%; height: 100%; display: flex; flex-direction: column; gap: 4px; align-items: center; justify-content: center; color: var(--muted); text-align: center; padding: 6px; }
  .check { position: absolute; top: 8px; left: 8px; width: 24px; height: 24px; border-radius: 50%; border: 2px solid rgba(255,255,255,.85);
    background: rgba(0,0,0,.2); color: transparent; display: grid; place-items: center; cursor: pointer; opacity: 0; transition: opacity .15s; z-index: 2; padding: 0; }
  .tile:hover .check, .tile.selmode .check { opacity: 1; }
  .tile.selmode:focus-visible { outline: 2px solid var(--ks-text); outline-offset: 1px; }
  .tile.sel .check { opacity: 1; background: var(--accent); border-color: var(--accent); color: var(--ks-bg); }
  .flag { position: absolute; top: 8px; right: 8px; background: var(--ks-anthrazit); color: var(--ks-text); border-radius: 50%; width: 22px; height: 22px; display: grid; place-items: center; z-index: 2; }
  .vid { position: absolute; right: 6px; bottom: 6px; display: inline-flex; align-items: center; gap: 3px; z-index: 2;
    background: rgba(0,0,0,.62); color: #fff; font-size: .72rem; font-weight: 600; padding: 1px 7px 1px 4px; border-radius: 999px; pointer-events: none; }
  @media (hover: none) { .check { opacity: .8; } }
</style>
