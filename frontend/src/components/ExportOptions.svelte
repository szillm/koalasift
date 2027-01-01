<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Export options of the copies (album export and curated library): ready-made choices "Original",
  // "Bilderrahmen/Fernseher", "Teilen" or own: HEIC -> JPEG with quality, long edge, without GPS
  // or without all metadata except date and orientation. Originals are never changed.
  import { t } from '../lib/i18n.js'
  let { value = $bindable(), testid = 'exportopts' } = $props()
  const PRESETS = {
    original: { heic_jpeg: false, quality: 92, max_edge: 0, strip_gps: false, strip_all: false },
    frame: { heic_jpeg: true, quality: 90, max_edge: 3840, strip_gps: false, strip_all: false },
    share: { heic_jpeg: true, quality: 85, max_edge: 1920, strip_gps: true, strip_all: false },
  }
  const EDGES = [0, 3840, 2560, 1920]
  if (!value) value = { preset: 'original', ...PRESETS.original }
  function pick(p) { value = p === 'custom' ? { ...value, preset: 'custom' } : { preset: p, ...PRESETS[p] } }
  function edit(k, v) { value = { ...value, [k]: v, preset: 'custom' } }
</script>

<div class="eo" data-testid={testid}>
  <div class="small muted">{t('exportopts.hint')}</div>
  <div class="row wrap ready">
    {#each ['original', 'frame', 'share', 'custom'] as p}
      <button type="button" class="chip" class:active={value.preset === p} onclick={() => pick(p)} data-testid={`eo-preset-${p}`}>{t('exportopts.preset_' + p)}</button>
    {/each}
  </div>
  <div class="grid">
    <label class="row"><input type="checkbox" checked={value.heic_jpeg} onchange={(e) => edit('heic_jpeg', e.target.checked)} data-testid="eo-heic" />{t('exportopts.heic_jpeg')}</label>
    <label class="field">{t('exportopts.quality')}
      <input type="number" min="50" max="100" value={value.quality} onchange={(e) => edit('quality', +e.target.value)} data-testid="eo-quality" /></label>
    <label class="field">{t('exportopts.max_edge')}
      <select value={value.max_edge} onchange={(e) => edit('max_edge', +e.target.value)} data-testid="eo-edge">
        {#each EDGES as e}<option value={e}>{e ? t('exportopts.edge_px', { n: e }) : t('exportopts.edge_original')}</option>{/each}
      </select></label>
    <label class="row"><input type="checkbox" checked={value.strip_gps} disabled={value.strip_all} onchange={(e) => edit('strip_gps', e.target.checked)} data-testid="eo-gps" />{t('exportopts.strip_gps')}</label>
    <label class="row"><input type="checkbox" checked={value.strip_all} onchange={(e) => edit('strip_all', e.target.checked)} data-testid="eo-all" />{t('exportopts.strip_all')}</label>
  </div>
  <div class="small muted">{t('exportopts.note')}</div>
</div>

<style>
  .eo { display: flex; flex-direction: column; gap: 10px; }
  .ready { gap: 6px; }
  .chip { border: 1px solid var(--border); background: var(--surface); color: var(--text-2); border-radius: 999px; padding: 4px 12px; cursor: pointer; font: inherit; font-size: .88rem; }
  .chip.active { background: var(--ks-surface); color: var(--text); border-color: var(--ks-anthrazit); font-weight: 600; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(220px, 100%), 1fr)); gap: 8px 16px; align-items: center; }
  .field { display: flex; flex-direction: column; gap: 4px; font-size: .9rem; }
  .row { gap: 8px; align-items: center; font-size: .9rem; }
  input[type=number] { width: 90px; }
</style>
