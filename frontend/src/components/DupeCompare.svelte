<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Side-by-side comparison of one duplicate group (pictures and videos alike): every file
  // with its full folder path, name, date, size, resolution and - for videos - duration,
  // codec and bit rate; videos play right here. The user marks what to keep (or include, in
  // an archive source) and applies the group or puts the decisions into the review basket.
  // Keys: ← → choose a file, K keep, Del remove/skip, O keep only this one, Space play,
  // Enter apply the group, B into the basket, PgUp/PgDn previous/next group, Esc close.
  import { srcLabel, isPreserved } from '../lib/sources.svelte.js'
  import { t } from '../lib/i18n.js'
  import { originalUrl, previewUrl } from '../lib/api.js'
  import { bytes, camera, clock, dateTime, num, resolution } from '../lib/format.js'
  import Icon from './Icon.svelte'
  import ToastInline from './ToastInline.svelte'

  let {
    group, removeSet = [], position = 1, total = 1,
    ontoggle, onkeeponly, onapply, onbasket, onclose, onprev, onnext,
  } = $props()
  let focus = $state(0)
  let players = $state([])
  $effect(() => { group.key; focus = 0 })
  const items = $derived(group.items)
  const isVideo = $derived(group.media === 'video' || items.some((f) => f.media === 'video'))
  const rmCount = $derived(removeSet.length)

  const kbps = (f) => (f.duration ? Math.round((f.size * 8) / f.duration / 1000) : null)
  const kindLabel = $derived(group.kind === 'exact' ? t('dupes.exact')
    : isVideo ? t('dupes.content_same') : t('dupes.similar', { d: group.max_distance }))

  function keep(f) { if (removeSet.includes(f.id)) ontoggle(f.id) }
  function remove(f) { if (!removeSet.includes(f.id) && !group.protected?.includes(f.id)) ontoggle(f.id) }

  function key(e) {
    if (/INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return
    if (document.querySelector('.modal')) return          // a dialog on top has the keys
    const f = items[focus]
    if (e.key === 'Escape') onclose()
    else if (e.key === 'ArrowRight') focus = Math.min(items.length - 1, focus + 1)
    else if (e.key === 'ArrowLeft') focus = Math.max(0, focus - 1)
    else if (e.key === 'k' || e.key === 'K') keep(f)
    else if (e.key === 'Delete' || e.key === 'Backspace') remove(f)
    else if (e.key === 'o' || e.key === 'O') onkeeponly(f.id)
    else if (e.key === ' ' && players[focus]) { players[focus].paused ? players[focus].play() : players[focus].pause() }
    else if (e.key === 'Enter' && rmCount) onapply()
    else if ((e.key === 'b' || e.key === 'B') && rmCount) onbasket()
    else if (e.key === 'PageDown') onnext()
    else if (e.key === 'PageUp') onprev()
    else return
    e.preventDefault()
  }
</script>

<svelte:window onkeydown={key} />
<div class="dc fade-in" data-testid="dupe-compare">
  <header class="bar">
    <button class="icon-btn" onclick={onclose} title="Esc" aria-label={t('common.close')}><Icon name="close" /></button>
    <div class="title"><b>{kindLabel}</b> <span class="small muted">{t('dupes.why', { r: group.keep_reasons.join(', ') })}</span></div>
    <ToastInline />
    <span class="small muted keys">{position} / {total} · ← → · K · Del · O · Enter · B</span>
    <button class="icon-btn" onclick={onprev} title="PgUp" aria-label={t('common.prev')}><Icon name="left" /></button>
    <button class="icon-btn" onclick={onnext} title="PgDn" aria-label={t('common.next')}><Icon name="right" /></button>
    <button class="btn small" onclick={onbasket} disabled={!rmCount} title={!rmCount ? t('why.group_nothing') : ''} data-testid="compare-basket">
      <Icon name="basket" size={16} />{t('dupes.to_basket')}</button>
    <button class="btn danger small" onclick={onapply} disabled={!rmCount} title={!rmCount ? t('why.group_nothing') : ''} data-testid="compare-apply">
      <Icon name="cleanup" size={16} />{t('dupes.apply_group')}</button>
  </header>

  <div class="cols" style={`grid-template-columns: repeat(${Math.min(items.length, 4)}, minmax(0, 1fr))`}>
    {#each items as f, i (f.id)}
      {@const rm = removeSet.includes(f.id)}
      {@const arch = isPreserved(f.path)}
      <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
      <div class="col" class:focus={i === focus} class:rm class:keep={!rm} onclick={() => (focus = i)} data-testid="compare-item" data-id={f.id}>
        <div class="stage">
          {#if f.media === 'video'}
            <video bind:this={players[i]} controls preload="metadata" playsinline src={originalUrl(f)} poster={previewUrl(f)} data-testid="compare-video"></video>
          {:else}
            <img src={previewUrl(f)} alt={f.name} />
          {/if}
          {#if f.id === group.keep}<span class="badge original sugg" data-testid="compare-suggested">{t('dupes.suggested')}</span>{/if}
        </div>
        <div class="state">
          {#if group.protected?.includes(f.id)}
            <span class="pill on" title={t('dupes.kept_hint')}><Icon name="shield" size={14} />{t('dupes.kept_marker')}</span>
          {:else}
            <button class="pill" class:on={!rm} onclick={() => ontoggle(f.id)} data-testid="compare-toggle">
              {#if rm}<Icon name="cleanup" size={14} />{arch ? t('preserve.skip') : t('dupes.remove_marker')}{:else}<Icon name="check" size={14} />{arch ? t('preserve.include') : t('dupes.keep_marker')}{/if}
            </button>
          {/if}
          <button class="btn ghost small" onclick={() => onkeeponly(f.id)} title={t('dupes.keep_only_title') + ' (O)'} data-testid="compare-keep-only">{t('dupes.keep_only')}</button>
        </div>
        <dl class="meta small">
          <dt>{t('dupes.c_folder')}</dt><dd class="path" data-testid="compare-folder">{srcLabel(f.folder)}</dd>
          <dt>{t('dupes.c_name')}</dt><dd class="path" data-testid="compare-name">{f.name}</dd>
          <dt>{t('dupes.c_date')}</dt><dd>{f.taken_at ? dateTime(f.taken_at) : t('dupes.no_date')}</dd>
          {#if f.media === 'video'}
            <dt>{t('dupes.c_duration')}</dt><dd data-testid="compare-duration">{clock(f.duration)}</dd>
          {/if}
          <dt>{t('dupes.c_resolution')}</dt><dd data-testid="compare-resolution">{resolution(f)}</dd>
          <dt>{t('dupes.c_size')}</dt><dd>{bytes(f.size)}</dd>
          {#if f.media === 'video'}
            <dt>{t('dupes.c_codec')}</dt><dd data-testid="compare-codec">{f.codec || '–'}{#if f.fps} · {num(Math.round(f.fps))} fps{/if}</dd>
            <dt>{t('dupes.c_bitrate')}</dt><dd data-testid="compare-bitrate">{kbps(f) != null ? t('dupes.kbps', { n: num(kbps(f)) }) : '–'}</dd>
          {:else}
            <dt>{t('dupes.c_camera')}</dt><dd>{camera(f) || t('dupes.no_exif')}</dd>
          {/if}
          <dt>{t('dupes.c_role')}</dt><dd>{t('common.role.' + f.role)}</dd>
        </dl>
      </div>
    {/each}
  </div>
</div>

<style>
  .dc { position: fixed; inset: 0; z-index: 110; background: #0a0b0c; color: #eee; display: grid; grid-template-rows: auto minmax(0, 1fr); }
  .bar { display: flex; align-items: center; gap: 10px; padding: 8px 12px; border-bottom: 1px solid var(--border); flex-wrap: wrap; }
  .title { flex: 1; min-width: 200px; }
  .keys { white-space: nowrap; }
  .icon-btn { color: #ddd; }
  .cols { display: grid; gap: 6px; padding: 6px; min-height: 0; overflow: auto; }
  .col { display: flex; flex-direction: column; gap: 8px; min-width: 0; padding: 8px; border-radius: var(--radius); border: 2px solid transparent; background: #15171a; }
  .col.keep { border-color: var(--green); }
  .col.rm { border-color: var(--red); }
  .col.focus { box-shadow: 0 0 0 2px #fff inset; }
  .stage { position: relative; background: #000; border-radius: 8px; height: min(52vh, 520px); display: grid; place-items: center; overflow: hidden; }
  .stage video, .stage img { max-width: 100%; max-height: 100%; object-fit: contain; }
  .sugg { position: absolute; top: 8px; left: 8px; }
  .state { display: flex; align-items: center; gap: 6px; }
  .pill { display: inline-flex; align-items: center; gap: 5px; border: none; border-radius: 999px; padding: 4px 10px; cursor: pointer; font: inherit; font-size: .8rem;
    background: var(--red-soft); color: var(--red); }
  .pill.on { background: var(--green-soft); color: var(--green); }
  .meta { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 3px 10px; margin: 0; }
  .meta dt { color: #999; }
  .meta dd { margin: 0; overflow-wrap: anywhere; }
  @media (max-width: 820px) { .cols { grid-template-columns: 1fr !important; } }
</style>
