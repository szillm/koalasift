<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import { go } from '../lib/router.svelte.js'
  // Fullscreen viewer: the image fills the stage (contain), the info panel is a narrow
  // collapsible column on the right (below the image on small screens). Toggle with the
  // button or "i"; the state is remembered. Arrows / swipe navigate, Escape closes,
  // wheel / double click / pinch zoom (the original is loaded when zoomed in).
  import { storeSet } from '../lib/storage.js'
  import { srcLabel, isOffline, sourceOf, isPreserved } from '../lib/sources.svelte.js'
  import { onMount } from 'svelte'
  import { t } from '../lib/i18n.js'
  import { api, previewUrl } from '../lib/api.js'
  import { toast } from '../lib/state.svelte.js'
  import { clock } from '../lib/format.js'
  import Icon from './Icon.svelte'
  import ToastInline from './ToastInline.svelte'
  import FileInfo from './FileInfo.svelte'
  import ZoomStage from './ZoomStage.svelte'
  import FacesInfo from './FacesInfo.svelte'
  import AlbumPanel from './AlbumPanel.svelte'
  import { dragIds } from '../lib/albums.svelte.js'

  // albums: the right sidebar gets the tabs "Info" and "Alben" (review mode, Organize, album view)
  let { items, index = $bindable(0), onclose, onremove = null, onkeep = null, extra = null, actions = null, bottom = null, keysoff = false,
        albums = false } = $props()
  const item = $derived(items[index])
  const stored = (k, d) => { try { return localStorage.getItem(k) ?? d } catch { return d } }
  let info = $state(stored('ks-info', '1') !== '0')
  // right sidebar: tab and width remembered per browser
  let tab = $state(stored('ks-side-tab', 'info') === 'albums' ? 'albums' : 'info')
  let sideW = $state(Math.max(260, Math.min(640, Number(stored('ks-side-w', 340)) || 340)))
  $effect(() => { storeSet('ks-side-tab', tab) })
  $effect(() => { storeSet('ks-side-w', String(sideW)) })
  function resize(e) {
    e.preventDefault()
    const move = (ev) => { sideW = Math.max(260, Math.min(640, Math.round(window.innerWidth - ev.clientX))) }
    const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up) }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }
  let scale = $state(1), tx = $state(0), ty = $state(0)
  let zs = $state()

  $effect(() => { item; scale = 1; tx = 0; ty = 0 })

  // keep the grid's scroll position: remember it on opening, put it back on closing
  // (pages may reload their list after the viewer closes)
  onMount(() => {
    const sc = document.querySelector('.content')
    const top = sc?.scrollTop ?? 0
    return () => {
      if (!sc) return
      sc.scrollTop = top
      requestAnimationFrame(() => { sc.scrollTop = top; setTimeout(() => { if (Math.abs(sc.scrollTop - top) > 4) sc.scrollTop = top }, 400) })
    }
  })
  $effect(() => { storeSet('ks-info', info ? '1' : '0') })
  $effect(() => {               // preload neighbours once the user stops on a picture
    const at = index
    const imgs = []
    const tm = setTimeout(() => {
      // phone layout: fewer pictures ahead (mobile data)
      for (const d of (document.documentElement.classList.contains('ks-phone') ? [1, -1] : [1, 2, 3, 4, -1])) {
        const n = items[at + d]
        if (n) { const im = new Image(); im.src = previewUrl(n); imgs.push(im) }
      }
    }, 350)
    return () => { clearTimeout(tm); for (const im of imgs) if (!im.complete) im.src = '' }   // fast clicking: drop stale preloads
  })

  let rebuilding = $state(false)
  async function rebuild() {
    const f = item
    rebuilding = true
    try {
      const r = await api.post(`/api/file/${f.id}/rebuild`)
      for (const k of ['sha256', 'thumb', 'size', 'mtime', 'width', 'height', 'integrity', 'severity', 'integrity_detail']) {
        if (k in r.file) f[k] = r.file[k]
      }
      toast(r.thumb_ok ? t(r.changed ? 'thumbs.rebuilt_changed' : 'thumbs.rebuilt') : t('thumbs.rebuilt_broken'),
        { kind: r.thumb_ok ? 'success' : 'warn' })
    } catch (e) { toast(e.message, { kind: 'error' }) }
    rebuilding = false
  }

  function nav(d) {
    const n = index + d
    if (n >= 0 && n < items.length) index = n
  }
  function key(e) {
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return
    if (keysoff) return                        // a dialog on top of the viewer has the keys
    if (e.target.tagName === 'VIDEO' && [' ', 'ArrowLeft', 'ArrowRight'].includes(e.key)) return   // player keys
    if (e.key === 'Escape') onclose()
    else if (e.key === 'ArrowRight') nav(1)
    else if (e.key === 'ArrowLeft') nav(-1)
    else if (e.key === 'i' || e.key === 'I') info = !info
    else if (e.key === 'z' || e.key === 'Z' || e.key === '0') scale > 1 ? zs.reset() : zs.zoomAt(3)
    else if (e.key === '+') zs.zoomAt(1.25)
    else if (e.key === '-') zs.zoomAt(0.8)
    else if ((e.key === 'Delete' || e.key === 'Backspace') && onremove) onremove(item)
    else if ((e.key === 'k' || e.key === 'K') && onkeep) onkeep(item)
    else if ((e.key === 'm' || e.key === 'M') && !e.ctrlKey && !e.metaKey) findSimilar()
    else return
    e.preventDefault()
  }
  // "more like this": the most similar pictures (CLIP), on their own page
  function findSimilar() { if (!item) return; onclose && onclose(); go('similar', { ids: String(item.id) }) }
</script>

<svelte:window onkeydown={key} />
{#if item}
<div class="lb fade-in" class:withinfo={info} class:withbottom={!!bottom} data-testid="lightbox" data-item={item.id} style={`--side-w:${sideW}px`}>
  <header class="bar">
    <button class="icon-btn" onclick={onclose} aria-label={t('common.close')} title="Esc"><Icon name="close" /></button>
    <div class="title"><div class="name">{item.name}</div><div class="path small" data-testid="lightbox-folder">{srcLabel(item.folder)}</div></div>
    <ToastInline />
    <span class="small muted count">{index + 1} / {items.length}</span>
    {#if item.media === 'video'}<span class="badge neutral" data-testid="lightbox-video"><Icon name="video" size={14} /> {clock(item.duration)}</span>{:else}
    <button class="icon-btn" class:on={scale > 1} title={t('lightbox.zoom')} onclick={() => (scale > 1 ? zs.reset() : zs.zoomAt(3))}><Icon name="zoom" /></button>{/if}
    {#if actions}{@render actions(item)}{/if}
    {#if onkeep}<button class="btn success small" onclick={() => onkeep(item)} title="K" data-testid="lightbox-keep"><Icon name="check" size={16} />{isPreserved(item.path) ? t('preserve.include') : t('common.keep')}</button>{/if}
    {#if onremove}<button class="btn danger small" onclick={() => onremove(item)} title={isPreserved(item.path) ? t('preserve.skip_hint') + ' (' + t('keys.del') + ')' : t('keys.del')} data-testid="lightbox-remove"><Icon name="cleanup" size={16} />{isPreserved(item.path) ? t('preserve.skip') : t('common.remove')}</button>{/if}
    <button class="icon-btn" title={t('similar.find') + ' (M)'} aria-label={t('similar.find')} data-testid="lightbox-similar" onclick={findSimilar}><Icon name="search" /></button>
    <button class="icon-btn" title={t('thumbs.rebuild_one')} data-testid="rebuild-thumb" disabled={rebuilding} onclick={rebuild}><Icon name="refresh" /></button>
    {#if albums}<span class="icon-btn grab" draggable="true" role="button" tabindex="-1" title={t('sidebar.drag_hint')} aria-label={t('sidebar.drag_hint')}
      ondragstart={(e) => dragIds(e, [item.id])} data-testid="lightbox-drag"><Icon name="album" /></span>{/if}
    <button class="icon-btn" class:on={info} title={t('lightbox.info') + ' (I)'} data-testid="info-toggle" onclick={() => (info = !info)}><Icon name="info" /></button>
  </header>
  <main class="view">
    <ZoomStage bind:this={zs} {item} bind:scale bind:tx bind:ty onswipe={nav} testid="lightbox-stage" />
    {#if index > 0}<button class="nav l" onclick={() => nav(-1)} aria-label={t('common.prev')}><Icon name="left" size={30} /></button>{/if}
    {#if index < items.length - 1}<button class="nav r" onclick={() => nav(1)} aria-label={t('common.next')}><Icon name="right" size={30} /></button>{/if}
  </main>
  {#if isOffline(item.path)}<div class="offline" data-testid="lightbox-offline">{t('sources.offline_file', { name: sourceOf(item.path)?.name })}</div>{/if}
  {#if bottom}<section class="bottom" data-testid="lightbox-bottom">{@render bottom(item)}</section>{/if}
  {#if info}
    <aside class="info" data-testid="lightbox-info">
      <div class="resize" role="separator" aria-orientation="vertical" aria-label={t('sidebar.resize')} onpointerdown={resize} data-testid="side-resize"></div>
      {#if albums}
        <div class="tabs sidetabs" data-testid="side-tabs">
          <button class:active={tab === 'info'} onclick={() => (tab = 'info')} data-testid="side-tab-info">{t('sidebar.tab_info')}</button>
          <button class:active={tab === 'albums'} onclick={() => (tab = 'albums')} data-testid="side-tab-albums">{t('sidebar.tab_albums')}</button>
        </div>
      {/if}
      {#if !albums || tab === 'info'}
        <FileInfo file={item} />
        <FacesInfo file={item} />
        {#if extra}{@render extra(item)}{/if}
      {:else}
        <AlbumPanel ids={() => [item.id]} />
      {/if}
    </aside>
  {/if}
</div>
{/if}

<style>
  .lb { position: fixed; inset: 0; z-index: 120; background: #0a0b0c; display: grid;
    grid-template-areas: "bar" "view"; grid-template-columns: minmax(0, 1fr); grid-template-rows: auto minmax(0, 1fr); }
  .lb.withinfo { grid-template-areas: "bar bar" "view info"; grid-template-columns: minmax(0, 1fr) var(--side-w, 340px); }
  .resize { position: absolute; left: -3px; top: 0; bottom: 0; width: 6px; cursor: col-resize; z-index: 2; }
  .resize:hover { background: rgba(255, 255, 255, .08); }
  .sidetabs { margin-bottom: 10px; }
  .grab { cursor: grab; }
  .bar { grid-area: bar; display: flex; align-items: center; gap: 10px; padding: 8px 12px; background: #0a0b0c;
    border-bottom: 1px solid var(--border); min-width: 0; }
  .title { flex: 1; min-width: 0; }
  .name { font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .bar .path { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .icon-btn { color: #ddd; }
  .icon-btn.on { color: var(--ks-text); background: var(--ks-anthrazit); }
  .lb.withbottom { grid-template-areas: "bar" "view" "bottom"; grid-template-rows: auto minmax(0, 1fr) auto; }
  .lb.withbottom.withinfo { grid-template-areas: "bar bar" "view info" "bottom info"; }
  .bottom { grid-area: bottom; min-width: 0; border-top: 1px solid var(--border); background: #0a0b0c; }
  .offline { position: absolute; left: 50%; top: 64px; transform: translateX(-50%); z-index: 5; background: rgba(10, 11, 12, .85);
    border: 1px solid var(--border); padding: 6px 14px; border-radius: 999px; font-size: .85rem; color: #ddd; }
  .view { grid-area: view; position: relative; min-width: 0; min-height: 0; }
  .nav { position: absolute; top: 50%; transform: translateY(-50%); background: rgba(0,0,0,.45); border: none; color: #fff;
    width: 48px; height: 48px; border-radius: 50%; display: grid; place-items: center; cursor: pointer; opacity: .55; z-index: 3; }
  .nav:hover { opacity: 1; }
  .nav.l { left: 14px; } .nav.r { right: 14px; }
  .info { grid-area: info; position: relative; background: var(--surface); border-left: 1px solid var(--border); padding: 16px;
    overflow-y: auto; display: flex; flex-direction: column; gap: 14px; min-width: 0; }
  .info :global(dl) { grid-template-columns: 1fr; gap: 2px; }
  .info :global(dt) { margin-top: 8px; font-size: .78rem; text-transform: uppercase; letter-spacing: .04em; }
  @media (max-width: 820px) {
    .lb.withinfo { grid-template-areas: "bar" "view" "info"; grid-template-columns: minmax(0, 1fr);
      grid-template-rows: auto minmax(0, 1fr) auto; }
    .lb.withbottom.withinfo { grid-template-areas: "bar" "view" "bottom" "info"; grid-template-columns: minmax(0, 1fr);
      grid-template-rows: auto minmax(0, 1fr) auto auto; }
    .info { max-height: 38vh; border-left: none; border-top: 1px solid var(--border); }
    .nav, .count { display: none; }
  }
</style>
