<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // "How it works": what KoalaSift does, the flow, what is stored and what never happens, modes
  // and dry run, undo and journal, local models, and the privacy section with EVERY connection
  // to another computer (with its switch or state). Also: restart the tour, shortcut overview.
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, cleanupDir } from '../lib/state.svelte.js'
  import { route } from '../lib/router.svelte.js'
  import { tsToDateTime } from '../lib/format.js'
  import Icon from '../components/Icon.svelte'

  let conns = $state(null)
  $effect(() => { api.get('/api/privacy').then((r) => (conns = r.connections)).catch(() => {}) })
  $effect(() => {
    if (route.params.s) setTimeout(() => document.getElementById('help-' + route.params.s)?.scrollIntoView({ behavior: 'smooth' }), 200)
  })
  const FLOW = ['scan', 'review', 'basket', 'apply']
  const SWITCH = { settings: '#/settings', map: '#/map', sources: '#/settings', albums: '#/albums' }
</script>

<div class="page help" data-testid="help-page">
  <div class="page-head">
    <div class="grow"><h1>{t('help.title')}</h1><div class="sub">{t('help.sub')}</div></div>
    <button class="btn" onclick={() => (app.tour = true)} data-testid="help-tour"><Icon name="play" size={18} />{t('help.tour')}</button>
    <button class="btn" onclick={() => (app.shortcuts = true)} data-testid="help-keys">?  {t('help.keys')}</button>
  </div>

  <section class="card block" id="help-what" data-testid="help-what">
    <h2>{t('help.what_title')}</h2>
    <p>{t('help.what')}</p>
  </section>

  <section class="card block" id="help-flow" data-testid="help-flow">
    <h2>{t('help.flow_title')}</h2>
    <svg class="flow" viewBox="0 0 760 90" role="img" aria-label={t('help.flow_title')}>
      {#each FLOW as f, i}
        <g transform={`translate(${i * 190 + 6}, 14)`}>
          <rect width="160" height="58" rx="12" class="box" />
          <text x="80" y="26" text-anchor="middle" class="num">{i + 1}</text>
          <text x="80" y="46" text-anchor="middle" class="lbl">{t('help.flow_' + f)}</text>
          {#if i < FLOW.length - 1}<path d="M166 29 L184 29 M178 23 L184 29 L178 35" class="arrow" />{/if}
        </g>
      {/each}
    </svg>
    <ol class="steps">{#each FLOW as f}<li><b>{t('help.flow_' + f)}</b> – {t('help.flow_' + f + '_text')}</li>{/each}</ol>
  </section>

  <section class="card block" id="help-data" data-testid="help-data">
    <h2>{t('help.data_title')}</h2>
    <div class="two">
      <div><h3>{t('help.stores_title')}</h3><ul>{#each [1, 2, 3, 4, 5] as i}<li>{t('help.stores_' + i)}</li>{/each}</ul></div>
      <div><h3>{t('help.never_title')}</h3><ul class="never">{#each [1, 2, 3, 4, 5] as i}<li>{t('help.never_' + i)}</li>{/each}</ul></div>
    </div>
  </section>

  <section class="card block" id="help-modes" data-testid="help-modes">
    <h2>{t('help.modes_title')}</h2>
    <div class="two">
      <div class="mode"><h3>{t('workmode.cleanup')}</h3><p>{t('help.mode_cleanup')}</p></div>
      <div class="mode"><h3>{t('workmode.preserve')}</h3><p>{t('help.mode_preserve')}</p></div>
    </div>
    <p><b>{t('help.dry_title')}</b> {t('help.dry')}</p>
  </section>

  <section class="card block" id="help-undo" data-testid="help-undo">
    <h2>{t('help.undo_title')}</h2>
    <p>{t('help.undo')}</p>
  </section>

  <section class="card block" id="help-models" data-testid="help-models">
    <h2>{t('help.models_title')}</h2>
    <ul>{#each ['faces', 'clip', 'ocr', 'geo'] as m}<li><b>{t('help.model_' + m)}</b> – {t('help.model_' + m + '_text')}</li>{/each}</ul>
    <p class="small muted">{t('help.models_local')}</p>
  </section>

  <section class="card block" id="help-analysis" data-testid="help-analysis">
    <h2>{t('help.analysis_title')}</h2>
    <p>{t('help.analysis_intro')}</p>
    <ul>{#each ['base', 'exact', 'similar', 'broken', 'failed', 'junk', 'sensitive', 'ocr', 'faces', 'clip', 'places', 'dates', 'video'] as a}
      <li><b>{t('analysis.name.' + a)}</b> – {t('analysis.desc.' + a)}</li>{/each}</ul>
    <ul>{#each [1, 2, 3, 4] as i}<li>{t('help.analysis_' + i)}</li>{/each}</ul>
    <p class="small"><a href="#/settings?analysis=base">{t('analysis.to_settings')}</a></p>
  </section>

  <section class="card block" id="help-replace" data-testid="help-replace">
    <h2>{t('help.replace_title')}</h2>
    <ul>{#each ['cleanup', 'preserve', 'undo', 'keep'] as k}<li>{t('help.replace_' + k, { c: cleanupDir() })}</li>{/each}</ul>
  </section>

  <section class="card block" id="help-learn" data-testid="help-learn">
    <h2>{t('help.learn_title')}</h2>
    <ul>{#each [1, 2, 3, 4, 5] as i}<li>{t('help.learn_' + i)}</li>{/each}</ul>
  </section>

  <section class="card block" id="help-privacy" data-testid="help-privacy">
    <h2>{t('help.privacy_title')}</h2>
    <p>{t('help.privacy')}</p>
    {#if conns}
      <table class="tbl" data-testid="privacy-table">
        <thead><tr><th>{t('help.conn')}</th><th>{t('help.conn_to')}</th><th>{t('help.conn_when')}</th><th>{t('help.conn_state')}</th><th></th></tr></thead>
        <tbody>{#each conns as c}
          <tr data-testid={`privacy-${c.key}`}><td><b>{t('privacy.' + c.key)}</b><div class="small muted">{t('privacy.' + c.key + '_what')}</div></td>
            <td class="small">{c.host || t('help.conn_own')}</td><td class="small">{t('privacy.when_' + c.when)}</td>
            <td><span class="pill" class:on={c.on} data-testid={`privacy-state-${c.key}`}>{c.on ? t('privacy.on') : t('privacy.off')}</span>
              {#if c.last}<div class="small muted">{t('privacy.last', { at: tsToDateTime(c.last) })}</div>{/if}</td>
            <td>{#if SWITCH[c.switch]}<a href={SWITCH[c.switch]} class="small">{t('privacy.switch')}</a>{:else}<span class="small muted">{t('privacy.by_button')}</span>{/if}</td></tr>
        {/each}</tbody>
      </table>
    {/if}
    <p class="small muted">{t('help.privacy_never')}</p>
  </section>
</div>

<style>
  .help .block { padding: 16px 18px; margin-bottom: 14px; }
  .flow { width: 100%; max-width: 760px; height: auto; }
  .flow .box { fill: var(--surface-2, #22272a); stroke: var(--accent, #3fa37b); stroke-width: 2; }
  .flow .num { fill: var(--accent, #3fa37b); font-weight: 700; font-size: 16px; }
  .flow .lbl { fill: var(--text, #eee); font-size: 14px; }
  .flow .arrow { stroke: var(--muted, #999); stroke-width: 2; fill: none; }
  .steps li { margin: 4px 0; }
  .two { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
  .never li::marker { content: '✕  '; color: var(--red, #e55); }
  .mode { border-left: 3px solid var(--accent, #3fa37b); padding-left: 12px; }
  .tbl { width: 100%; border-collapse: collapse; font-size: .9rem; }
  .tbl td, .tbl th { padding: 6px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }
  .pill { font-size: .78rem; padding: 2px 8px; border-radius: 999px; background: var(--surface-2); }
  .pill.on { background: var(--amber-soft, rgba(233, 162, 59, .2)); color: var(--amber, #e9a23b); }
  @media (max-width: 800px) { .two { grid-template-columns: 1fr; } }
</style>
