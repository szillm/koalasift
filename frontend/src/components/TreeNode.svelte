<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { bytes, num } from '../lib/format.js'
  import { folderLink } from '../lib/router.svelte.js'
  import Icon from './Icon.svelte'
  import TreeNode from './TreeNode.svelte'

  let { node, depth = 0, hideEmpty, version, onchange } = $props()
  let open = $state(depth === 0)
  let children = $state(null)

  async function load() {
    const r = await api.get(`/api/tree?path=${encodeURIComponent(node.path)}`)
    children = r.items
  }
  $effect(() => {
    version
    if (open) load()
  })

  async function toggleInclude() {
    await api.post('/api/folders/toggle', { path: node.path })
    onchange()
  }
  async function setRole(role) {
    const next = node.rule_role === role ? null : role
    await api.post('/api/folders/rule', { path: node.path, role: next })
    onchange()
  }
  const visibleChildren = $derived(children ? children.filter((c) => !hideEmpty || c.n_total > 0) : [])
</script>

<div class="node" style={`--d:${depth}`}>
  <div class="line" class:inc={node.included}>
    <button class="exp" class:open class:hidden={!node.n_subdirs} onclick={() => (open = !open)} aria-label={t('folders.expand')}><Icon name="chevron" size={18} /></button>
    <input type="checkbox" checked={node.included} indeterminate={!node.included && node.partial} onchange={toggleInclude}
      title={node.rule_mode ? (node.rule_mode === 'include' ? t('folders.included') : t('folders.excluded')) : t('folders.inherited')} />
    <button class="name" onclick={() => (open = !open)} class:explicit={!!node.rule_mode}>{node.source_root ? node.source : node.name}</button>
    {#if node.source_root && !node.online}<span class="badge neutral" data-testid="tree-offline">{t('sources.offline')}</span>{/if}
    {#if node.rule_mode === 'exclude'}<span class="badge excluded">{t('common.role.excluded')}</span>{/if}
    <span class="spacer"></span>
    <span class="stat">{num(node.n_total)} <span class="muted">{t('common.images')}</span></span>
    <span class="stat muted">{bytes(node.bytes_total)}</span>
    <span class="stat scanned" class:full={node.scanned > 0 && node.scanned >= node.n_total}>{node.scanned ? t('folders.scanned', { n: num(node.scanned) }) : ''}</span>
    <div class="roles" title={t('folders.role_title')}>
      <button class:active={node.role === 'original'} class:explicit={node.rule_role === 'original'} onclick={() => setRole('original')}>{t('common.role.original')}</button>
      <button class:active={node.role === 'backup'} class:explicit={node.rule_role === 'backup'} class:backup={node.role === 'backup'} onclick={() => setRole('backup')}>{t('common.role.backup')}</button>
    </div>
    <a class="icon-btn open-link" href={folderLink(node.path)} title={t('folders.open')}><Icon name="image" size={18} /></a>
  </div>
  {#if open && children}
    {#each visibleChildren as c (c.path)}
      <TreeNode node={c} depth={depth + 1} {hideEmpty} {version} {onchange} />
    {/each}
  {/if}
</div>

<style>
  .line { display: flex; align-items: center; gap: 8px; padding: 5px 10px 5px calc(8px + var(--d) * 22px); border-radius: var(--radius-sm); min-height: 40px; }
  .line:hover { background: var(--surface-2); }
  .exp { border: none; background: none; color: var(--muted); cursor: pointer; padding: 2px; display: grid; place-items: center; transition: transform .15s; }
  .exp.open { transform: rotate(90deg); }
  .exp.hidden { visibility: hidden; }
  .name { border: none; background: none; color: var(--text-2); font: inherit; cursor: pointer; text-align: left; padding: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 40vw; }
  .inc .name { color: var(--text); }
  .name.explicit { font-weight: 600; }
  .stat { font-size: .84rem; white-space: nowrap; min-width: 70px; text-align: right; }
  .scanned { color: var(--muted); min-width: 110px; }
  .scanned.full { color: var(--ks-text); }
  .roles { display: flex; background: var(--bg-2); border-radius: 999px; padding: 2px; border: 1px solid var(--border); }
  .roles button { border: none; background: none; color: var(--muted); font: inherit; font-size: .76rem; padding: 3px 9px; border-radius: 999px; cursor: pointer; opacity: .7; }
  .roles button.active { background: var(--ks-role-original-bg); color: var(--ks-role-original-fg); opacity: .8; }
  .roles button.active.backup { background: var(--ks-role-backup-bg); color: var(--ks-role-backup-fg); }
  .roles button.explicit { opacity: 1; font-weight: 600; }
  .open-link { width: 30px; height: 30px; }
  @media (max-width: 820px) {
    .stat.muted, .scanned { display: none; }
    .name { max-width: 34vw; }
  }
  /* phone layout: smaller indent, the row wraps instead of running off the screen */
  :global(html.ks-phone) .line { flex-wrap: wrap; row-gap: 2px; padding-left: calc(4px + min(var(--d), 6) * 12px); }
  :global(html.ks-phone) .stat { min-width: 0; }
  :global(html.ks-phone) .spacer { flex: 1 1 0; }
</style>
