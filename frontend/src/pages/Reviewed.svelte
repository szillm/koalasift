<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import { storeSet } from '../lib/storage.js'
  import Term from '../components/Term.svelte'
  // All images marked "reviewed" (already looked at in review mode). "Back to review"
  // lifts that mark; the image comes up in review mode again. The "keep" mark is separate
  // and stays (see page "Kept").
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, bump, cleanupDir, confirmDialog, toast } from '../lib/state.svelte.js'
  import { num, tsToDateTime } from '../lib/format.js'
  import { folderOptions } from '../lib/folders.js'
  import Icon from '../components/Icon.svelte'
  import ActionBar from '../components/ActionBar.svelte'
  import JustifiedGrid from '../components/JustifiedGrid.svelte'
  import Lightbox from '../components/Lightbox.svelte'
  import ResetReview from '../components/ResetReview.svelte'

  const saved = (() => { try { return JSON.parse(localStorage.getItem('ks-reviewed') || '{}') } catch { return {} } })()
  let folder = $state(saved.folder ?? '')
  let person = $state(saved.person ?? '')
  let cat = $state(saved.cat ?? '')
  let sub = $state(saved.sub ?? '')
  let since = $state(saved.since ?? '')
  let until = $state(saved.until ?? '')
  let folders = $state([])
  let persons = $state([])
  let data = $state(null)
  let open = $state(-1)
  let resetOpen = $state(false)
  const selected = new SvelteSet()

  $effect(() => {
    folderOptions().then((r) => (folders = r))
    api.get('/api/persons').then((r) => (persons = r.items))
  })
  // only filled filters (an empty person= would be refused by the server)
  const qs = $derived(new URLSearchParams(Object.entries({ folder, person, cat, sub: cat === 'whatsapp' ? sub : '', since, until })
    .filter(([, v]) => v !== '' && v != null)).toString())
  $effect(() => {
    app.dataVersion
    const q = qs
    storeSet('ks-reviewed', JSON.stringify({ folder, person, cat, sub, since, until }))
    api.get('/api/reviewed?' + q).then((r) => { if (q === qs) data = r }).catch((e) => toast(e.message, { kind: 'error' }))
  })
  const filtered = $derived(!!(folder || person || cat || since || until))

  async function backToReview(ids) {
    if (!ids.length) return
    const ok = await confirmDialog(t('reviewed.back_title'), t('reviewed.back_confirm', { n: num(ids.length) }), { okLabel: t('reviewed.back') })
    if (!ok) return
    try {
      const r = await api.post('/api/reviewed/reset', { scope: { kind: 'ids', ids } })
      toast(t('reviewed.back_done', { n: num(r.images) }), { kind: 'success', group: 'reviewed-back', n: r.images,
        plural: (n) => t('reviewed.back_done', { n: num(n) }),
        batches: r.batch_id ? [r.batch_id] : null, action: r.batch_id ? { label: t('common.undo') } : null })
    } catch (e) { toast(e.message, { kind: 'error' }) }
    selected.clear()
    open = -1
    bump()
  }
  function clearFilters() { folder = ''; person = ''; cat = ''; sub = ''; since = ''; until = '' }
</script>

<div class="page">
  <div class="page-head">
    <div class="grow"><h1><Term term="reviewed">{t('nav.reviewed')}</Term></h1><div class="sub">{t('reviewed.sub')}</div></div>
    <button class="btn" onclick={() => (resetOpen = true)} data-testid="reviewed-reset"><Icon name="undo" size={18} />{t('reset.button')}</button>
  </div>
  <div class="marks card small" data-testid="marks-explained">
    <div><Icon name="check" size={16} /> <b>{t('reviewed.mark_reviewed')}</b> – {t('reviewed.mark_reviewed_text')}</div>
    <div><Icon name="shield" size={16} /> <b>{t('reviewed.mark_keep')}</b> – {t('reviewed.mark_keep_text', { dir: cleanupDir() })} <a href="#/kept">{t('nav.kept')}</a></div>
  </div>
  <div class="sticky-head" data-testid="sticky-head">
  <section class="card filters" data-testid="reviewed-filters">
    <label class="field">{t('review.folder')}
      <input list="ks-reviewed-folders" bind:value={folder} placeholder={t('review.all_folders')} data-testid="reviewed-folder" />
      <datalist id="ks-reviewed-folders">{#each folders as f}<option value={f}></option>{/each}</datalist>
    </label>
    <label class="field">{t('review.person')}
      <select bind:value={person} data-testid="reviewed-person">
        <option value="">{t('review.all_persons')}</option>
        {#each persons as p}<option value={String(p.id)}>{p.name || t('people.unnamed') + ' #' + p.id} ({p.images})</option>{/each}
      </select>
    </label>
    <label class="field">{t('review.category')}
      <select bind:value={cat} data-testid="reviewed-cat">
        <option value="">{t('review.all_images')}</option>
        <option value="any">{t('review.any_suggestion')}</option>
        {#each ['meme', 'screenshot', 'greeting', 'document', 'poor', 'failed'] as c}<option value={c}>{t('sugg.cat.' + c)}</option>{/each}
        <option value="whatsapp">{t('sugg.cat.whatsapp')}</option>
      </select>
    </label>
    {#if cat === 'whatsapp'}
      <label class="field">{t('sugg.wa.group')}
        <select bind:value={sub}>
          <option value="">{t('sugg.wa.all')}</option>
          {#each ['meme', 'screenshot', 'photo_nofaces', 'photo_people'] as x}<option value={x}>{t('sugg.wa.sub.' + x)}</option>{/each}
        </select>
      </label>
    {/if}
    <label class="field">{t('reviewed.since')}<input type="date" bind:value={since} data-testid="reviewed-since" /></label>
    <label class="field">{t('reviewed.until')}<input type="date" bind:value={until} data-testid="reviewed-until" /></label>
  </section>
  <ActionBar count={selected.size} onclear={() => selected.clear()}>
    <button class="btn" onclick={() => backToReview([...selected])} data-testid="reviewed-back"><Icon name="undo" size={18} />{t('reviewed.back')}</button>
  </ActionBar>
  </div>
  {#if !data}
    <div class="empty">{t('common.loading')}</div>
  {:else if !data.items.length}
    <div class="empty" data-testid="reviewed-empty"><Icon name="check" size={48} />
      <h2>{filtered && data.total_all ? t('reviewed.none_filtered') : t('reviewed.empty')}</h2>
      <p>{filtered && data.total_all ? '' : t('reviewed.empty_hint')}</p>
      {#if filtered && data.total_all}<button class="btn" onclick={clearFilters}>{t('reviewed.clear_filters')}</button>{/if}
    </div>
  {:else}
    <div class="row small muted bar">
      <span data-testid="reviewed-count">{t('reviewed.n', { n: num(data.total), all: num(data.total_all) })}</span>
      {#if data.hidden}<span>· {t('kept.hidden', { n: num(data.hidden) })}</span>{/if}
      {#if data.in_basket}<span>· <a href="#/basket">{t('reviewed.in_basket', { n: num(data.in_basket) })}</a></span>{/if}
      <span class="spacer"></span>
      <button class="btn small" onclick={() => { selected.clear(); data.items.forEach((i) => selected.add(i.id)) }} data-testid="reviewed-all">{t('sugg.select_all')}</button>
    </div>
    <JustifiedGrid items={data.items} {selected} onopen={(i) => (open = i)}>
      {#snippet badge(it)}{#if it.kept}<span class="kept" title={t('reviewed.mark_keep')}><Icon name="shield" size={14} /></span>{/if}{/snippet}
    </JustifiedGrid>
  {/if}
</div>

{#if resetOpen}
  <ResetReview initial={{ kind: cat ? 'category' : person ? 'person' : folder ? 'folder' : 'selection', folder, person, cat, sub }} onclose={() => (resetOpen = false)} />
{/if}

{#if data && open >= 0 && data.items[open]}
  <Lightbox items={data?.items ?? []} bind:index={open} onclose={() => (open = -1)}>
    {#snippet actions(f)}<button class="btn small" onclick={() => backToReview([f.id])} data-testid="reviewed-back-one"><Icon name="undo" size={16} />{t('reviewed.back')}</button>{/snippet}
    {#snippet extra(f)}
      <div class="small muted">{t('reviewed.decided')}</div><div>{tsToDateTime(f.reviewed_at)}</div>
      {#if f.kept}<div class="small" style="margin-top:6px"><Icon name="shield" size={14} /> {t('reviewed.also_kept')}</div>{/if}
    {/snippet}
  </Lightbox>
{/if}

<style>
  .marks { padding: 10px 14px; display: flex; flex-direction: column; gap: 4px; margin-bottom: 12px; }
  .filters { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; align-items: end; padding: 14px; margin-bottom: 12px; }
  .bar { margin-bottom: 8px; gap: 6px; }
  .kept { position: absolute; top: 6px; right: 6px; background: rgba(0, 0, 0, .6); color: var(--ks-text); border-radius: 999px; padding: 3px; display: grid; }
</style>
