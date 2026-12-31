<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import Term from '../components/Term.svelte'
  // The shared review basket: decisions from review mode, suggestions and people,
  // checked and carried out in one place.
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, cleanupDir } from '../lib/state.svelte.js'
  import { go } from '../lib/router.svelte.js'
  import BinCheck from '../components/BinCheck.svelte'
  import Lightbox from '../components/Lightbox.svelte'
  import MediaFilter from '../components/MediaFilter.svelte'
  import { media, withMedia } from '../lib/media.svelte.js'

  let bins = $state({ remove: [], keep: [] })
  let hidden = $state({ remove: 0, keep: 0 })
  let loaded = $state(false)
  let counts = $state(null)
  let open = $state(null)          // { bin, index }

  async function load() {
    const r = await api.get(withMedia('/api/bins'))
    bins = { remove: r.remove, keep: r.keep }
    counts = r.media_counts
    hidden = r.hidden
    loaded = true
    app.binsVersion = (app.binsVersion || 0) + 1
  }
  $effect(() => { app.dataVersion; media.value; load() })

  async function recheck(f, bin) {
    await api.post('/api/bins/put', { ids: [f.id], bin })
    await load()
    const list = bins[open.bin]
    if (!list.length) open = null
    else open = { ...open, index: Math.min(open.index, list.length - 1) }
  }
</script>

<div class="page">
  <div class="page-head">
    <div class="grow"><h1><Term term="basket">{t('nav.basket')}</Term></h1><div class="sub">{t('bins.sub', { dir: cleanupDir() })}</div></div>
    <MediaFilter {counts} />
  </div>
  {#if loaded}
    <BinCheck {bins} {hidden} onchange={load} onclose={() => history.length > 1 ? history.back() : go('review')}
      onopen={(b, i) => (open = { bin: b, index: i })} />
  {:else}
    <div class="empty">{t('common.loading')}</div>
  {/if}
</div>

{#if open && bins[open.bin][open.index]}
  <Lightbox items={bins[open.bin]} bind:index={open.index} onclose={() => (open = null)}
    onremove={(f) => recheck(f, 'remove')} onkeep={(f) => recheck(f, 'keep')}>
    {#snippet extra(f)}
      {#if f.note || f.protected}
        <div class="note" data-testid="basket-note">
          {#if f.note}<div>{f.note}</div>{/if}
          {#if f.protected && !f.note}<div>{t('bins.protected', { names: f.important.join(', ') })}</div>{/if}
        </div>
      {/if}
    {/snippet}
  </Lightbox>
{/if}

<style>
  .note { margin-top: 12px; padding: 8px 10px; border-radius: 8px; background: rgba(60, 170, 90, .12); font-size: .9rem; }
</style>
