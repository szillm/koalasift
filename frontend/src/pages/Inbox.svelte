<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Inbox "new since last time": pictures and videos found after the last "seen", not reviewed
  // yet. Review them directly, see which are already in the library (same content or similar)
  // and drag them into albums. The scheduled scan fills the inbox (read only).
  import { SvelteSet } from 'svelte/reactivity'
  import { t } from '../lib/i18n.js'
  import { api } from '../lib/api.js'
  import { app, confirmDialog, toast } from '../lib/state.svelte.js'
  import { num, tsToDateTime } from '../lib/format.js'
  import { go } from '../lib/router.svelte.js'
  import { dragIds } from '../lib/albums.svelte.js'
  import Icon from '../components/Icon.svelte'
  import JustifiedGrid from '../components/JustifiedGrid.svelte'
  import Lightbox from '../components/Lightbox.svelte'
  import AlbumPanel from '../components/AlbumPanel.svelte'
  import Sheet from '../components/Sheet.svelte'
  import MediaFilter from '../components/MediaFilter.svelte'
  import { media } from '../lib/media.svelte.js'

  let data = $state(null)
  let open = $state(-1)
  const selected = new SvelteSet()
  $effect(() => {
    app.dataVersion; media.value
    api.get('/api/inbox' + (media.value !== 'all' ? `?media=${media.value}` : '')).then((r) => (data = r)).catch((e) => toast(e.message, { kind: 'error' }))
  })
  function tileDrag(e, f) { dragIds(e, selected.has(f.id) ? [...selected] : [f.id]) }
  async function seen() {
    if (!(await confirmDialog(t('inbox.seen'), t('inbox.seen_confirm', { n: num(data.total) })))) return
    await api.post('/api/inbox/seen', {})
    toast(t('inbox.seen_done'), { kind: 'success' })
    app.dataVersion++
  }
</script>

{#snippet badge(it)}
  {#if it.inbox_dupe}<span class="dbadge" data-testid="inbox-dupe" title={it.inbox_dupe.path}>{t('inbox.dupe_' + it.inbox_dupe.kind)}</span>{/if}
{/snippet}

<div class="page" data-testid="inbox-page">
  <div class="page-head">
    <div><h1>{t('nav.inbox')}</h1>
      <div class="sub" data-testid="inbox-sub">{data ? t('inbox.sub', { n: num(data.total) }) : t('common.loading')}</div></div>
    {#if data}<MediaFilter counts={data.media_counts} />{/if}
    {#if data?.total}
      <button class="btn primary" onclick={() => go('review', { inbox: '1' })} data-testid="inbox-review"><Icon name="review" size={18} />{t('inbox.review')}</button>
      <button class="btn" onclick={seen} data-testid="inbox-seen"><Icon name="check" size={18} />{t('inbox.seen')}</button>
    {/if}
  </div>
  {#if data}
    <div class="card info" data-testid="inbox-scan">
      <Icon name="clock" size={18} />
      {#if data.auto_scan}{t('inbox.auto_on', { time: data.auto_scan_time })}{:else}{t('inbox.auto_off')}{/if}
      {#if data.last_scan}<span class="muted"> · {t('inbox.last_scan', { at: tsToDateTime(data.last_scan.finished_at) })}{#if data.last_scan.scheduled} ({t('inbox.scheduled')}){/if}</span>{/if}
      <a href="#/settings" class="lnk">{t('inbox.to_settings')}</a>
    </div>
    {#if data.copies || data.similar}
      <div class="card warnbox" data-testid="inbox-dupes">{t('inbox.dupes', { c: num(data.copies), s: num(data.similar) })}
        <a href="#/dupes" class="lnk">{t('inbox.to_dupes')}</a></div>
    {/if}
    {#if !data.total}
      <div class="empty" data-testid="inbox-empty"><Icon name="inbox" size={48} /><h2>{t('inbox.empty')}</h2><p>{t('inbox.empty_hint')}</p></div>
    {:else}
      <div class="ilayout">
        <div class="igrid">
          <JustifiedGrid items={data.items} {selected} onopen={(i) => (open = i)} testid="inbox-tile" ondragstart={tileDrag} groupByDate={false} {badge} />
        </div>
        <Sheet label={t('nav.albums')} testid="inbox-albums" cls="card iside"><AlbumPanel ids={() => [...selected]} /></Sheet>
      </div>
      {#if data.total > data.items.length}<p class="small muted">{t('inbox.more', { n: num(data.total - data.items.length) })}</p>{/if}
    {/if}
  {/if}
</div>
{#if data && open >= 0 && data.items[open]}
  <Lightbox items={data.items} bind:index={open} onclose={() => (open = -1)} albums />
{/if}

<style>
  .info { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; padding: 10px 14px; margin-bottom: 10px; }
  .warnbox { padding: 10px 14px; margin-bottom: 10px; border-color: var(--amber, #c90); }
  .lnk { margin-left: auto; }
  .dbadge { position: absolute; left: 6px; bottom: 6px; font-size: .72rem; padding: 1px 6px; border-radius: 999px; background: rgba(200, 140, 0, .9); color: #fff; }
  .ilayout { display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 14px; align-items: start; }
  :global(.iside) { position: sticky; top: 10px; padding: 12px; }
  @media (max-width: 900px) { .ilayout { grid-template-columns: 1fr; } }
</style>
