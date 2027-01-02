<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Statistics: library, progress (with history) and installation (sizes, container memory/CPU).
  import AnalysisStatus from '../components/AnalysisStatus.svelte'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, confirmDialog, toast } from '../lib/state.svelte.js'
  import { bytes, num, tsToDateTime } from '../lib/format.js'
  import Icon from '../components/Icon.svelte'

  let s = $state(null)
  async function load(fresh = false) {
    try { s = await api.get('/api/statistics' + (fresh ? '?fresh=1' : '')) } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  $effect(() => { app.dataVersion; load() })
  const pct = (v) => `${Math.round((v || 0) * 1000) / 10} %`
  async function clearCache() {
    const ok = await confirmDialog(t('stats.clear'), t('stats.clear_confirm'), { okLabel: t('stats.clear') })
    if (!ok) return
    try {
      const r = await api.post('/api/statistics/clear-cache', {})
      toast(t('stats.cleared', { size: bytes(r.freed) }), { kind: 'success' })
      load(true)
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  // index upkeep: entries whose file is gone (checked on demand), own data backup
  let orph = $state(null)
  let checkingO = $state(false)
  let sb = $state(null)
  $effect(() => { app.dataVersion; api.get('/api/selfbackup').then((r) => (sb = r)).catch(() => {}) })
  async function checkOrphans() {
    checkingO = true
    try { orph = await api.get('/api/orphans') } catch (e) { toast(e.message, { kind: 'error' }) } finally { checkingO = false }
  }
  async function cleanOrphans() {
    const ok = await confirmDialog(t('stats.orph_clean'), t('stats.orph_confirm', { n: num(orph.n) }), { okLabel: t('stats.orph_clean') })
    if (!ok) return
    try {
      const r = await api.post('/api/orphans/clean', {})
      toast(t('stats.orph_done', { n: num(r.marked) }), { kind: 'success' })
      orph = null
      app.dataVersion++
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  // history: small bars for the files and of what was sorted out
  const hist = $derived(s?.progress?.history || [])
  const hmax = $derived(Math.max(1, ...hist.map((h) => h.files || 0)))
</script>

<div class="page" data-testid="stats-page">
  <div class="page-head"><div><h1>{t('nav.stats')}</h1><div class="sub">{t('stats.sub')}</div></div>
    <button class="btn" onclick={() => load(true)} data-testid="stats-refresh"><Icon name="refresh" size={18} />{t('stats.refresh')}</button>
  </div>
  {#if !s}
    <div class="empty">{t('common.loading')}</div>
  {:else}
    {@const L = s.library.total}
    <section class="card block" data-testid="stats-library">
      <h2>{t('stats.library')}</h2>
      <div class="tiles">
        <div class="tile"><b data-testid="stats-images">{num(L.images)}</b><span>{t('stats.images')}</span></div>
        <div class="tile"><b data-testid="stats-videos">{num(L.videos)}</b><span>{t('stats.videos')}</span></div>
        <div class="tile"><b>{bytes(L.bytes)}</b><span>{t('stats.size')}</span></div>
        <div class="tile"><b data-testid="stats-reviewed">{pct(L.reviewed_share)}</b><span>{t('stats.reviewed', { n: num(L.reviewed) })}</span></div>
        <div class="tile"><b>{num(L.exact_dupes)}</b><span>{t('stats.dupes')}</span></div>
        <div class="tile"><b>{num(L.similar_pairs)}</b><span>{t('stats.similar')}</span></div>
        <div class="tile"><b>{num(L.broken)}</b><span>{t('stats.broken', { n: num(L.suspect) })}</span></div>
        <div class="tile"><b>{num(L.basket_remove + L.basket_keep)}</b><span>{t('stats.basket')}</span></div>
      </div>
      <table class="tbl" data-testid="stats-sources">
        <thead><tr><th>{t('stats.source')}</th><th>{t('stats.images')}</th><th>{t('stats.videos')}</th><th>{t('stats.size')}</th></tr></thead>
        <tbody>{#each s.library.sources as src}<tr><td>{src.name}</td><td>{num(src.images)}</td><td>{num(src.videos)}</td><td>{bytes(src.bytes)}</td></tr>{/each}</tbody>
      </table>
    </section>
    <section class="card block" data-testid="stats-progress">
      <h2>{t('stats.progress')}</h2>
      <div class="tiles">
        <div class="tile"><b data-testid="stats-moved">{num(s.progress.moved)}</b><span>{t('stats.moved')}</span></div>
        <div class="tile"><b>{bytes(s.progress.moved_bytes)}</b><span>{t('stats.saved')}</span></div>
        <div class="tile"><b>{num(s.progress.replaced)}</b><span>{t('stats.replaced')}</span></div>
        <div class="tile"><b>{num(s.progress.undone)}</b><span>{t('stats.undone')}</span></div>
      </div>
      {#if hist.length}
        <div class="small muted">{t('stats.history')}</div>
        <div class="bars" data-testid="stats-history" role="img" aria-label={t('stats.history')}>
          {#each hist as h}
            <div class="bar" style={`height:${Math.max(2, (h.files / hmax) * 100)}%`} title={`${h.day}: ${num(h.files)} · ${t('stats.moved')} ${num(h.moved)}`}></div>
          {/each}
        </div>
      {/if}
    </section>
    <AnalysisStatus testid="stats-analysis" />
    <section class="card block" data-testid="stats-upkeep">
      <h2>{t('stats.upkeep')}</h2>
      <div class="small muted">{t('stats.orph_hint')}</div>
      {#if orph}
        <div data-testid="stats-orphans"><b>{t('stats.orph_n', { n: num(orph.n) })}</b>
          {#each Object.entries(orph.per_source) as [name, n]}<span class="small muted"> · {name}: {num(n)}</span>{/each}
          {#if !orph.complete}<span class="small muted"> · {t('stats.orph_partial')}</span>{/if}</div>
        <div class="small muted">{t('stats.orph_counts', { p: num(orph.counts.present), m: num(orph.counts.missing), v: num(orph.counts.moved) })}</div>
      {/if}
      <div class="row">
        <button class="btn" onclick={checkOrphans} disabled={checkingO} data-testid="stats-orph-check">{checkingO ? t('common.loading') : t('stats.orph_check')}</button>
        {#if orph?.n}<button class="btn primary" onclick={cleanOrphans} data-testid="stats-orph-clean">{t('stats.orph_clean')}</button>{/if}
      </div>
      {#if sb}
        <div class="small" data-testid="stats-own-backup">{t('stats.own_backup')}: {sb.last ? tsToDateTime(sb.last) : t('stats.own_backup_none')}
          · <a href="#/diagnose">{t('nav.diagnose')}</a></div>
      {/if}
    </section>
    <section class="card block" data-testid="stats-install">
      <h2>{t('stats.install')}</h2>
      <table class="tbl">
        <tbody>
          <tr><td>{t('stats.index_db')}</td><td>{bytes(s.install.index_db)}</td></tr>
          <tr><td>{t('stats.state_db')}</td><td>{bytes(s.install.state_db)}</td></tr>
          <tr><td>{t('stats.thumbs')}</td><td>{bytes(s.install.thumbs)}</td></tr>
          <tr><td>{t('stats.previews')}</td><td data-testid="stats-previews">{bytes(s.install.previews)}</td></tr>
          <tr><td>{t('stats.models')}</td><td>{bytes(s.install.models)}</td></tr>
          <tr><td>{t('stats.cache')}</td><td>{bytes(s.install.cache)}</td></tr>
          <tr><td>{t('stats.logs')}</td><td>{bytes(s.install.logs)}</td></tr>
          {#if s.install.replaced != null}<tr><td><a href="#/cleanup">{t('stats.replaced')}</a></td><td data-testid="stats-replaced">{bytes(s.install.replaced)}</td></tr>{/if}
        </tbody>
      </table>
      {#each Object.entries(s.install.containers || {}) as [name, c]}
        <div class="small" data-testid={`stats-container-${name}`}>{t('stats.container_' + name)}: {bytes(c.memory)}{#if c.memory_max} / {bytes(c.memory_max)}{/if}
          {#if c.cpu_percent != null} · CPU {c.cpu_percent} %{/if}</div>
      {/each}
      {#if !Object.keys(s.install.containers || {}).length}<div class="small muted">{t('stats.no_containers')}</div>{/if}
      <div class="small muted">{t('stats.docker_hint')}</div>
      <div class="row"><button class="btn" onclick={clearCache} data-testid="stats-clear"><Icon name="cleanup" size={18} />{t('stats.clear')}</button>
        <span class="small muted">{t('stats.clear_hint')}</span></div>
    </section>
  {/if}
</div>

<style>
  .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; margin: 8px 0 14px; }
  .tile { background: var(--bg-2); border-radius: 10px; padding: 10px 12px; display: flex; flex-direction: column; gap: 2px; }
  .tile b { font-size: 1.3rem; }
  .tile span { font-size: .8rem; color: var(--muted); }
  .tbl { width: 100%; border-collapse: collapse; font-size: .9rem; margin: 6px 0; }
  .tbl td, .tbl th { padding: 4px 8px; border-bottom: 1px solid var(--line, #333); text-align: left; }
  .bars { display: flex; align-items: flex-end; gap: 2px; height: 90px; margin: 6px 0 4px; }
  .bar { flex: 1; min-width: 3px; max-width: 18px; background: var(--accent, #4a8); border-radius: 2px 2px 0 0; }
  .row { display: flex; gap: 10px; align-items: center; margin-top: 10px; }
</style>
