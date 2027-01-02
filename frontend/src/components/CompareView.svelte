<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Fullscreen comparison broken <-> replacement: two stages of half width each with one shared
  // zoom (wheel, double click, pinch, drag apply to both). Candidates with their visual
  // similarity are listed below (all of them, coloured by similarity). Candidates under the
  // threshold can be chosen too; the page asks for a confirmation before replacing.
  import { storeSet } from '../lib/storage.js'
  import { srcLabel } from '../lib/sources.svelte.js'
  import { t } from '../lib/i18n.js'
  import { thumbUrl } from '../lib/api.js'
  import { simClass } from '../lib/sim.js'
  import Icon from './Icon.svelte'
  import ToastInline from './ToastInline.svelte'
  import FileInfo from './FileInfo.svelte'
  import ZoomStage from './ZoomStage.svelte'

  let {
    detail, position, total, chosen = $bindable(null), minSimilarity = 0.9,
    onclose, onprev, onnext, onreplace, onaccept, onremove, accepted = false, block = '',
  } = $props()
  const cand = $derived(detail.candidates.find((c) => c.id === chosen) || null)
  let scale = $state(1), tx = $state(0), ty = $state(0)
  let info = $state(localStorage.getItem('ks-cmp-info') === '1')
  let left = $state()
  $effect(() => { storeSet('ks-cmp-info', info ? '1' : '0') })
  $effect(() => { detail.file.id; scale = 1; tx = 0; ty = 0 })

  const pct = (s) => (s == null ? '–' : `${Math.round(s * 100)} %`)

  function key(e) {
    if (e.target.tagName === 'INPUT') return
    if (e.key === 'Escape') onclose()
    else if (e.key === 'ArrowRight') onnext()
    else if (e.key === 'ArrowLeft') onprev()
    else if (e.key === 'Enter' && cand) onreplace()
    else if (e.key === 'i' || e.key === 'I') info = !info
    else if (e.key === 'z' || e.key === 'Z' || e.key === '0') scale > 1 ? left.reset() : left.zoomAt(3)
    else return
    e.preventDefault()
  }
</script>

<svelte:window onkeydown={key} />
<div class="cv fade-in" data-testid="compare">
  <header class="bar">
    <button class="icon-btn" onclick={onclose} title="Esc" aria-label={t('common.close')}><Icon name="close" /></button>
    <div class="title"><div class="name">{detail.file.name}</div><div class="path small">{srcLabel(detail.file.folder)}</div></div>
    <ToastInline />
    <span class="small muted">{position} / {total} · ← → · Enter</span>
    <button class="icon-btn" onclick={onprev} aria-label={t('common.prev')}><Icon name="left" /></button>
    <button class="icon-btn" onclick={onnext} aria-label={t('common.next')}><Icon name="right" /></button>
    <button class="btn small" onclick={onaccept}>{accepted ? t('broken.unaccept') : t('broken.accept')}</button>
    <button class="btn danger small" onclick={onremove}><Icon name="cleanup" size={16} />{t('common.remove')}</button>
    <button class="btn small" class:success={cand && !cand.rejected} disabled={!cand || !!block} onclick={onreplace} data-testid="replace-btn"
      title={block ? block : !cand ? t('why.no_candidate') : cand.rejected ? t('broken.unsure_btn_hint') : ''}>
      <Icon name="swap" size={16} />{cand?.rejected ? t('broken.replace_unsure') : t('broken.replace')}</button>
    {#if block}<span class="small why-r" data-testid="replace-why">{block}</span>
    {:else if !cand}<span class="small why-r" data-testid="replace-why">{t('why.no_candidate')}</span>
    {:else if cand.rejected}<span class="small why-r" data-testid="replace-why">{t('broken.unsure_btn_hint')}</span>{/if}
    <button class="icon-btn" class:on={info} onclick={() => (info = !info)} title={t('lightbox.info') + ' (I)'}><Icon name="info" /></button>
  </header>

  <div class="stages">
    <div class="side">
      <ZoomStage bind:this={left} item={detail.file} bind:scale bind:tx bind:ty testid="compare-left">
        {#snippet label()}<span class="badge neutral">{t('broken.broken_file')}</span>
          <span class="muted">{t('severity.' + detail.file.severity)}</span>{/snippet}
      </ZoomStage>
    </div>
    <div class="side">
      {#if cand}
        <ZoomStage item={cand} bind:scale bind:tx bind:ty testid="compare-right">
          {#snippet label()}<span class="badge {cand.rejected ? 'neutral' : 'original'}">{t('broken.candidate')}</span>
            <span class="sim {simClass(cand.similarity, minSimilarity)}" data-testid="similarity">{t(cand.method === 'bytes' ? 'broken.similarity_bytes' : 'broken.similarity', { p: pct(cand.similarity) })}</span>{/snippet}
        </ZoomStage>
      {:else}
        <div class="none"><Icon name="info" size={40} /><p>{t('broken.no_candidates')}</p>
          <p class="small muted">{t('broken.no_candidates_hint', { p: Math.round(minSimilarity * 100) })}</p></div>
      {/if}
    </div>
  </div>

  {#if info}
    <div class="infos">
      <div><div class="small muted reasons">{detail.file.integrity_detail || ''}</div><FileInfo file={detail.file} compact /></div>
      <div>{#if cand}<div class="small muted reasons">{cand.reasons.join(' · ')}</div><FileInfo file={cand} compact />{/if}</div>
    </div>
  {/if}

  <footer class="cands">
    {#each detail.candidates as c (c.id)}
      <button class="cand" class:active={c.id === chosen} class:rejected={c.rejected} onclick={() => (chosen = c.id)}
        title={c.reasons.join(' · ')}>
        <img src={thumbUrl(c)} alt="" />
        <div class="small"><span class="sim {simClass(c.similarity, minSimilarity)}" data-testid="cand-sim">{pct(c.similarity)}</span> {#if c.rejected}<span class="muted">· {t('broken.below')}</span>{/if}</div>
        <div class="path">{srcLabel(c.folder)}</div>
      </button>
    {:else}
      <span class="small muted">{t('broken.no_candidates')}</span>
    {/each}
    <span class="small muted explain">{t('broken.min_similarity', { p: Math.round(minSimilarity * 100) })}</span>
  </footer>
</div>

<style>
  .why-r { color: #bbb; max-width: 220px; line-height: 1.2; }
  .cv { position: fixed; inset: 0; z-index: 110; background: #0a0b0c; display: grid;
    grid-template-rows: auto minmax(0, 1fr) auto auto; }
  .bar { display: flex; align-items: center; gap: 10px; padding: 8px 12px; border-bottom: 1px solid var(--border); min-width: 0; flex-wrap: wrap; }
  .title { flex: 1; min-width: 160px; }
  .name { font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .icon-btn { color: #ddd; }
  .icon-btn.on { color: var(--ks-text); background: var(--ks-anthrazit); }
  .stages { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; min-height: 0; }
  .side { position: relative; min-width: 0; min-height: 0; }
  .none { height: 100%; display: grid; place-content: center; text-align: center; color: var(--muted); gap: 6px; padding: 20px; }
  .infos { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; padding: 12px 16px; background: var(--surface);
    border-top: 1px solid var(--border); max-height: 30vh; overflow-y: auto; }
  .reasons { margin-bottom: 6px; }
  .cands { display: flex; gap: 10px; overflow-x: auto; padding: 10px 12px; background: var(--surface-2); border-top: 1px solid var(--border); align-items: stretch; }
  .cand { flex: 0 0 150px; background: var(--surface); border: 2px solid var(--border); border-radius: var(--radius-sm); padding: 6px;
    text-align: left; cursor: pointer; color: var(--text); display: flex; flex-direction: column; gap: 3px; font: inherit; }
  .cand.active { border-color: var(--ks-text); }
  .cand.rejected { border-style: dashed; }
  .cand img { width: 100%; height: 84px; object-fit: cover; border-radius: 4px; }
  .cand .path { font-size: .7rem; }
  .explain { align-self: center; margin-left: auto; max-width: 280px; }
  @media (max-width: 820px) {
    .stages { grid-template-columns: 1fr; grid-template-rows: 1fr 1fr; }
    .infos { grid-template-columns: 1fr; }
  }
</style>
