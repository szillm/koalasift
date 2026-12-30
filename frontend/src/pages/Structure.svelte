<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Folder structure (Organize, step 3): move the pictures of each event into
  // <base folder>/<template>. Always a preview first; applying is one undoable batch, with the
  // dry run on it only shows the plan. Moves stay inside one source; backups are not moved.
  import { t } from '../lib/i18n.js'
  import { api, thumbUrl } from '../lib/api.js'
  import { app, showDryRun, toast } from '../lib/state.svelte.js'
  import { srcLabel } from '../lib/sources.svelte.js'
  import { num } from '../lib/format.js'
  import { route } from '../lib/router.svelte.js'
  import Icon from '../components/Icon.svelte'
  import Why from '../components/Why.svelte'

  let opts = $state(null)
  let events = $state([])
  let source = $state('')
  let base = $state('')
  let template = $state('')
  let eventId = $state(route.params.event ? Number(route.params.event) : 0)
  let plan = $state(null)
  let busy = $state(false)
  let error = $state('')

  $effect(() => {
    api.get('/api/structure/options').then((o) => {
      opts = o
      const writable = o.sources.filter((s) => s.writable)
      source = writable.some((s) => s.prefix === o.source) ? o.source : (writable[0]?.prefix ?? '')
      base = o.base
      template = o.template
    })
    api.get('/api/events').then((r) => (events = r.items))
  })
  const writable = $derived(opts ? opts.sources.filter((s) => s.writable) : [])
  const example = $derived.by(() => {
    const e = events.find((x) => x.id === eventId) || events[0]
    if (!e) return ''
    const d = e.start.slice(0, 10)
    const vals = { year: d.slice(0, 4), month: d.slice(5, 7), date: d, event: e.folder_name || '', place: e.place || '' }
    return (template || '').replace(/\{(\w+)\}/g, (m, k) => (k in vals ? vals[k] : m)).split('/')
      .map((s) => s.replace(/ · /g, ' - ').replace(/\s+/g, ' ').trim()).filter(Boolean).join('/')
  })
  const groups = $derived.by(() => {
    if (!plan) return []
    const by = new Map()
    for (const m of plan.moves) {
      if (!by.has(m.event_id)) by.set(m.event_id, { title: m.event, moves: [], folder: m.dst.slice(0, m.dst.lastIndexOf('/')) })
      by.get(m.event_id).moves.push(m)
    }
    return [...by.values()]
  })
  const skipGroups = $derived.by(() => {
    if (!plan) return []
    const by = {}
    for (const s of plan.skips) (by[s.reason] ||= []).push(s)
    return Object.entries(by)
  })
  const applyWhy = $derived(!plan ? { text: t('structure.why_preview') } : !plan.moves.length ? { text: t('structure.why_nothing') } : null)
  const body = () => ({ source, base, template, events: eventId ? [eventId] : null })

  async function preview() {
    busy = true; error = ''
    try { plan = await api.post('/api/structure/preview', body()) }
    catch (e) { plan = null; error = e.message }
    busy = false
  }
  async function apply() {
    busy = true
    try {
      const r = await api.post('/api/structure/apply', body())
      if (r.dry_run) { await showDryRun({ plan: r.moves, errors: [] }); busy = false; return }
      const errors = r.errors?.length || 0
      toast(t('structure.done', { n: r.done.length }), {
        kind: errors ? 'warn' : 'success',
        sub: errors ? t('done.errors', { n: errors }) + ': ' + r.errors.map((e) => e.error).slice(0, 2).join('; ') : app.me?.nextcloud ? t('done.occ') : undefined,
        batches: [r.batch_id], action: { label: t('common.undo') },
      })
      app.dataVersion++
      await preview()
    } catch (e) { if (!e.cancelled) toast(e.message, { kind: 'error' }) }
    busy = false
  }
  // any change of the inputs makes the shown plan stale
  $effect(() => { source; base; template; eventId; plan = null })
</script>

<div class="page" data-testid="structure-page">
  <div class="page-head">
    <div class="grow"><h1>{t('nav.structure')}</h1><div class="sub">{t('structure.sub')}</div></div>
  </div>

  {#if opts}
    <section class="card form" data-testid="structure-form">
      <label>{t('structure.source')}
        <select bind:value={source} data-testid="structure-source">
          {#each writable as s}<option value={s.prefix}>{s.name}</option>{/each}
        </select>
      </label>
      <label>{t('structure.base')}
        <input type="text" bind:value={base} placeholder={t('structure.base_ph')} data-testid="structure-base" />
        <span class="small muted">{t('structure.base_hint')}</span>
      </label>
      <label>{t('structure.template')}
        <input type="text" bind:value={template} data-testid="structure-template" />
        <span class="small muted">{t('structure.tokens')} {#each opts.tokens as k}<code>{`{${k}}`}</code> {/each}
          · <button class="lnk" onclick={() => (template = opts.default_template)}>{t('structure.default')}</button></span>
        {#if example}<span class="small">{t('structure.example')} <code data-testid="structure-example">{example}</code></span>{/if}
      </label>
      <label>{t('structure.events')}
        <select bind:value={eventId} data-testid="structure-event">
          <option value={0}>{t('structure.all_events', { n: events.length })}</option>
          {#each events as e}<option value={e.id}>{e.title}</option>{/each}
        </select>
      </label>
      <div class="row">
        <button class="btn" onclick={preview} disabled={busy || !writable.length} data-testid="structure-preview"><Icon name="search" size={18} />{t('structure.preview')}</button>
        <button class="btn primary" onclick={apply} disabled={busy || !!applyWhy} data-testid="structure-apply"><Icon name="tree" size={18} />{t(app.me?.dry_run ? 'structure.apply_dry' : 'structure.apply')}</button>
        {#if applyWhy}<Why {...applyWhy} testid="structure-why" />{/if}
      </div>
      {#if error}<div class="err small" data-testid="structure-error">{error}</div>{/if}
      <div class="small muted">{t('structure.rules')}</div>
    </section>
  {/if}

  {#if plan}
    <section class="summary row" data-testid="structure-summary">
      <span class="badge green" data-testid="structure-moves">{t('structure.n_moves', { n: num(plan.counts.moves) })}</span>
      {#each skipGroups as [reason, list]}<span class="badge neutral" data-testid={`structure-skip-${reason}`}>{t('structure.skip.' + reason)}: {num(list.length)}</span>{/each}
    </section>
    {#if !events.length}
      <div class="empty"><h2>{t('structure.no_events')}</h2><a href="#/events">{t('structure.to_events')}</a></div>
    {/if}
    {#each groups as g}
      <section class="card group" data-testid="structure-group">
        <div class="row"><b>{g.title}</b><span class="spacer"></span><span class="small muted">{t('structure.n_moves', { n: num(g.moves.length) })}</span></div>
        <div class="small target">→ <span class="path">{srcLabel(g.folder)}</span></div>
        {#each g.moves.slice(0, 8) as m}
          <div class="mrow small" data-testid="structure-move">
            {#if thumbUrl(m)}<img src={thumbUrl(m)} alt="" loading="lazy" />{/if}
            <span class="path">{srcLabel(m.src)}</span>{#if m.companion}<span class="badge neutral">{t('dry.live_video')}</span>{/if}
          </div>
        {/each}
        {#if g.moves.length > 8}<div class="small muted">{t('common.and_more', { n: g.moves.length - 8 })}</div>{/if}
      </section>
    {/each}
    {#if skipGroups.length}
      <section class="card group" data-testid="structure-skips">
        <b>{t('structure.skipped')}</b>
        {#each skipGroups as [reason, list]}
          <details><summary class="small">{t('structure.skip.' + reason)} ({num(list.length)}) – {t('structure.skip_hint.' + reason)}</summary>
            {#each list.slice(0, 50) as s}<div class="small path">{srcLabel(s.src)}{#if s.dst && reason === 'conflict'} → {srcLabel(s.dst)}{/if}</div>{/each}
            {#if list.length > 50}<div class="small muted">{t('common.and_more', { n: list.length - 50 })}</div>{/if}
          </details>
        {/each}
      </section>
    {/if}
  {/if}
</div>

<style>
  .form { display: flex; flex-direction: column; gap: 14px; max-width: 760px; margin-bottom: 16px; }
  .form label { display: flex; flex-direction: column; gap: 4px; font-weight: 600; }
  .form label :global(span) { font-weight: 400; }
  .form input, .form select { font-weight: 400; }
  .form .row { gap: 10px; flex-wrap: wrap; align-items: center; }
  .lnk { background: none; border: 0; padding: 0; color: var(--text); text-decoration: underline; cursor: pointer; font: inherit; }
  code { background: var(--surface-2); padding: 0 5px; border-radius: 4px; }
  .err { color: var(--danger, #e57373); }
  .summary { gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
  .group { margin-bottom: 12px; display: flex; flex-direction: column; gap: 6px; }
  .target { color: var(--text-2); }
  .mrow { display: flex; align-items: center; gap: 10px; }
  .mrow img { width: 48px; height: 36px; object-fit: cover; border-radius: 4px; background: var(--surface-2); }
  details { margin-top: 4px; }
</style>
