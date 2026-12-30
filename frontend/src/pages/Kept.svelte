<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import Term from '../components/Term.svelte'
  // All images marked "keep": they are never suggested, never offered for removal
  // (duplicates, suggestions, WhatsApp, people) and cannot be moved to the cleanup folder.
  // Lifting the mark makes them normal images again (also "not reviewed").
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, cleanupDir, confirmDialog, toast } from '../lib/state.svelte.js'
  import { num } from '../lib/format.js'
  import Icon from '../components/Icon.svelte'
  import ActionBar from '../components/ActionBar.svelte'
  import JustifiedGrid from '../components/JustifiedGrid.svelte'
  import Lightbox from '../components/Lightbox.svelte'

  let data = $state(null)
  let open = $state(-1)
  const selected = new SvelteSet()

  $effect(() => { app.dataVersion; api.get('/api/kept').then((r) => (data = r)) })

  async function unmark(ids) {
    if (!ids.length) return
    const ok = await confirmDialog(t('kept.unmark_title'), t('kept.unmark_confirm', { n: num(ids.length) }), { okLabel: t('kept.unmark') })
    if (!ok) return
    const r = await api.post('/api/kept/remove', { ids })
    toast(t('kept.unmarked', { n: r.count }), { kind: 'success' })
    selected.clear()
    open = -1
    app.dataVersion++
  }
</script>

<div class="page">
  <div class="page-head">
    <div class="grow"><h1><Term term="keep">{t('nav.kept')}</Term></h1><div class="sub">{t('kept.sub')}</div></div>
  </div>
  <ul class="small muted where">
    <li>{t('kept.where_1')}</li><li>{t('kept.where_2', { dir: cleanupDir() })}</li><li>{t('kept.where_3')}</li>
  </ul>
  <div class="sticky-head">
  <ActionBar count={selected.size} onclear={() => selected.clear()}>
    <button class="btn" onclick={() => unmark([...selected])} data-testid="kept-unmark"><Icon name="close" size={18} />{t('kept.unmark')}</button>
  </ActionBar>
  </div>
  {#if !data}
    <div class="empty">{t('common.loading')}</div>
  {:else if !data.items.length}
    <div class="empty" data-testid="kept-empty"><Icon name="shield" size={48} /><h2>{t('kept.empty')}</h2><p>{t('kept.empty_hint')}</p></div>
  {:else}
    <div class="row small muted bar">
      <span data-testid="kept-count">{t('kept.n', { n: num(data.total) })}</span>
      {#if data.hidden}<span>· {t('kept.hidden', { n: num(data.hidden) })}</span>{/if}
      {#if data.in_basket_keep}<span>· <a href="#/basket">{t('kept.in_basket', { n: num(data.in_basket_keep) })}</a></span>{/if}
      <span class="spacer"></span>
      <button class="btn small" onclick={() => { selected.clear(); data.items.forEach((i) => selected.add(i.id)) }} data-testid="kept-all">{t('sugg.select_all')}</button>
    </div>
    <JustifiedGrid items={data.items} {selected} onopen={(i) => (open = i)} />
  {/if}
</div>

{#if data && open >= 0 && data.items[open]}
  <Lightbox items={data?.items ?? []} bind:index={open} onclose={() => (open = -1)}>
    {#snippet actions(f)}<button class="btn small" onclick={() => unmark([f.id])}><Icon name="close" size={16} />{t('kept.unmark')}</button>{/snippet}
  </Lightbox>
{/if}

<style>
  .where { margin: 0 0 14px; padding-left: 18px; display: flex; flex-direction: column; gap: 2px; }
  .bar { margin-bottom: 8px; gap: 6px; }
</style>
