<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Film strip in review mode. The current picture always sits in the middle; when
  // moving on, the strip glides sideways and the current picture stays in place. Left: the
  // pictures before (green frame = "Keep", red = "To remove", none = undecided), right:
  // the coming ones - as many as fit (at least 2 per side, recomputed when the window changes).
  // The series row above is always there with a fixed height, so nothing moves when series
  // actions appear or disappear. Pictures of one series are joined by a bar below.
  import { t } from '../lib/i18n.js'
  import { thumbUrl } from '../lib/api.js'
  import Icon from './Icon.svelte'

  let { items, index, onpick, onseries } = $props()
  const TILE = 70, GAP = 8, SLOT = TILE + GAP, CUR = 1.18
  let width = $state(0)
  const side = $derived(Math.max(2, Math.floor((width / 2 - (TILE * CUR) / 2 - GAP) / SLOT)))
  // one extra picture per side stays rendered (invisible) so it can glide in
  const range = $derived.by(() => {
    const out = []
    for (let i = Math.max(0, index - side - 1); i <= Math.min(items.length - 1, index + side + 1); i++) out.push(i)
    return out
  })
  const cur = $derived(items[index])
  const sameSeries = (a, b) => !!(a && b && a.series && a.series === b.series)
  const seriesItems = $derived(cur?.series ? items.filter((x) => x.series === cur.series) : [])
  const best = $derived.by(() => {
    if (!seriesItems.length) return null
    const marked = seriesItems.find((x) => x.series_best)       // server: appeal, sharpness, exposure, resolution
    if (marked) return marked
    const score = (x) => (x.integrity === 'ok' ? 1e12 : 0) + (x.sharpness || 0) * 1e6 + (x.width || 0) * (x.height || 0) / 1e3
    return seriesItems.reduce((a, b) => (score(b) > score(a) ? b : a), seriesItems[0])
  })
  const testid = (d) => (Math.abs(d) > side ? 'film-edge' : d < 0 ? 'film-prev' : d > 0 ? 'film-next' : 'film-cur')
</script>

<div class="film" data-testid="filmstrip">
  <div class="srow" data-testid="film-series-row">
    {#if cur?.series}
      <span class="label" data-testid="film-series">{t('film.series', { n: cur.series_n, k: cur.series_pos })}</span>
      <button class="btn small" onclick={() => onseries('rest', cur)} data-testid="film-rest">{t('film.rest_remove')}</button>
      <button class="btn small" onclick={() => onseries('all', cur)} data-testid="film-all">{t(cur.series_n === 2 ? 'film.both_keep' : 'film.all_keep')}</button>
      <button class="btn small" onclick={() => onseries('best', best)} title={best ? best.name + (best.best_reasons?.length ? ' · ' + best.best_reasons.join(', ') : '') : ''} data-testid="film-best">{t('film.best_keep')}</button>
    {:else}
      <span class="hint">{t('film.no_series')}</span>
    {/if}
  </div>
  <div class="track" bind:clientWidth={width} data-testid="film-track" data-side={side}>
    {#each range as i (items[i].id)}
      {@const d = i - index}
      {@const f = items[i]}
      <button class="th" class:cur={d === 0} class:keep={f.bin === 'keep'} class:remove={f.bin === 'remove'} class:edge={Math.abs(d) > side}
        class:inseries={!!f.series} class:join-l={sameSeries(items[i - 1], f)} class:join-r={sameSeries(f, items[i + 1])}
        style={`transform: translateX(${d * SLOT}px) scale(${d === 0 ? CUR : 1})`}
        title={f.name + (f.bin ? ' · ' + t('bins.in_' + f.bin) : '')}
        data-testid={testid(d)} data-bin={f.bin || ''} data-id={f.id} tabindex={Math.abs(d) > side ? -1 : 0}
        onclick={() => onpick(i)}>
        {#if thumbUrl(f)}<img src={thumbUrl(f)} alt="" draggable="false" />{:else}<span class="noimg"><Icon name="broken" size={18} /></span>{/if}
        {#if f.media === 'video'}<span class="play" data-testid="film-video"><Icon name="play" size={14} /></span>{/if}
        {#if f.series_best}<span class="star" title={t('quality.best') + (f.best_reasons?.length ? ': ' + f.best_reasons.join(', ') : '')} data-testid="film-star">★</span>{/if}
      </button>
    {/each}
  </div>
</div>

<style>
  .film { display: flex; flex-direction: column; gap: 4px; padding: 4px 10px 6px; box-sizing: border-box; }
  /* fixed height: the actions may come and go, the strip below never moves */
  .srow { height: 28px; display: flex; align-items: center; justify-content: center; gap: 6px; font-size: .82rem; color: #ddd;
    white-space: nowrap; overflow: hidden; }
  .srow .btn { padding-top: 2px; padding-bottom: 2px; }
  .label { color: #d9b44a; }
  .star { position: absolute; left: 2px; top: 0; color: #f5c542; font-size: .9rem; text-shadow: 0 0 3px #000; }
  .hint { color: #777; }
  .track { position: relative; height: 70px; overflow: hidden; }
  .th { position: absolute; top: 6px; left: calc(50% - 35px); width: 70px; height: 52px; padding: 0; border: 3px solid transparent;
    border-radius: 6px; overflow: visible; background: #222; cursor: pointer; transition: transform .22s ease, opacity .22s ease; }
  .th img, .th .noimg { width: 100%; height: 100%; object-fit: cover; display: grid; place-items: center; border-radius: 3px; color: #999; }
  .th .play { position: absolute; inset: 0; display: grid; place-items: center; color: #fff; pointer-events: none;
    filter: drop-shadow(0 0 3px rgba(0,0,0,.8)); }
  .th.edge { opacity: 0; pointer-events: none; }
  .th.keep { border-color: rgb(60, 170, 90); }
  .th.remove { border-color: rgb(220, 60, 60); }
  .th.cur { z-index: 1; outline: 2px solid var(--ks-text, #fff); outline-offset: 1px; }
  /* series bracket below the tiles, joined across the gap */
  .th.inseries::after { content: ''; position: absolute; left: 2px; right: 2px; bottom: -8px; height: 3px; border-radius: 2px; background: #d9b44a; }
  .th.join-r::after { right: -11px; border-top-right-radius: 0; border-bottom-right-radius: 0; }
  .th.join-l::after { left: -3px; border-top-left-radius: 0; border-bottom-left-radius: 0; }
  @media (prefers-reduced-motion: reduce) { .th { transition: none; } }
</style>
