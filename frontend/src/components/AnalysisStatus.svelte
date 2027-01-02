<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Per analysis: on/off, how far (x of y pictures), last run. Overview (compact) and statistics.
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app } from '../lib/state.svelte.js'
  import { num, relTime } from '../lib/format.js'
  let { compact = false, testid = 'analysis-status' } = $props()
  let d = $state(null)
  $effect(() => { app.dataVersion; api.get('/api/analysis').then((r) => (d = r)).catch(() => {}) })
  function pct(g) { return g.total ? Math.min(100, Math.round((g.done / g.total) * 100)) : null }
  function txt(g) {
    if (g.total == null) return t('analysis.progress_nototal', { done: num(g.done) })
    return t(g.unit === 'videos' ? 'analysis.progress_videos' : g.unit === 'events' ? 'analysis.progress_events' : 'analysis.progress',
      { done: num(g.done), total: num(g.total) })
  }
</script>

<section class="card block" data-testid={testid}>
  <div class="row head"><h2>{t('analysis.status_title')}</h2><span class="spacer"></span><a class="small" href="#/settings?analysis=base">{t('analysis.to_settings')}</a></div>
  {#if d}
    <div class="grid" class:compact>
      {#each d.parts as p (p.id)}
        {@const g = p.progress}
        <div class="item" class:off={!p.any_on} data-testid={`astat-${p.id}`}>
          <div class="row"><b>{t('analysis.name.' + p.id)}</b><span class="spacer"></span>
            <span class="badge" class:neutral={!p.any_on} data-testid={`astat-${p.id}-state`}>{p.any_on ? t('analysis.state_on') : t('analysis.state_off')}</span></div>
          {#if pct(g) != null}<div class="progress"><div style={`width:${pct(g)}%`}></div></div>{/if}
          <div class="small muted">{txt(g)}</div>
          {#if !compact}<div class="small muted">{t('analysis.last_run', { when: p.last_run ? relTime(p.last_run) : t('analysis.never') })}</div>{/if}
        </div>
      {/each}
    </div>
  {/if}
</section>

<style>
  .head { align-items: baseline; }
  .head h2 { margin: 0; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(230px, 100%), 1fr)); gap: 10px; margin-top: 10px; }
  .item { border: 1px solid var(--border); border-radius: 10px; padding: 8px 10px; display: flex; flex-direction: column; gap: 4px; min-width: 0; }
  .item.off { opacity: .6; }
  .progress { height: 5px; }
</style>
