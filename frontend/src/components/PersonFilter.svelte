<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Topbar control: pick a person to filter every image view, or clear the filter.
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { personFilter, setPerson } from '../lib/person.svelte.js'
  import Icon from './Icon.svelte'

  let open = $state(false)
  let list = $state([])
  let q = $state('')
  async function toggle() {
    open = !open
    if (open) list = (await api.get('/api/persons?min_images=1')).items
  }
  const shown = $derived(list.filter((p) => !q || (p.name || '').toLowerCase().includes(q.toLowerCase())).slice(0, 60))
  function pick(p) { setPerson(p); open = false; q = '' }
</script>

<div class="pf" data-testid="person-filter">
  {#if personFilter.id}
    <span class="chip on"><Icon name="people" size={16} />{personFilter.name}
      <button class="x" onclick={() => setPerson(null)} aria-label={t('people.filter_clear')} title={t('people.filter_clear')}>×</button></span>
  {:else}
    <button class="chip" onclick={toggle} title={t('people.filter_hint')}><Icon name="people" size={16} />{t('people.filter')}</button>
  {/if}
  {#if open}
    <div class="menu card" role="listbox">
      <input placeholder={t('people.search')} bind:value={q} />
      <div class="opts">
        {#each shown as p (p.id)}
          <button class="opt" onclick={() => pick(p)}>
            <img src={`/api/face/${p.cover_face}.webp`} alt="" />
            <span class="grow">{p.name || t('people.unnamed')}</span><span class="muted small">{p.images}</span>
          </button>
        {:else}
          <div class="small muted pad">{t('people.none')}</div>
        {/each}
      </div>
    </div>
    <div class="shade" role="presentation" onclick={() => (open = false)}></div>
  {/if}
</div>

<style>
  .pf { position: relative; }
  .chip { display: inline-flex; align-items: center; gap: 6px; height: 34px; padding: 0 12px; border-radius: 999px; border: 1px solid var(--border);
    background: var(--surface); color: var(--text-2); font: inherit; font-size: .85rem; cursor: pointer; white-space: nowrap; }
  .chip.on { background: var(--ks-anthrazit); color: var(--ks-text); border-color: var(--ks-muted); cursor: default; }
  .x { border: none; background: none; color: inherit; font-size: 1.1rem; cursor: pointer; padding: 0 0 0 4px; }
  .menu { position: absolute; right: 0; top: 40px; width: 280px; z-index: 40; padding: 8px; display: flex; flex-direction: column; gap: 6px; }
  .opts { max-height: 360px; overflow-y: auto; display: flex; flex-direction: column; }
  .opt { display: flex; align-items: center; gap: 10px; padding: 6px; border: none; background: none; color: var(--text); font: inherit; text-align: left; border-radius: 8px; cursor: pointer; }
  .opt:hover { background: var(--surface-2); }
  .opt img { width: 32px; height: 32px; border-radius: 50%; object-fit: cover; background: var(--surface-2); }
  .pad { padding: 8px; }
  .shade { position: fixed; inset: 0; z-index: 39; }
  @media (max-width: 600px) { .chip { font-size: 0; gap: 0; padding: 0 9px; } .chip.on { font-size: .8rem; gap: 4px; } }
</style>
