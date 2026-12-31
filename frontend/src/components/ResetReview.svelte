<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // "Reset review": the images of a scope count as not reviewed again and come up
  // in review mode. Optionally (off by default) the "keep" marks go too.
  // Files, the cleanup folder and the basket are not touched; the reset is logged and undoable.
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, bump, cleanupDir, confirmDialog, toast } from '../lib/state.svelte.js'
  import { num } from '../lib/format.js'
  import { folderOptions } from '../lib/folders.js'
  import Modal from './Modal.svelte'
  import Icon from './Icon.svelte'

  let { initial = {}, onclose } = $props()
  let kind = $state(initial.kind || 'selection')
  let folder = $state(initial.folder || '')
  let person = $state(initial.person ? String(initial.person) : '')
  let cat = $state(initial.cat || 'meme')
  let sub = $state(initial.sub || '')
  let includeKeep = $state(false)
  let folders = $state([])
  let persons = $state([])
  let pv = $state(null)
  let err = $state('')
  let busy = $state(false)

  $effect(() => {
    folderOptions().then((r) => (folders = r))
    api.get('/api/persons').then((r) => (persons = r.items))
  })

  const scope = $derived.by(() => {
    const s = { kind }
    if (kind === 'folder') s.folder = folder
    if (kind === 'person') { s.person = person ? Number(person) : null; if (folder) s.folder = folder }
    if (kind === 'category') { s.cat = cat; if (cat === 'whatsapp' && sub) s.sub = sub; if (folder) s.folder = folder; if (person) s.person = Number(person) }
    return s
  })
  const ready = $derived(kind !== 'folder' || folder ? (kind !== 'person' || person) : false)

  let seq = 0
  $effect(() => {
    const body = { scope, include_keep: includeKeep }
    const my = ++seq
    err = ''
    if (!ready) { pv = null; return }
    const tm = setTimeout(() => api.post('/api/reviewed/preview', body)
      .then((r) => { if (my === seq) pv = r })
      .catch((e) => { if (my === seq) { pv = null; err = e.message } }), 200)
    return () => clearTimeout(tm)
  })

  const affected = $derived(pv ? pv.reviewed + (includeKeep ? pv.keep : 0) : 0)

  async function run() {
    if (includeKeep && pv.keep) {
      const ok = await confirmDialog(t('reset.keep_title'), t('reset.keep_confirm', { n: num(pv.keep) }), { danger: true, okLabel: t('reset.do') })
      if (!ok) return
    }
    busy = true
    try {
      const r = await api.post('/api/reviewed/reset', { scope, include_keep: includeKeep })
      toast(t('reset.done', { n: num(r.images) }), {
        kind: 'success', sub: includeKeep && r.keep ? t('reset.done_keep', { n: num(r.keep) }) : t('reset.done_sub'),
        batches: r.batch_id ? [r.batch_id] : null, action: r.batch_id ? { label: t('common.undo') } : null,
      })
      bump()
      onclose?.()
    } catch (e) { toast(e.message, { kind: 'error' }) }
    busy = false
  }
</script>

<Modal title={t('reset.title')} {onclose}>
  <p class="small muted">{t('reset.intro')}</p>
  <div class="scopes" role="radiogroup" data-testid="reset-scope">
    {#each ['all', 'selection', 'folder', 'person', 'category'] as k}
      <label class="row radio"><input type="radio" bind:group={kind} value={k} data-testid={'reset-kind-' + k} />{t('reset.kind.' + k)}</label>
    {/each}
  </div>
  {#if kind === 'folder' || kind === 'category' || kind === 'person'}
    <label class="field">{t('review.folder')}{kind !== 'folder' ? ' ' + t('reset.optional') : ''}
      <input list="ks-reset-folders" bind:value={folder} placeholder={t('review.all_folders')} data-testid="reset-folder" />
      <datalist id="ks-reset-folders">{#each folders as f}<option value={f}></option>{/each}</datalist>
    </label>
  {/if}
  {#if kind === 'person' || kind === 'category'}
    <label class="field">{t('review.person')}{kind === 'category' ? ' ' + t('reset.optional') : ''}
      <select bind:value={person} data-testid="reset-person">
        <option value="">{kind === 'person' ? t('reset.pick_person') : t('review.all_persons')}</option>
        {#each persons as p}<option value={String(p.id)}>{p.name || t('people.unnamed') + ' #' + p.id} ({p.images})</option>{/each}
      </select>
    </label>
  {/if}
  {#if kind === 'category'}
    <label class="field">{t('review.category')}
      <select bind:value={cat} data-testid="reset-cat">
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
  {/if}
  <label class="row radio keep"><input type="checkbox" bind:checked={includeKeep} data-testid="reset-keep" />
    <span>{t('reset.include_keep')}<span class="small muted block">{t('reset.include_keep_hint')}</span></span></label>

  <div class="sum card" data-testid="reset-summary">
    {#if err}<span class="small">{err}</span>
    {:else if !ready}<span class="small muted">{t('reset.choose')}</span>
    {:else if !pv}<span class="small muted">{t('common.loading')}</span>
    {:else}
      <div>{@html t('reset.affects', { n: `<b data-testid="reset-count">${num(affected ? pv.images : 0)}</b>` })}</div>
      <div class="small muted">{t('reset.detail', { r: num(pv.reviewed), k: num(includeKeep ? pv.keep : 0) })}</div>
      {#if pv.in_basket}<div class="small muted">{t('reset.basket', { n: num(pv.in_basket) })}</div>{/if}
    {/if}
  </div>
  <p class="small muted">{t('reset.safe', { dir: cleanupDir() })}</p>
  <div class="row end">
    <button class="btn" onclick={onclose}>{t('common.cancel')}</button>
    <button class="btn primary" class:danger={includeKeep && pv?.keep} disabled={busy || !affected} onclick={run} data-testid="reset-run"
      title={!affected ? t('reset.nothing') : ''}><Icon name="undo" size={18} />{t('reset.do')}</button>
  </div>
  {#if pv && !affected && ready}<div class="small muted" data-testid="reset-why">ⓘ {t('reset.nothing')}</div>{/if}
</Modal>

<style>
  .scopes { display: flex; flex-wrap: wrap; gap: 6px 16px; }
  .radio { gap: 8px; align-items: flex-start; cursor: pointer; }
  .keep { margin-top: 4px; }
  .block { display: block; }
  .sum { padding: 10px 14px; display: flex; flex-direction: column; gap: 3px; }
  .end { justify-content: flex-end; gap: 8px; }
</style>
