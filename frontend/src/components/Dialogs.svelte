<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  import { srcLabel } from '../lib/sources.svelte.js'
  import { t } from '../lib/i18n.js'
  import { app, cleanupDir } from '../lib/state.svelte.js'
  import { bytes } from '../lib/format.js'
  import Modal from './Modal.svelte'

  let ackChecked = $state(false)
  const d = $derived(app.dialog)
  const plan = $derived.by(() => {
    if (!d || d.kind !== 'dry') return []
    const p = d.result.plan
    if (!p) return []
    if (Array.isArray(p)) return p
    return [p]
  })
</script>

{#if d?.kind === 'ack'}
  <Modal title={t('ack.title')} onclose={() => d.resolve(false)}>
    <p>{t('ack.text', { dir: cleanupDir() })}</p>
    <label class="row"><input type="checkbox" bind:checked={ackChecked} /> {t('ack.check')}</label>
    <div class="row"><span class="spacer"></span>
      <button class="btn" onclick={() => d.resolve(false)}>{t('common.cancel')}</button>
      <button class="btn primary" disabled={!ackChecked} onclick={() => d.resolve(true)}>{t('ack.ok')}</button>
    </div>
  </Modal>
{:else if d?.kind === 'dry'}
  <Modal title={t('dry.title')} wide onclose={() => d.resolve(true)}>
    {#if !plan.length}
      <p class="muted">{t('dry.none')}</p>
    {:else}
      <div class="plan">
        {#each plan.slice(0, 300) as p}
          <div class="item">
            {#if p.copy_from}
              {#if p.backup}
                <div><span class="badge">{t('dry.backup')}</span> <span class="path">{srcLabel(p.broken)}</span></div>
              {:else}
                <div><span class="badge red">{t('dry.move')}</span> <span class="path">{p.broken}</span></div>
                <div class="arrow">→ <span class="path">{p.broken_to}</span></div>
              {/if}
              <div><span class="badge green">{t('dry.copy')}</span> <span class="path">{p.copy_from}</span></div>
              <div class="arrow">→ <span class="path">{p.copy_to}</span></div>
            {:else if p.src}
              <div><span class="path">{p.src}</span> <span class="muted small">{bytes(p.size)}</span></div>
              <div class="arrow">→ <span class="path">{p.dst}</span></div>
              {#if p.companion}<div class="arrow small">+ {t('dry.live_video')} <span class="path">{p.companion}</span></div>{/if}
            {:else if p.path}
              <div><span class="badge red">{t('dry.delete')}</span> <span class="path">{srcLabel(p.path)}</span> <span class="muted small">{t('dry.files', { n: p.files })} · {bytes(p.bytes)}</span></div>
            {/if}
          </div>
        {/each}
        {#if plan.length > 300}<div class="muted">{t('common.and_more', { n: plan.length - 300 })}</div>{/if}
      </div>
    {/if}
    {#if d.result.errors?.length}
      <div><b>{t('dry.errors')}</b>
        {#each d.result.errors as e}<div class="small"><span class="path">{srcLabel(e.path)}</span>: {e.error}</div>{/each}
      </div>
    {/if}
    <div class="row"><span class="spacer"></span><button class="btn primary" onclick={() => d.resolve(true)}>{t('common.close')}</button></div>
  </Modal>
{:else if d?.kind === 'confirm'}
  <Modal title={d.title} onclose={() => d.resolve(d.cancelLabel ? null : false)}>
    <p style="white-space: pre-line">{d.text}</p>
    <div class="row"><span class="spacer"></span>
      {#if d.cancelLabel}<button class="btn" onclick={() => d.resolve(null)}>{t('common.cancel')}</button>{/if}
      <button class="btn" onclick={() => d.resolve(false)} data-testid="confirm-second">{d.cancelLabel || t('common.cancel')}</button>
      <button class="btn {d.danger ? 'danger' : 'primary'}" onclick={() => d.resolve(true)}>{d.okLabel || t('common.confirm')}</button>
    </div>
  </Modal>
{/if}

<style>
  .plan { display: flex; flex-direction: column; gap: 10px; max-height: 60vh; overflow: auto; }
  .item { background: var(--bg-2); border-radius: var(--radius-sm); padding: 10px 12px; display: flex; flex-direction: column; gap: 3px; }
  .arrow { padding-left: 14px; color: var(--muted); }
</style>
