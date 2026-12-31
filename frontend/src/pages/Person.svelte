<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import { binKey } from '../lib/sources.svelte.js'
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, confirmDialog, toast } from '../lib/state.svelte.js'
  import { num } from '../lib/format.js'
  import { go, route } from '../lib/router.svelte.js'
  import { personFilter, setPerson } from '../lib/person.svelte.js'
  import Icon from '../components/Icon.svelte'
  import JustifiedGrid from '../components/JustifiedGrid.svelte'
  import Lightbox from '../components/Lightbox.svelte'
  import ActionBar from '../components/ActionBar.svelte'
  import BinStrip from '../components/BinStrip.svelte'

  const pid = $derived(Number(route.params.id))
  let p = $state(null)
  let name = $state('')
  let tab = $state('photos')
  let faces = $state(null)
  let others = $state([])
  let mergeWith = $state('')
  let lbIndex = $state(-1)
  const selected = new SvelteSet()
  const selFaces = new SvelteSet()
  let bins = $state({ remove: [], keep: [] })
  const binOf = $derived(new Map([...bins.remove.map((f) => [f.id, 'remove']), ...bins.keep.map((f) => [f.id, 'keep'])]))

  async function loadBins() {
    const r = await api.get(`/api/bins?person=${pid}`)
    bins = { remove: r.remove, keep: r.keep }
  }
  $effect(() => { app.dataVersion; pid; loadBins() })

  $effect(() => {
    app.dataVersion
    const id = pid
    api.get(`/api/persons/${id}`).then((r) => { p = r; name = r.name || '' }).catch(() => (p = false))
    api.get(`/api/persons/${id}/faces`).then((r) => (faces = r.items))
  })

  async function save(patch) {
    await api.put(`/api/persons/${pid}`, patch)
    if ('name' in patch && personFilter.id === pid) setPerson({ id: pid, name: patch.name })
    toast(t('settings.saved'), { kind: 'success' })
    app.dataVersion++
  }
  function saveName(e) {
    e?.preventDefault()
    if ((p.name || '') !== name.trim()) save({ name: name.trim() })
  }
  async function loadOthers() {
    if (!others.length) others = (await api.get('/api/persons')).items.filter((x) => x.id !== pid)
  }
  async function merge() {
    const o = others.find((x) => x.id === Number(mergeWith))
    if (!o) return
    const ok = await confirmDialog(t('people.merge'), t('people.merge_into', { a: o.name || t('people.unnamed'), b: p.name || t('people.unnamed') }),
      { okLabel: t('people.merge') })
    if (!ok) return
    await api.post('/api/persons/merge', { target: pid, sources: [o.id] })
    mergeWith = ''
    others = []
    app.dataVersion++
  }
  async function notThis() {
    await api.post(`/api/persons/${pid}/faces/remove`, { faces: [...selFaces] })
    toast(t('people.removed_faces', { n: selFaces.size }), { kind: 'success' })
    selFaces.clear()
    app.dataVersion++
  }
  async function cover() {
    await save({ cover: [...selFaces][0] })
    selFaces.clear()
  }
  // decisions go into the shared basket; nothing is moved here
  async function toBin(ids, bin) {
    if (!ids.length) return
    await api.post('/api/bins/put', { ids, bin, source: 'person' })
    ids.forEach((i) => selected.delete(i))
    app.binsVersion++
    await loadBins()
  }
  async function allToBin(bin) {
    const pv = await api.post('/api/bins/person', { person: pid, bin, preview: true })
    const who = p.name || t('people.unnamed')
    const text = bin === 'remove'
      ? t('bins.person_remove_confirm', { name: who, n: num(pv.remove) }) + (pv.protected ? '\n\n' + t('bins.person_protected', { n: num(pv.protected) }) : '')
      : t('bins.person_keep_confirm', { name: who, n: num(pv.keep) })
    const ok = await confirmDialog(t(bin === 'remove' ? 'bins.person_all_remove' : 'bins.person_all_keep'), text,
      { okLabel: t('bins.put'), danger: bin === 'remove' })
    if (!ok) return
    const r = await api.post('/api/bins/person', { person: pid, bin })
    toast(t('bins.person_done', { r: num(r.remove), k: num(r.keep) }), { kind: 'success', action: { label: t('bins.check'), run: () => go('basket') } })
    app.binsVersion++
    await loadBins()
  }
  async function lbDecide(f, bin) {
    await toBin([f.id], bin)
    if (lbIndex < p.items.length - 1) lbIndex++
    else lbIndex = -1
  }
</script>

<div class="page">
  {#if p === false}
    <div class="empty"><h2>{t('people.not_found')}</h2><a href="#/people">{t('people.back')}</a></div>
  {:else if p}
    <div class="page-head head">
      <a class="btn ghost" href="#/people"><Icon name="left" size={18} />{t('people.title')}</a>
      <img class="face" src={`/api/face/${p.cover_face}.webp`} alt="" />
      <div class="grow">
        <form onsubmit={saveName}><input class="name" bind:value={name} placeholder={t('people.name_placeholder')} onblur={saveName} data-testid="person-name" /></form>
        <div class="small muted">{t('people.n_images', { n: num(p.images) })} · {t('people.n_faces', { n: num(p.faces) })}</div>
      </div>
      <div class="tabs marks" data-testid="person-mark">
        {#each ['keep', 'neutral', 'unimportant'] as m}
          <button class:active={p.mark === m} onclick={() => save({ mark: m })}>{t('people.mark.' + m)}</button>
        {/each}
      </div>
    </div>
    <p class="small muted hint">{t('people.mark_hint')}</p>
    <div class="row wrap tools">
      <div class="tabs">
        <button class:active={tab === 'photos'} onclick={() => (tab = 'photos')}>{t('people.tab.photos')} · {num(p.images)}</button>
        <button class:active={tab === 'faces'} onclick={() => (tab = 'faces')}>{t('people.tab.faces')} · {num(p.faces)}</button>
      </div>
      <span class="spacer"></span>
      {#if personFilter.id === pid}
        <button class="btn" onclick={() => setPerson(null)}>{t('people.filter_clear')}</button>
      {:else}
        <button class="btn" onclick={() => setPerson(p)} data-testid="filter-person"><Icon name="people" size={18} />{t('people.filter_all')}</button>
      {/if}
      <select bind:value={mergeWith} onfocus={loadOthers} onchange={merge} data-testid="merge-select">
        <option value="">{t('people.merge_with')}</option>
        {#each others as o}<option value={o.id}>{o.name || t('people.unnamed') + ' #' + o.id} ({o.images})</option>{/each}
      </select>
    </div>

    {#if tab === 'photos'}
      <section class="pbins" data-testid="person-bins">
        <div class="row wrap allbtns">
          <span class="small muted grow">{t('bins.person_hint')}</span>
          <button class="btn small danger-outline" onclick={() => allToBin('remove')} data-testid="person-all-remove">{t('bins.person_all_remove')}</button>
          <button class="btn small success-outline" onclick={() => allToBin('keep')} data-testid="person-all-keep">{t('bins.person_all_keep')}</button>
        </div>
        <div class="stripwrap"><BinStrip {bins} onpick={(f) => { const i = p.items.findIndex((x) => x.id === f.id); if (i >= 0) lbIndex = i }}
          oncheck={() => go('basket')} /></div>
      </section>
      <ActionBar count={selected.size} onclear={() => selected.clear()}>
        <button class="btn success" onclick={() => toBin([...selected], 'keep')} data-testid="sel-keep"><Icon name="check" size={18} />{t(binKey('keep', 'to'))}</button>
        <button class="btn danger" onclick={() => toBin([...selected], 'remove')} data-testid="sel-remove"><Icon name="cleanup" size={18} />{t(binKey('remove', 'to'))}</button>
      </ActionBar>
      <JustifiedGrid items={p.items} {selected} onopen={(i) => (lbIndex = i)}>
        {#snippet badge(it)}{#if binOf.get(it.id)}<span class="bindot {binOf.get(it.id)}" title={t('bins.in_' + binOf.get(it.id))}></span>{/if}{/snippet}
      </JustifiedGrid>
    {:else}
      <ActionBar count={selFaces.size} onclear={() => selFaces.clear()}>
        <button class="btn" disabled={selFaces.size !== 1} title={selFaces.size !== 1 ? t('why.one_face') : ''} onclick={cover}>{t('people.as_cover')}</button>
        <button class="btn" onclick={notThis} data-testid="not-this">{t('people.not_this')}</button>
      </ActionBar>
      <div class="faces">
        {#each faces || [] as f (f.face)}
          <button class="fc" class:sel={selFaces.has(f.face)} onclick={() => (selFaces.has(f.face) ? selFaces.delete(f.face) : selFaces.add(f.face))}
            data-testid="face-tile">
            <img src={`/api/face/${f.face}.webp`} alt="" loading="lazy" />
          </button>
        {/each}
      </div>
    {/if}
  {:else}
    <div class="empty">{t('common.loading')}</div>
  {/if}
</div>

{#if p && lbIndex >= 0}
  <Lightbox items={p.items} bind:index={lbIndex} onclose={() => (lbIndex = -1)}
    onremove={(f) => lbDecide(f, 'remove')} onkeep={(f) => lbDecide(f, 'keep')}>
    {#snippet bottom(f)}<BinStrip {bins} current={f} onpick={(x) => { const i = p.items.findIndex((y) => y.id === x.id); if (i >= 0) lbIndex = i }}
      oncheck={() => { lbIndex = -1; go('basket') }} />{/snippet}
  </Lightbox>
{/if}

<style>
  .head { align-items: center; gap: 14px; }
  .face { width: 72px; height: 72px; border-radius: 50%; object-fit: cover; background: var(--surface-2); }
  .name { font-size: 1.5rem; font-weight: 700; background: transparent; border: 1px solid transparent; padding: 2px 6px; margin-left: -6px; width: min(420px, 100%); }
  .name:hover, .name:focus { border-color: var(--border); }
  .hint { margin: -6px 0 12px; }
  .tools { margin-bottom: 14px; gap: 10px; }
  .faces { display: grid; grid-template-columns: repeat(auto-fill, minmax(96px, 1fr)); gap: 8px; }
  .fc { padding: 0; border: 3px solid transparent; border-radius: 12px; background: none; cursor: pointer; aspect-ratio: 1; overflow: hidden; }
  .fc img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .fc.sel { border-color: var(--ks-text); }
  select { max-width: 260px; }
  .pbins { margin-bottom: 14px; border: 1px solid var(--border); border-radius: 14px; overflow: hidden; background: #0a0b0c; }
  .allbtns { gap: 8px; padding: 10px 12px 0; align-items: center; }
  .danger-outline { border-color: rgba(220, 60, 60, .6); }
  .success-outline { border-color: rgba(60, 170, 90, .6); }
  .bindot { position: absolute; left: 8px; bottom: 8px; width: 14px; height: 14px; border-radius: 50%; border: 2px solid #fff; }
  .bindot.remove { background: rgb(220, 60, 60); }
  .bindot.keep { background: rgb(60, 170, 90); }
</style>
