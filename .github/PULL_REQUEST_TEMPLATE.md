## What and why

<!-- What does this change, and why? Link the issue if there is one. -->

## Checklist

- [ ] Tested with the synthetic test library only (no real photos or personal data anywhere)
- [ ] `python3 tests/test_i18n.py` passes; new texts exist in English **and** German
- [ ] Relevant tests run (`bash tests/thirdparty_fresh.sh`, matching `tests/e2e_*.py` / `tests/ui/*`)
- [ ] File actions respect the dry run, are logged and undoable
- [ ] New source files have the SPDX license header
- [ ] I have read and accepted the [Contributor License Agreement](../CLA.md) (the CLA check asks on the first pull request)
