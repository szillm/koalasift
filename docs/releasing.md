# Releasing

The version number lives in the file `VERSION`; repository tag, Docker image and the version
shown in the web interface are always the same.

1. Run the tests on synthetic data (see `tests/fixtures/README.md`):
   `bash tests/thirdparty_fresh.sh` (fresh instance like a new user), the e2e suites and the
   browser tests, `python3 tests/test_i18n.py`.
2. Add a short section to `CHANGELOG.md` and raise `VERSION`.
3. Commit, then `git tag -a vX.Y.Z -m "Version X.Y.Z"` and `git push origin main vX.Y.Z`.
4. The tag starts `.github/workflows/release.yml`: it checks the tag against `VERSION`, builds
   the image for `linux/amd64` and `linux/arm64`, pushes `ghcr.io/<owner>/koalasift:<version>`
   and `:latest`, and creates a GitHub release from the changelog section. Tags with a suffix
   (`v0.9.0-beta.1`, `-rc.N`, `-alpha`) become pre-releases: the image gets only the version tag
   (no `:latest`) and the release is not marked as latest. For such a tag, `VERSION` contains the
   same suffix (`0.9.0-beta.1`) and the CHANGELOG section is `## [0.9.0-beta.1]`.

Every push is checked by `.github/workflows/check.yml`: gitleaks over the whole history,
`scripts/check_patterns.py` (private IP addresses, e-mail addresses, absolute home paths,
unexpected binary files) and the translation tests.
