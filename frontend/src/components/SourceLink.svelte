<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (c) 2026 szillm -->
<script>
  // Link to the source code of the running version (AGPL-3.0 section 13); KS_SOURCE_URL changes it.
  import { t } from '../lib/i18n.js'
  import { app } from '../lib/state.svelte.js'
</script>

<a href={app.sourceUrl} target="_blank" rel="noopener noreferrer" data-testid="source-link">{t('about.source_code')}</a>
