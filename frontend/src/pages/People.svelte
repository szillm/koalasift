<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import { storeSet } from '../lib/storage.js'
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, confirmDialog, jobBusyReason, toast } from '../lib/state.svelte.js'
  import Why from '../components/Why.svelte'
  import { duration, num } from '../lib/format.js'
  import { go } from '../lib/router.svelte.js'
  import Icon from '../components/Icon.svelte'
  import JobBox from '../components/JobBox.svelte'
  import ActionBar from '../components/ActionBar.svelte'

  const SHOW = ['all', 'named', 'unnamed', 'keep', 'unimportant']
  let show = $state(localStorage.getItem('ks-people-show') || 'all')
  let status = $state(null)
  let persons = $state(null)
  const selected = new SvelteSet()
  const job = $derived(app.job)
  const busy = $derived(job && ['queued', 'running', 'paused'].includes(job.status))
  // why the start button is disabled (first matching reason), see Why.svelte
  const startWhy = $derived.by(() => {
    if (!status) return null
    if (busy) return { text: jobBusyReason(t) }
    if (!status.folders_selected) return { text: t('why.no_folders'), href: '#/folders', link: t('why.to_folders') }
    if (!status.images_in_scope) return { text: t('why.not_scanned'), href: '#/folders', link: t('why.to_folders') }
    if (!status.to_process) return { text: t('why.faces_done', { n: num(status.done) }), href: '#/folders', link: t('why.more_folders') }
    if (!status.models) return { text: t('why.faces_no_model'), action: t('why.load_now'), onaction: loadModels }
    return null
  })

  $effect(() => { app.dataVersion; api.get('/api/faces/status').then((r) => (status = r)) })
  $effect(() => {
    app.dataVersion
    storeSet('ks-people-show', show)
    api.get(`/api/persons?show=${show}`).then((r) => (persons = r.items))
  })

  async function loadModels() {
    const key = status.backend === 'opencv' ? 'people.models_confirm_cv' : 'people.models_confirm'
    const ok = await confirmDialog(t('people.models_title'), t(key, { mb: status.model_mb, url: status.model_url }),
      { okLabel: t('people.models_load') })
    if (!ok) return
    try { await api.post('/api/faces/models') } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function start() {
    const s = await api.get('/api/faces/status')
    status = s
    if (!s.to_process) { toast(t('people.nothing_to_do'), { kind: 'warn' }); return }
    const ok = await confirmDialog(t('people.start'), t('people.start_confirm', { n: num(s.to_process), t: duration(s.seconds) }) +
      (s.rate_assumed ? `\n(${t('scan.assumed')})` : ''), { okLabel: t('people.start') })
    if (!ok) return
    try { await api.post('/api/faces/start') } catch (e) { toast(e.message, { kind: 'error' }) }
  }
  async function merge() {
    const list = persons.filter((p) => selected.has(p.id))
    const target = list.find((p) => p.name) || list.reduce((a, b) => (b.images > a.images ? b : a))
    const ok = await confirmDialog(t('people.merge'), t('people.merge_confirm', { n: list.length, name: target.name || t('people.unnamed') }),
      { okLabel: t('people.merge') })
    if (!ok) return
    await api.post('/api/persons/merge', { target: target.id, sources: list.map((p) => p.id) })
    selected.clear()
    toast(t('people.merged'), { kind: 'success' })
    app.dataVersion++
  }
  async function mark(ids, m) {
    for (const id of ids) await api.put(`/api/persons/${id}`, { mark: m })
    selected.clear()
    app.dataVersion++
  }
  function toggle(e, p) {
    e.preventDefault(); e.stopPropagation()
    selected.has(p.id) ? selected.delete(p.id) : selected.add(p.id)
  }
</script>

<div class="page">
  <div class="page-head">
    <div class="grow"><h1>{t('people.title')}</h1><div class="sub">{t('people.sub')}</div></div>
    <div class="tabs">
      {#each SHOW as k}<button class:active={show === k} onclick={() => { show = k; selected.clear() }}>{t('people.show.' + k)}</button>{/each}
    </div>
  </div>

  <div class="layout">
    <div class="leftcol">
      <ActionBar count={selected.size} onclear={() => selected.clear()}>
        <button class="btn" disabled={selected.size < 2} title={selected.size < 2 ? t('why.merge_two') : ''} onclick={merge} data-testid="merge-btn"><Icon name="dupes" size={18} />{t('people.merge')}</button>
        {#if selected.size === 1}<Why text={t('why.merge_two')} />{/if}
        <button class="btn success" onclick={() => mark([...selected], 'keep')}>{t('people.mark.keep')}</button>
        <button class="btn" onclick={() => mark([...selected], 'neutral')}>{t('people.mark.neutral')}</button>
        <button class="btn" onclick={() => mark([...selected], 'unimportant')}>{t('people.mark.unimportant')}</button>
      </ActionBar>
      {#if persons === null}
        <div class="empty">{t('common.loading')}</div>
      {:else if !persons.length}
        <div class="empty" data-testid="people-empty"><Icon name="people" size={48} />
          <h2>{status?.faces ? t('people.empty_filter') : t('people.empty')}</h2>
          {#if !status?.faces}<p>{t('people.empty_hint')}</p>{/if}
        </div>
      {:else}
        <div class="grid" data-testid="people-grid">
          {#each persons as p (p.id)}
            <a class="person card" class:sel={selected.has(p.id)} href={`#/person?id=${p.id}`} data-testid="person-card">
              <img src={`/api/face/${p.cover_face}.webp`} alt="" loading="lazy" />
              <button class="check" class:on={selected.has(p.id)} onclick={(e) => toggle(e, p)} aria-label={t('common.select')}>
                <Icon name="check" size={16} /></button>
              <div class="name" class:muted={!p.name}>{p.name || t('people.unnamed')}</div>
              <div class="small muted">{t('people.n_images', { n: num(p.images) })}</div>
              {#if p.mark !== 'neutral'}<span class="badge {p.mark === 'keep' ? 'green' : 'neutral'}">{t('people.mark.' + p.mark)}</span>{/if}
            </a>
          {/each}
        </div>
      {/if}
    </div>

    <aside class="card side">
      <h2>{t('people.detect')}</h2>
      {#if status}
        <div class="kv"><span>{t('people.model_name')}</span><a href="#/settings" data-testid="faces-backend">{t('faces.backend.' + status.backend)}</a></div>
        <div class="kv"><span>{t('people.models')}</span><b>{status.models ? t('people.models_ok') : t('people.models_missing')}</b></div>
        <div class="kv"><span>{t('people.in_scope')}</span><b>{num(status.images_in_scope)}</b></div>
        <div class="kv"><span>{t('people.done')}</span><b>{num(status.done)}</b></div>
        <div class="kv"><span>{t('people.todo')}</span><b data-testid="faces-todo">{num(status.to_process)}</b></div>
        <div class="kv"><span>{t('scan.duration')}</span><b>{duration(status.seconds)}</b></div>
        {#if status.rate_assumed}<div class="small muted">{t('scan.assumed')}</div>{/if}
        <div class="kv"><span>{t('people.faces')}</span><b>{num(status.faces)}</b></div>
        <JobBox kinds={['faces', 'models']} />
        <button class="btn primary big" onclick={start} disabled={!!startWhy} data-testid="faces-start">
          <Icon name="play" size={18} />{t('people.start')}</button>
        {#if startWhy}<Why {...startWhy} testid="faces-why" />{/if}
        {#if !status.models}
          <button class="btn" onclick={loadModels} disabled={busy} title={busy ? jobBusyReason(t) : ''} data-testid="models-btn"><Icon name="download" size={18} />{t('people.models_load')}</button>
          <div class="small muted">{t(status.backend === 'opencv' ? 'people.models_note_cv' : 'people.models_note')}</div>
        {/if}
        <div class="small muted">{t('people.scope_note')}</div>
      {/if}
    </aside>
  </div>
</div>

<style>
  .layout { display: grid; grid-template-columns: 1fr 320px; gap: 18px; align-items: start; }
  .leftcol { min-width: 0; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 12px; }
  .person { position: relative; display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 14px 10px; color: var(--text); text-align: center; }
  .person:hover { text-decoration: none; border-color: var(--ks-muted); }
  .person.sel { border-color: var(--ks-text); }
  .person img { width: 110px; height: 110px; border-radius: 50%; object-fit: cover; background: var(--surface-2); margin-bottom: 6px; }
  .name { font-weight: 600; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .check { position: absolute; top: 8px; left: 8px; width: 26px; height: 26px; border-radius: 50%; border: 2px solid var(--border); background: var(--surface);
    color: transparent; display: grid; place-items: center; cursor: pointer; opacity: 0; }
  .person:hover .check, .check.on { opacity: 1; }
  .check.on { background: var(--ks-text); color: var(--bg); border-color: var(--ks-text); }
  .side { position: sticky; top: 12px; display: flex; flex-direction: column; gap: 10px; }
  .side h2 { font-size: 1.05rem; margin: 0; }
  .kv { display: flex; justify-content: space-between; gap: 10px; font-size: .92rem; color: var(--text-2); }
  .kv b { color: var(--text); }
  @media (max-width: 1100px) { .layout { grid-template-columns: 1fr; } .side { position: static; order: -1; } }
  @media (hover: none) { .check { opacity: 1; } }
</style>
