<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Suggestions, tab "Sensitive": ID cards, bank cards, documents, prescriptions, screenshots
  // with passwords. Only the category is shown - never recognised text. Actions: move into the
  // protected folder (clean-up sources, journal, undo, dry run), "not sensitive", mark.
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, confirmDialog, toast } from '../lib/state.svelte.js'
  import { num } from '../lib/format.js'
  import Icon from './Icon.svelte'
  import ActionBar from './ActionBar.svelte'
  import JustifiedGrid from './JustifiedGrid.svelte'
  import Lightbox from './Lightbox.svelte'

  const CATS = ['id_card', 'bank_card', 'document', 'prescription', 'secret']
  let level = $state('')
  let cat = $state('')
  let data = $state(null)
  let open = $state(-1)
  let openMarked = $state(-1)
  let folder = $state('')
  let exportToo = $state(false)
  const selected = new SvelteSet()
  const selMarked = new SvelteSet()

  $effect(() => {
    app.dataVersion; level; cat
    const p = new URLSearchParams()
    if (level) p.set('level', level)
    if (cat) p.set('cat', cat)
    api.get('/api/sensitive?' + p).then((r) => { data = r; folder = r.folder; exportToo = r.export })
      .catch((e) => toast(e.message, { kind: 'error' }))
  })
  async function markAs(ids, state) {
    if (!ids.length) return
    await api.post('/api/sensitive/mark', { ids, state })
    toast(t(state === 'sensitive' ? 'sensitive.marked' : state === 'not' ? 'sensitive.not_done' : 'sensitive.unmarked', { n: ids.length }),
      { kind: 'success', action: { label: t('common.undo'), run: async () => { await api.post('/api/sensitive/mark', { ids, state: null }); app.dataVersion++ } } })
    selected.clear(); selMarked.clear()
    app.dataVersion++
  }
  async function protect(ids) {
    if (!ids.length) return
    if (!data.folder) { toast(t('sensitive.set_folder_first'), { kind: 'warn' }); return }
    const dry = app.me?.dry_run
    const ok = await confirmDialog(t('sensitive.protect'), t(dry ? 'sensitive.protect_confirm_dry' : 'sensitive.protect_confirm', { n: ids.length, folder: data.folder }),
      { okLabel: t('sensitive.protect') })
    if (!ok) return
    try {
      const r = await api.post('/api/sensitive/protect', { ids })
      if (r.dry_run) toast(t('sensitive.protect_dry', { n: r.plan.length, m: r.marked_only }), { kind: 'warn' })
      else toast(t('sensitive.protect_done', { n: r.moved, m: r.marked_only }) + (r.errors?.length ? ' · ' + t('sensitive.protect_errors', { n: r.errors.length }) : ''),
        { kind: r.errors?.length ? 'warn' : 'success', action: { label: t('sensitive.to_log'), run: () => (location.hash = '#/log') } })
      selected.clear()
      app.dataVersion++
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function saveSettings() {
    try {
      const r = await api.put('/api/sensitive/settings', { folder, export: exportToo })
      folder = r.folder; toast(t('common.saved'), { kind: 'success' }); app.dataVersion++
    } catch (e) { toast(e.message, { kind: 'error' }) }
  }
</script>

<div data-testid="sensitive-panel">
  <p class="small muted hint">{t('sugg.hint.sensitive')}</p>
  {#if data && !data.models}
    <div class="card warn" data-testid="sensitive-no-model">{t('sensitive.no_model')}</div>
  {/if}
  {#if data && data.models && !data.ocr}
    <div class="card warn" data-testid="sensitive-no-ocr">{t('sensitive.no_ocr')}</div>
  {/if}
  {#if data?.ocr_pending}
    <div class="small muted" data-testid="sensitive-pending">{t('sensitive.pending', { n: num(data.ocr_pending) })}</div>
  {/if}
  {#if data}
    <div class="row wrap subs" data-testid="sensitive-levels">
      <button class="chip" class:active={!level} onclick={() => (level = '')} data-testid="sensitive-level-all">{t('sugg.wa.all')} · {num(data.counts.certain + data.counts.suspect)}</button>
      {#each ['certain', 'suspect'] as x}
        <button class="chip" class:active={level === x} onclick={() => (level = x)} data-testid={`sensitive-level-${x}`}>{t('sugg.fail.' + x)} · {num(data.counts[x])}</button>
      {/each}
      <select bind:value={cat} data-testid="sensitive-cat" aria-label={t('sensitive.category')}>
        <option value="">{t('sensitive.all_cats')}</option>
        {#each CATS as c}<option value={c}>{t('sensitive.cat.' + c)} ({num(data.counts[c])})</option>{/each}
      </select>
    </div>
    <ActionBar count={selected.size} onclear={() => selected.clear()}>
      <button class="btn primary" onclick={() => protect([...selected])} data-testid="sensitive-protect"><Icon name="shield" size={18} />{t('sensitive.protect')}</button>
      <button class="btn" onclick={() => markAs([...selected], 'sensitive')} data-testid="sensitive-mark"><Icon name="check" size={18} />{t('sensitive.mark')}</button>
      <button class="btn" onclick={() => markAs([...selected], 'not')} data-testid="sensitive-not">{t('sensitive.not')}</button>
    </ActionBar>
    {#if !data.items.length}
      <div class="empty" data-testid="sensitive-empty"><Icon name="shield" size={40} /><h2>{t('sensitive.empty')}</h2></div>
    {:else}
      <div class="row small muted bar"><span>{t('sugg.n', { n: num(data.items.length) })}</span><span class="spacer"></span>
        <button class="btn small" onclick={() => { selected.clear(); data.items.forEach((i) => selected.add(i.id)) }}>{t('sugg.select_all')}</button></div>
      <JustifiedGrid items={data.items} {selected} groupByDate={false} onopen={(i) => (open = i)} testid="sensitive-tile">
        {#snippet badge(it)}<span class="lvl" class:certain={it.level === 'certain'} data-testid="sensitive-badge">{t('sensitive.cat.' + it.category)} · {t('sugg.fail.' + it.level)}</span>{/snippet}
      </JustifiedGrid>
    {/if}
    {#if data.marked.length}
      <h3 class="grp" data-testid="sensitive-marked-head">{t('sensitive.marked_head', { n: num(data.marked.length) })}</h3>
      <p class="small muted">{t(data.export ? 'sensitive.marked_export' : 'sensitive.marked_note')}</p>
      <ActionBar count={selMarked.size} onclear={() => selMarked.clear()}>
        <button class="btn" onclick={() => markAs([...selMarked], null)} data-testid="sensitive-unmark">{t('sensitive.unmark')}</button>
        <button class="btn primary" onclick={() => protect([...selMarked])} data-testid="sensitive-protect-marked"><Icon name="shield" size={18} />{t('sensitive.protect')}</button>
      </ActionBar>
      <JustifiedGrid items={data.marked} selected={selMarked} groupByDate={false} onopen={(i) => (openMarked = i)} testid="sensitive-marked-tile" />
    {/if}
    <details class="card settings" data-testid="sensitive-settings">
      <summary>{t('sensitive.settings')}</summary>
      <label class="field">{t('sensitive.folder')}
        <input bind:value={folder} placeholder={t('sensitive.folder_ph')} data-testid="sensitive-folder" /></label>
      <div class="small muted">{t('sensitive.folder_hint')}</div>
      <label class="chk"><input type="checkbox" bind:checked={exportToo} data-testid="sensitive-export" />{t('sensitive.export')}</label>
      <button class="btn small primary" onclick={saveSettings} data-testid="sensitive-save">{t('common.save')}</button>
    </details>
  {/if}
</div>
{#if data && open >= 0 && data.items[open]}
  <Lightbox items={data.items} bind:index={open} onclose={() => (open = -1)} />
{/if}
{#if data && openMarked >= 0 && data.marked[openMarked]}
  <Lightbox items={data.marked} bind:index={openMarked} onclose={() => (openMarked = -1)} />
{/if}

<style>
  .warn { padding: 10px 14px; margin-bottom: 10px; border-color: var(--amber, #c90); }
  .subs { gap: 6px; margin-bottom: 8px; align-items: center; }
  .chip { border: 1px solid var(--border); background: var(--surface); color: var(--text); border-radius: 999px; padding: 4px 12px; cursor: pointer; }
  .chip.active { border-color: var(--accent); background: var(--accent-soft, rgba(80, 160, 120, .2)); }
  .lvl { position: absolute; left: 6px; top: 6px; font-size: .7rem; padding: 1px 6px; border-radius: 999px; background: rgba(200, 140, 0, .9); color: #fff; }
  .lvl.certain { background: rgba(200, 50, 50, .9); }
  .bar { display: flex; gap: 6px; align-items: center; margin: 6px 0; }
  .spacer { flex: 1; }
  .grp { margin: 18px 0 4px; }
  .settings { margin-top: 16px; padding: 10px 14px; display: flex; flex-direction: column; gap: 8px; }
  .chk { display: inline-flex; gap: 6px; align-items: center; margin: 6px 0; }
  .hint { margin: 6px 0; }
</style>
