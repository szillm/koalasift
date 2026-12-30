<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import { srcLabel } from '../lib/sources.svelte.js'
  import { t } from '../lib/i18n.js'
  import { bytes, camera, clock, dateTime, resolution } from '../lib/format.js'
  import { folderLink } from '../lib/router.svelte.js'
  import { app } from '../lib/state.svelte.js'
  let { file, compact = false } = $props()
  const hostPath = $derived(app.me?.host_library_path ? `${app.me.host_library_path.replace(/\/$/, '')}/${file.path}` : null)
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
  <dt>{t('info.state')}</dt>
  <dd>
    <span class="badge {file.integrity === 'ok' ? '' : 'neutral'}">{t('integrity.' + (file.integrity || 'ok'))}</span>
    {#if file.severity}<span class="badge neutral" data-testid="severity">{t('severity.' + file.severity)}</span>{/if}
    {#if file.integrity_detail}<div class="small muted">{file.integrity_detail}</div>{/if}
  </dd>
</dl>

<style>
  dl { display: grid; grid-template-columns: max-content 1fr; gap: 6px 14px; margin: 0; font-size: .88rem; }
  dt { color: var(--muted); }
  dd { margin: 0; min-width: 0; display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  dl.compact { font-size: .82rem; gap: 3px 10px; }
</style>
