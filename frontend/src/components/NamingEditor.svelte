<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // File names of exported copies (album export and curated library): ready-made patterns, own template with
  // placeholders, numbering, date format, separator, lower case extension, missing capture date.
  // Live preview with the first five real names (previewUrl gets { naming } by POST). Only the
  // copies are named like this, never the originals.
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  let { value = $bindable(), previewUrl, testid = 'naming' } = $props()

  const PRESETS = ['original', 'nr_original', 'datetime_original', 'datetime', 'album_nr', 'nr_date', 'custom']
  const TOKENS = ['nr', 'original', 'date', 'time', 'year', 'month', 'day', 'album', 'event', 'place', 'person', 'camera']
  const DEFAULT = { preset: 'original', template: '', numbering: 'order', start: 1, digits: 3, date_fmt: 'ymd', sep: '_', lower_ext: false, no_date: 'mtime' }
  if (!value) value = { ...DEFAULT }
  else value = { ...DEFAULT, ...value }

  let preview = $state(null)
  let err = $state('')
  let timer
  $effect(() => {
    const body = { naming: { ...value } }
    clearTimeout(timer)
    timer = setTimeout(async () => {
      try { preview = await api.post(previewUrl, body); err = '' } catch (e) { err = e.message; preview = null }
    }, 250)
    return () => clearTimeout(timer)
  })
  const usesNr = $derived(value.preset === 'custom' ? /\{(nr|Nr)\}/.test(value.template) : ['nr_original', 'album_nr', 'nr_date'].includes(value.preset))
  const usesDate = $derived(value.preset === 'custom' ? /\{(date|time|year|month|day|Datum|Uhrzeit|Jahr|Monat|Tag)\}/.test(value.template)
    : ['datetime_original', 'datetime', 'nr_date'].includes(value.preset))
  function addToken(k) { value.template = (value.template || '') + (value.template && !/[_\- ]$/.test(value.template) ? value.sep : '') + '{' + k + '}' }
</script>

<div class="naming" data-testid={testid}>
  <div class="small muted">{t('naming.hint')}</div>
  <div class="grid">
    <label class="field">{t('naming.preset')}
      <select bind:value={value.preset} data-testid="naming-preset">
        {#each PRESETS as p}<option value={p}>{t('naming.preset_' + p)}</option>{/each}
      </select></label>
    {#if value.preset === 'custom'}
      <label class="field wide">{t('naming.template')}
        <input type="text" bind:value={value.template} placeholder={'{nr}_{date}_{original}'} data-testid="naming-template" /></label>
      <div class="tokens wide" data-testid="naming-tokens">
        {#each TOKENS as k}<button type="button" class="chip" onclick={() => addToken(k)} title={t('naming.tok_' + k)}>{'{' + k + '}'}</button>{/each}
      </div>
    {/if}
    {#if usesNr}
      <label class="field">{t('naming.numbering')}
        <select bind:value={value.numbering} data-testid="naming-numbering">
          <option value="order">{t('naming.by_order')}</option><option value="date">{t('naming.by_date')}</option>
        </select></label>
      <label class="field">{t('naming.start')}<input type="number" min="0" bind:value={value.start} data-testid="naming-start" /></label>
      <label class="field">{t('naming.digits')}
        <select bind:value={value.digits} data-testid="naming-digits">
          {#each [2, 3, 4] as d}<option value={d}>{'0'.repeat(d - 1) + '1'}</option>{/each}
        </select></label>
    {/if}
    {#if usesDate}
      <label class="field">{t('naming.date_fmt')}
        <select bind:value={value.date_fmt} data-testid="naming-date-fmt">
          <option value="ymd">2023-05-12</option><option value="dmy">12-05-2023</option><option value="compact">20230512</option>
        </select></label>
      <label class="field">{t('naming.no_date')}
        <select bind:value={value.no_date} data-testid="naming-no-date">
          <option value="mtime">{t('naming.no_date_mtime')}</option><option value="original">{t('naming.no_date_original')}</option>
        </select></label>
    {/if}
    {#if value.preset !== 'original' && value.preset !== 'custom'}
      <label class="field">{t('naming.sep')}
        <select bind:value={value.sep} data-testid="naming-sep">
          <option value="_">_ {t('naming.sep_underscore')}</option><option value="-">- {t('naming.sep_dash')}</option><option value=" ">{t('naming.sep_space')}</option>
        </select></label>
    {/if}
    <label class="row check"><input type="checkbox" bind:checked={value.lower_ext} data-testid="naming-lower" />{t('naming.lower_ext')}</label>
  </div>
  {#if err}<div class="small err" data-testid="naming-error">{err}</div>{/if}
  {#if preview}
    <div class="prev" data-testid="naming-preview">
      <div class="small muted">{t('naming.preview', { n: preview.items.length })}</div>
      <ul class="mono small">
        {#each preview.items as it}
          <li data-testid="naming-preview-item" class:conflict={it.conflict}><span class="muted">{it.original}</span> → <b>{it.name}</b>
            {#if it.conflict}<span class="badge warn" data-testid="naming-conflict">{t('naming.conflict')}</span>{/if}</li>
        {:else}<li class="muted">{t('naming.preview_empty')}</li>{/each}
      </ul>
      {#if preview.changed}<div class="small warnbox" data-testid="naming-changed">{t('naming.changed')}</div>{/if}
    </div>
  {/if}
</div>

<style>
  .naming { display: flex; flex-direction: column; gap: 8px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(190px, 100%), 1fr)); gap: 8px 12px; align-items: end; }
  .wide { grid-column: 1 / -1; }
  .field { display: flex; flex-direction: column; gap: 4px; font-size: .85rem; color: var(--text-2); }
  .tokens { display: flex; flex-wrap: wrap; gap: 6px; }
  .chip { font: inherit; font-size: .78rem; font-family: ui-monospace, monospace; border: 1px solid var(--border); background: var(--surface-2);
    color: var(--text); border-radius: 999px; padding: 2px 8px; cursor: pointer; }
  .prev ul { margin: 4px 0 0; padding-left: 18px; }
  .conflict b { color: var(--warn, #c80); }
  .warnbox { padding: 6px 10px; border-radius: 8px; background: rgba(220, 160, 0, .12); }
  .err { color: var(--danger, #c33); }
</style>
