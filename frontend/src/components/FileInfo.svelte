<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import { srcLabel } from '../lib/sources.svelte.js'
  import { t } from '../lib/i18n.js'
  import { bytes, camera, clock, dateTime, resolution } from '../lib/format.js'
  import { folderLink } from '../lib/router.svelte.js'
  import { app } from '../lib/state.svelte.js'
  import { api } from '../lib/api.js'
  import { getLocale } from '../lib/i18n.js'
  import { go } from '../lib/router.svelte.js'
  let { file, compact = false } = $props()
  const hostPath = $derived(app.me?.host_library_path ? `${app.me.host_library_path.replace(/\/$/, '')}/${file.path}` : null)
  // automatic tags (from the word list); one request per picture, removable one by one
  let tags = $state(null)
  $effect(() => {
    const id = file.id
    tags = null
    if (file.media === 'video' && !file.sha256) return
    api.get(`/api/files/${id}/tags`).then((r) => { if (id === file.id) tags = r.items }).catch(() => { tags = [] })
  })
  const label = (x) => (getLocale() === 'de' ? x.de : x.en)
  async function removeTag(x) {
    try { tags = (await api.del(`/api/files/${file.id}/tags/${encodeURIComponent(x.tag)}`)).items } catch { /* stays */ }
  }
</script>

<dl class:compact data-testid="fileinfo" data-id={file.id}>
  <dt>{t('common.path')}</dt>
  <dd class="path" title={hostPath || file.path} data-testid="fileinfo-path">{srcLabel(file.path)}</dd>
  <dt>{t('common.folder')}</dt>
  <dd><a class="path" href={folderLink(file.folder)}>{srcLabel(file.folder)}</a>
    {#if file.role}<span class="badge {file.role === 'backup' ? 'backup' : 'original'}">{t('common.role.' + file.role)}</span>{/if}</dd>
  <dt>{t('common.resolution')}</dt><dd>{resolution(file)}</dd>
  {#if file.media === 'video'}
    <dt>{t('info.video')}</dt><dd data-testid="fileinfo-video">{clock(file.duration)}{#if file.fps} · {Math.round(file.fps)} fps{/if}{#if file.codec} · {file.codec}{/if}</dd>
  {/if}
  <dt>{t('common.size')}</dt><dd>{bytes(file.size)}{#if file.jpeg_quality} · {t('info.jpeg_quality', { q: file.jpeg_quality })}{/if}</dd>
  <dt>{t('common.date')}</dt><dd>{file.taken_at ? dateTime(file.taken_at) : t('common.unknown')}</dd>
  <dt>{t('common.camera')}</dt><dd>{camera(file) || '–'}</dd>
  {#if !compact}
    <dt>{t('common.software')}</dt><dd>{file.software || '–'}</dd>
    <dt>{t('common.gps')}</dt><dd>{file.has_gps ? t('common.yes') : t('common.no')}</dd>
    <dt>{t('info.sharpness')}</dt><dd>{file.sharpness != null ? Math.round(file.sharpness) : '–'}</dd>
    {#if file.companion}<dt>{t('info.live_photo')}</dt><dd class="path">{file.companion}</dd>{/if}
  {/if}
  {#if tags?.length}
    <dt>{t('tags.title')}</dt>
    <dd class="tags" data-testid="fileinfo-tags">
      {#each tags as x (x.tag)}
        <span class="tag"><button class="tl" onclick={() => go('search', { q: label(x) })} title={t('tags.search_for', { tag: label(x) })}>{label(x)}</button><button class="tx" onclick={() => removeTag(x)} aria-label={t('tags.remove', { tag: label(x) })} title={t('tags.remove', { tag: label(x) })} data-testid="tag-remove">×</button></span>
      {/each}
    </dd>
  {/if}
  <dt>{t('info.state')}</dt>
  <dd>
    <span class="badge {file.integrity === 'ok' ? '' : 'neutral'}">{t('integrity.' + (file.integrity || 'ok'))}</span>
    {#if file.severity}<span class="badge neutral" data-testid="severity">{t('severity.' + file.severity)}</span>{/if}
    {#if file.integrity_detail}<div class="small muted">{file.integrity_detail}</div>{/if}
  </dd>
</dl>

<style>
  .tags { display: flex; flex-wrap: wrap; gap: 4px; }
  .tag { display: inline-flex; align-items: center; border: 1px solid var(--border); border-radius: 999px; overflow: hidden; font-size: .8rem; }
  .tag button { background: none; border: 0; color: var(--text); cursor: pointer; font: inherit; padding: 1px 6px; }
  .tag .tx { color: var(--text-2); padding: 1px 6px 1px 2px; }
  .tag .tx:hover { color: var(--danger, #c33); }
  dl { display: grid; grid-template-columns: max-content 1fr; gap: 6px 14px; margin: 0; font-size: .88rem; }
  dt { color: var(--muted); }
  dd { margin: 0; min-width: 0; display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  dl.compact { font-size: .82rem; gap: 3px 10px; }
</style>
