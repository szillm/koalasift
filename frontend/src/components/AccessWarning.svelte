<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Folders and files with missing rights (found by the last listing / scan): instead of
  // leaving them out silently, list them with the reason and a chown command to copy.
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, toast } from '../lib/state.svelte.js'
  import { num } from '../lib/format.js'
  import { srcLabel } from '../lib/sources.svelte.js'
  import Icon from './Icon.svelte'

  let { version = 0 } = $props()
  let data = $state(null)
  let open = $state(false)

  $effect(() => {
    app.dataVersion; version
    api.get('/api/access').then((r) => (data = r)).catch(() => {})
  })

  async function copy(text) {
    try {
      await navigator.clipboard.writeText(text)
    } catch {
      // plain http: no clipboard API - fall back to a hidden text field
      const ta = document.createElement('textarea')
      ta.value = text
      ta.setAttribute('readonly', '')
      ta.style.position = 'fixed'; ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      let ok = false
      try { ok = document.execCommand('copy') } catch { ok = false }
      ta.remove()
      if (!ok) { toast(t('cleanup.copy_failed'), { kind: 'warn' }); return }
    }
    toast(t('cleanup.copied'), { kind: 'success' })
  }
  const skipped = $derived(data ? data.items.filter((x) => x.skipped).length : 0)
  const shown = $derived(data ? (open ? data.items : data.items.slice(0, 5)) : [])
</script>

{#if data?.total}
  <section class="card access" data-testid="access-warning" role="alert">
    <div class="head">
      <Icon name="warn" />
      <div class="title">
        <h2>{t('access.title', { n: num(data.total) })}</h2>
        <div class="small muted">{skipped ? t('access.sub_skipped', { n: num(skipped) }) : t(app.me?.nextcloud ? 'access.sub' : 'access.sub_folder')}</div>
      </div>
      <button class="btn" data-testid="access-copy-all" onclick={() => copy(data.script)}>
        <Icon name="copy" size={16} />{t('access.copy_all')}
      </button>
    </div>
    <ul class="list">
      {#each shown as it (it.path)}
        <li class="item" data-testid="access-item" data-path={it.path} data-skipped={it.skipped ? '1' : '0'}>
          <div class="line">
            <span class="badge" class:skip={it.skipped}>{it.skipped ? t('access.skipped') : t('access.foreign')}</span>
            <span class="path" title={it.host_path}>{srcLabel(it.path)}</span>
            {#if it.n}<span class="small muted">{t(it.kind === 'files' ? 'access.n_files' : 'access.n_below', { n: num(it.n) })}</span>{/if}
          </div>
          <div class="small reason" data-testid="access-reason">{it.reason}</div>
          <div class="cmd">
            <code data-testid="access-command">{it.command}</code>
            <button class="btn small" data-testid="access-copy" onclick={() => copy(it.command)} title={t('access.copy')}>
              <Icon name="copy" size={14} />
            </button>
          </div>
          {#if it.occ}
            <div class="small muted then">{t('access.then_occ')}</div>
            <div class="cmd"><code data-testid="access-occ">{it.occ}</code>
              <button class="btn small" onclick={() => copy(it.occ)} title={t('access.copy')}><Icon name="copy" size={14} /></button>
            </div>
          {/if}
        </li>
      {/each}
    </ul>
    {#if data.items.length > 5}
      <button class="btn ghost small" data-testid="access-more" onclick={() => (open = !open)}>
        {open ? t('access.less') : t('access.more', { n: num(data.items.length - 5) })}
      </button>
    {/if}
    <div class="small muted">{t('access.hint')}</div>
  </section>
{/if}

<style>
  .access { display: flex; flex-direction: column; gap: 10px; margin-bottom: 14px; border-color: var(--ks-anthrazit); }
  .head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .title { flex: 1; min-width: 220px; }
  .title h2 { margin: 0; font-size: 1.05rem; }
  .list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
  .item { padding: 8px 10px; border: 1px solid var(--border); border-radius: 10px; display: flex; flex-direction: column; gap: 4px; }
  .line { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .path { font-weight: 600; word-break: break-all; }
  .badge { font-size: .75rem; padding: 1px 8px; border-radius: 999px; background: var(--ks-surface); border: 1px solid var(--border); white-space: nowrap; }
  .badge.skip { background: rgba(220, 60, 60, .12); }
  .cmd { display: flex; align-items: center; gap: 6px; }
  .cmd code { flex: 1; min-width: 0; overflow-x: auto; white-space: nowrap; user-select: all; padding: 4px 8px; border-radius: 6px; background: var(--ks-surface); font-size: .8rem; }
  .then { margin-top: 2px; }
</style>
