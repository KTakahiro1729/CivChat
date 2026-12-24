# Unique person names

対応 PR: #1
Decision: `names.choose` redraws up to 20 times when the full name already belongs to an actor or child, then picks any unused given/family pair of the region. If the region is exhausted, a duplicate is accepted.

- Existing names are never renamed; only newly assigned names are affected.
- Legacy behaviour: set `w['legacy_names']`. There is no environment-variable switch (`CIVCHAT_LEGACY_NAMES` is not read by any code; removed from this guidance, A-06).
- Follow-up (outside this PR's file scope): expose a `--legacy` option in run.py that sets `legacy_names`.
- The library was not expanded; small regions (東方その他: 96 pairs) may still exhaust in very long runs.
