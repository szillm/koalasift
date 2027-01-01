<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // First-start tour: a few steps along the navigation (skippable; again under "Help").
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app } from '../lib/state.svelte.js'

  const STEPS = [
    { id: 'welcome', sel: null },
    { id: 'inbox', sel: '[data-testid="nav-inbox"]' },
    { id: 'review', sel: '[data-testid="nav-review"]' },
    { id: 'basket', sel: '[data-testid="nav-basket"]' },
    { id: 'albums', sel: '[data-testid="nav-albums"]' },
    { id: 'search', sel: '[data-testid="top-search"]' },
    { id: 'modes', sel: '[data-testid="workmode"]' },
    { id: 'help', sel: '[data-testid="nav-help"]' },
  ]
  let i = $state(0)
  let box = $state(null)
  const step = $derived(STEPS[i])
  $effect(() => {
    i
    const el = step.sel ? document.querySelector(step.sel) : null
    if (el) { el.scrollIntoView?.({ block: 'nearest' }); const r = el.getBoundingClientRect(); box = { x: r.left, y: r.top, w: r.width, h: r.height } } else box = null
  })
  async function end() {
    app.tour = false
    if (app.me) app.me.tour_done = true
    try { await api.put('/api/prefs', { tour_done: true }) } catch { /* not important */ }
  }
  function key(e) {
    if (e.key === 'Escape') end()
    else if (e.key === 'ArrowRight' || e.key === 'Enter') next()
    else if (e.key === 'ArrowLeft' && i > 0) i--
  }
  function next() { if (i < STEPS.length - 1) i++; else end() }
  const pos = $derived(box ? { left: Math.min(window.innerWidth - 360, box.x + box.w + 14), top: Math.max(10, Math.min(window.innerHeight - 220, box.y - 10)) } : null)
</script>

<svelte:window onkeydown={key} />
<div class="tour" data-testid="tour" role="dialog" aria-modal="true" aria-label={t('tour.title')}>
  {#if box}<div class="hole" style={`left:${box.x - 6}px;top:${box.y - 6}px;width:${box.w + 12}px;height:${box.h + 12}px`}></div>{/if}
  <div class="card tip" class:center={!pos} style={pos ? `left:${pos.left}px;top:${pos.top}px` : ''} data-testid="tour-tip">
    <div class="small muted">{t('tour.step', { n: i + 1, of: STEPS.length })}</div>
    <h3>{t('tour.' + step.id + '_title')}</h3>
    <p>{t('tour.' + step.id)}</p>
    <div class="row">
      <button class="btn small" onclick={end} data-testid="tour-skip">{t('tour.skip')}</button>
      <span class="spacer"></span>
      {#if i > 0}<button class="btn small" onclick={() => i--} data-testid="tour-back">{t('tour.back')}</button>{/if}
      <button class="btn small primary" onclick={next} data-testid="tour-next">{i < STEPS.length - 1 ? t('tour.next') : t('tour.done')}</button>
    </div>
  </div>
</div>

<style>
  .tour { position: fixed; inset: 0; z-index: 300; background: rgba(0, 0, 0, .45); }
  .hole { position: fixed; border-radius: 10px; box-shadow: 0 0 0 3px var(--accent, #3fa37b), 0 0 0 9999px rgba(0, 0, 0, .35); pointer-events: none; }
  .tip { position: fixed; width: 340px; padding: 14px 16px; display: flex; flex-direction: column; gap: 6px; }
  .tip.center { left: 50%; top: 30%; transform: translateX(-50%); }
  .spacer { flex: 1; }
  .row { display: flex; gap: 6px; align-items: center; }
</style>
