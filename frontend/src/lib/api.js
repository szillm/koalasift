// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Fetch wrapper: JSON, auth redirect, first-write acknowledgement.
import { app, askAck } from './state.svelte.js'
import { sourceFilter } from './sources.svelte.js'
import { getLocale, t } from './i18n.js'

async function request(method, url, body, retry = true) {
  // global source filter: the server only returns entries of that source (lists)
  if (method === 'GET' && sourceFilter.prefix !== null && url.startsWith('/api/') && !/[?&]src=/.test(url)) {
    url += (url.includes('?') ? '&' : '?') + 'src=' + encodeURIComponent(sourceFilter.prefix)
  }
  const opt = { method, headers: { 'X-KoalaSift': '1', 'Accept-Language': getLocale() }, credentials: 'same-origin' }
  if (body !== undefined) {
    opt.headers['Content-Type'] = 'application/json'
    opt.body = JSON.stringify(body)
  }
  let res
  try {
    res = await fetch(url, opt)
  } catch (e) {
    // Behind a forward-auth proxy an expired SSO session turns API calls into a
    // cross-origin redirect, which fetch reports as a TypeError: reload to re-authenticate.
    if (e instanceof TypeError && navigator.onLine) location.reload()
    throw e
  }
  if (res.redirected && !new URL(res.url).pathname.startsWith('/api/')) {
    location.reload()
    throw new Error('reauth')
  }
  if (res.status === 401 && !url.endsWith('/api/login')) {
    app.authed = false
    throw new Error('login')
  }
  if (res.status === 428 && retry) {
    const ok = await askAck()
    if (!ok) { const err = new Error(t('api.cancelled')); err.cancelled = true; throw err }
    await request('PUT', '/api/prefs', { first_write_ack: true }, false)
    app.me && (app.me.first_write_ack = true)
    return request(method, url, body, false)
  }
  let data = null
  const ct = res.headers.get('content-type') || ''
  if (ct.includes('application/json')) data = await res.json()
  if (!res.ok) {
    const msg = data?.detail ? (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)) : res.statusText
    const err = new Error(msg)
    err.status = res.status
    throw err
  }
  return data
}

export const api = {
  get: (url) => request('GET', url),
  post: (url, body = {}) => request('POST', url, body),
  put: (url, body = {}) => request('PUT', url, body),
  del: (url) => request('DELETE', url),
}

export const thumbUrl = (f) => f?.thumb_url || (f?.thumb ? `/api/thumb/${f.sha256}.webp` : null)
// preview and original carry the content hash: after replace / undo the URL changes, so the
// browser never shows a cached picture of the old content
const ver = (f) => (f.sha256 ? `?v=${f.sha256.slice(0, 16)}` : '')
// phone layout: the smaller preview (1280 px) - less data over mobile networks
const phone = () => typeof document !== 'undefined' && document.documentElement.classList.contains('ks-phone')
export const previewUrl = (f) => f.preview_url || `/api/preview/${f.id}${ver(f)}${phone() ? (ver(f) ? '&' : '?') + 'size=m' : ''}`
export const originalUrl = (f) => f.original_url || `/api/original/${f.id}${ver(f)}`
