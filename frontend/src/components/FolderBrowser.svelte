<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Folder browser for choosing the path of a source: only below the allowed areas.
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import Icon from './Icon.svelte'
  let { value = $bindable(''), onpick = null } = $props()
  let at = $state(null)
  let err = $state('')
  async function open(path) {
    err = ''
    try { at = await api.get('/api/fs/browse?path=' + encodeURIComponent(path || '')) } catch (e) { err = e.message }
  }
  $effect(() => { open(value && value.startsWith('/') ? value : '') })
  function choose() { value = at.path; onpick?.(at) }
</script>

<div class="fb" data-testid="folder-browser">
  <div class="where">
    <button class="btn small" disabled={!at?.path} onclick={() => open(at.parent ?? '')} data-testid="fb-up"><Icon name="left" size={16} />{t('sources.up')}</button>
    <span class="path cur" data-testid="fb-path">{at?.path || t('sources.areas')}</span>
    <button class="btn small primary" disabled={!at?.path} onclick={choose} data-testid="fb-choose">{t('sources.choose')}</button>
  </div>
  {#if err}<div class="small err" data-testid="fb-error">{err}</div>{/if}
  <div class="list">
    {#each at?.dirs || [] as d (d.path)}
      <button class="dir" onclick={() => open(d.path)} disabled={d.exists === false} data-testid="fb-dir">
        <Icon name="folder" size={18} /><span>{d.name}</span>
        {#if d.source}<span class="tag">{t('sources.used_by', { name: d.source })}</span>{/if}
      </button>
    {:else}
      <div class="small muted">{at ? t('sources.no_subdirs') : ''}</div>
    {/each}
  </div>
  {#if at?.is_nextcloud}<div class="small muted">{t('sources.looks_nc', { users: at.nc_users.join(', ') })}</div>{/if}
</div>

<style>
  .fb { display: flex; flex-direction: column; gap: 8px; }
  .where { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .where .path { min-width: 0; overflow-wrap: anywhere; }
  .cur { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .list { max-height: 260px; overflow-y: auto; border: 1px solid var(--border); border-radius: 10px; padding: 4px; }
  .dir { display: flex; align-items: center; gap: 8px; width: 100%; text-align: left; padding: 7px 10px; background: none; border: none;
    border-radius: 8px; color: var(--text); cursor: pointer; }
  .dir:hover { background: var(--surface-2); }
  .tag { margin-left: auto; font-size: .72rem; color: var(--muted); }
  .err { color: var(--ks-text); background: rgba(220, 60, 60, .12); padding: 6px 10px; border-radius: 8px; }
</style>
