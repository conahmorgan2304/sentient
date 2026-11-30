# Sentient development rules

Follow these rules for all Sentient development. See [CLAUDE.md](CLAUDE.md)
for existing project guidance.

- Investigate and fix root causes.
- Check existing functionality before introducing new features.
- Preserve working features and backward compatibility.
- Avoid unnecessary complexity and duplicated functionality.
- Protect household privacy, security and device safety.
- Add regression tests for bug fixes.
- Run syntax validation, relevant tests and linting before committing.
- Never weaken tests simply to make them pass.
- Include an appropriate version bump for releasable changes.
- Every version bump needs a What's New entry: add one to three short, plain
  British English notes for the new version to `NOTES` in
  `custom_components/sentient/whatsnew.py` (what changed for the household,
  not how). Add each note to `frontend/i18n/house/en.json` (kept sorted) and
  translate it in every `frontend/i18n/house/<lang>.json`. CI fails when the
  manifest version has no notes or a note is missing from a language.
- Translate every new or changed Settings, service and entity text: keep
  `strings.json` and `translations/en.json` identical, and add the same keys to
  every other file in `translations/`. CI fails when a language is missing a key.
- Review changes for conflicts, performance problems and regressions.
- Claim that tests passed only after verifying the results.
- Report unresolved issues before marking a pull request ready for merging.
- Obtain explicit repository owner approval before merging a pull request or
  publishing a release, including when a merge triggers an automatic release.
