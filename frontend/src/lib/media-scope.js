// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (c) 2026 szillm
// Line for confirmation dialogs of bulk actions: they only affect the media type shown.
import { t } from './i18n.js'
import { media } from './media.svelte.js'

export const scopeNote = () => (media.value === 'all' ? '' : '\n\n' + t('media.scope_' + media.value))
