<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Topbar: filter every view by source (only shown with more than one source).
  import { t } from '../lib/i18n.js'
  import { app } from '../lib/state.svelte.js'
  import { sourceFilter, setSource } from '../lib/sources.svelte.js'
  const libs = $derived(app.me?.libraries || [])
  // a remembered filter for a source that no longer exists is dropped
  $effect(() => {
    if (app.me && sourceFilter.prefix !== null && !libs.some((l) => l.prefix === sourceFilter.prefix)) setSource(null)
  })
</script>

{#if libs.length > 1}
  <label class="sf" class:on={sourceFilter.prefix !== null} title={t('sources.filter_hint')}>
    <select value={sourceFilter.prefix ?? '*'} onchange={(e) => setSource(e.currentTarget.value === '*' ? null : e.currentTarget.value)}
      data-testid="source-filter">
      <option value="*">{t('sources.all')}</option>
      {#each libs as l (l.prefix)}<option value={l.prefix}>{l.name}{l.online ? '' : ' · ' + t('sources.offline')}</option>{/each}
    </select>
  </label>
{/if}

<style>
  .sf select { border-radius: 999px; padding: 5px 12px; background: var(--surface); border: 1px solid var(--border); color: var(--text-2);
    font-size: .88rem; max-width: 220px; }
  .sf.on select { border-color: var(--ks-anthrazit); color: var(--text); background: var(--ks-surface); }
</style>
