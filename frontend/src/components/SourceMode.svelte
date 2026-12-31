<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Mode of a source: "Clean up" (decisions move files into the source's cleanup folder) or
  // "Preserve archive" (nothing in the source is moved, removed or deleted; decisions only
  // mark pictures as include / skip). Used in the source form and the setup assistant.
  import { t } from '../lib/i18n.js'
  import { cleanupDir } from '../lib/state.svelte.js'
  import Term from './Term.svelte'
  let { value = $bindable('cleanup'), testid = 'source-mode' } = $props()
</script>

<fieldset class="mode" data-testid={testid}>
  <legend><Term term="source_mode">{t('preserve.mode')}</Term></legend>
  {#each ['preserve', 'cleanup'] as m}
    <label class="opt" class:on={value === m}>
      <input type="radio" name={testid} value={m} bind:group={value} data-testid={`${testid}-${m}`} />
      <span><b>{t('preserve.mode_' + m)}</b><span class="small muted">{t('preserve.mode_' + m + '_help', { dir: cleanupDir() })}</span></span>
    </label>
  {/each}
</fieldset>

<style>
  .mode { border: 0; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 6px; }
  legend { padding: 0; margin-bottom: 4px; }
  .opt { display: flex; gap: 10px; align-items: flex-start; padding: 8px 10px; border: 1px solid var(--border); border-radius: 10px; cursor: pointer; }
  .opt.on { border-color: var(--accent, var(--text-2)); background: var(--surface-2); }
  .opt input { margin-top: 3px; }
  .opt > span { display: flex; flex-direction: column; gap: 2px; }
</style>
