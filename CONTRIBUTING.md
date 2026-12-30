# Contributing to KoalaSift

Thanks for helping! KoalaSift is a small project with one maintainer, so please keep
changes focused and explain the *why*.

## Reporting bugs and suggesting features

- Use the issue templates (**Bug report**, **Feature request**).
- Include the KoalaSift version (shown at the bottom of the sidebar), how you run it
  (`docker run`, Compose, split setup), the browser, and the relevant part of the logs
  (`docker logs koalasift`).
- **Never post real photos, file or folder names from your collection, names of people,
  IP addresses, host names or other personal data** in issues or pull requests. Describe the
  problem with generic names, or reproduce it with the synthetic test library
  (`tests/fixtures/generate.py`).
- Security issues: do not open a public issue, see [SECURITY.md](SECURITY.md).

## Pull requests

1. Open an issue first for larger changes, so we can agree on the approach.
2. Keep one topic per pull request; small commits with clear English messages.
3. **Code style:** Python 3.12, standard library first, type hints where they help, short
   docstrings explaining the *why*; Svelte 5 with runes; follow the existing structure and
   naming. Comments and docs in English. New source files start with the license header:
   ```
   SPDX-License-Identifier: AGPL-3.0-or-later
   Copyright (c) 2026 szillm
   ```
   (as a comment in the file's syntax).
4. **Translations:** every text shown in the interface or returned by the server exists in
   English **and** German (`frontend/src/lib/locales/{en,de}.json`,
   `backend/koalasift/locales/{en,de}.json`); use the terms from
   [docs/glossary.md](docs/glossary.md). `python3 tests/test_i18n.py` checks that both
   languages have the same keys.
5. **Tests – only with synthetic data:** never use real photos. The test library is
   generated reproducibly:
   ```sh
   mkdir -p data/synth
   docker run --rm --user "$(id -u):$(id -g)" --entrypoint python \
     -v "$PWD/tests:/tests:ro" -v "$PWD/data/synth:/out" \
     koalasift:local /tests/fixtures/generate.py /out/root --meta /out
   ```
   Then run at least `python3 tests/test_i18n.py` and `bash tests/thirdparty_fresh.sh`
   (a fresh instance like a new user, see [docs/releasing.md](docs/releasing.md) and
   [tests/fixtures/README.md](tests/fixtures/README.md)); for changes in a specific area also
   the matching `tests/e2e_*.py` and browser tests in `tests/ui/`.
6. **Nothing is deleted directly:** file actions must move into the cleanup folder, respect
   the dry run, be logged and be undoable.
7. **Contributor License Agreement:** on your first pull request the CLA check asks you to
   accept the [CLA](CLA.md) by posting a comment. You keep the copyright of your work; the
   CLA allows the maintainer to distribute it under the AGPL and under other licenses.

## Code of conduct

Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).
