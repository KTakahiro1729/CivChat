# New-world run defaults

Decision (owner chose option B; Q2 and Q3 as recommended):

- A new world (`advance --start year0 --out X`) enables by default: stable event identity, artifact dependencies, warmup 10 years, and a checkpoint every year.
- `--warmup` defaults to 10 unless `--mortality-law` is given (the two are exclusive) or an explicit `--warmup` is passed.
- `--legacy-run` restores the previous behaviour in one flag. `--legacy-v58/v59` and `--upgrade-v59/v60` also skip the defaults.
- Existing saves are unaffected: the settings are stored as world markers (`event_identity_version`, `artifact_dependency_version`, `warmup`) exactly like `init_v2`/`pop_tracked`; defaults apply only when forking from year0.
- Not defaulted: `--phase off`, `--annual-review off` (external-ideation runs stay possible), and the demographic/political chains (decide after measurement).

## Addendum: naming rules and legacy markers (this PR)

- A new year0 world also gets `naming_rules=1`. `--legacy-run` now also skips the `init_v2`, `pop_tracked`, `food_pressure`, `minor_mortality`, `no_adult_replenish` and `naming_rules` markers (the `CIVCHAT_LEGACY_*` environment variables do not switch anything in the current code; the A/B tools under tools/ stop with an explanatory message instead -- see docs/decisions/optin-inventory-2026-12-16.md, A-06). Saves keep their own markers.
- Not defaulted (undecided, measure later): demographic cohorts -> cohort migration -> material economy; political/diplomatic, structural, affective, functional, opaque, causal, conditional-history. World assumptions (affect contagion, mortality law, credit term, sf-off, scenario files) stay explicit.
- Comparison (`tools/defaults_exp/ab.py`, commit 61fb3f7 + this PR, 10 years, 3 seeds, `--phase off --annual-review off`; seeds native/41/42; old = `--legacy-run`):

| metric (sum over 10y) | old (seeds a/b/c) | new (seeds a/b/c) |
|---|---|---|
| trade (regional) | 155 / 166 / 151 | 47 / 36 / 186 |
| sale | 2772 / 2757 / 2649 | 6893 / 6686 / 6149 |
| marriage | 160 / 155 / 153 | 82 / 85 / 84 |
| birth | 218 / 236 / 273 | 376 / 406 / 414 |
| death | 84 / 92 / 88 | 154 / 150 / 132 |
| living persons | 895 / 895 / 894 | 1044 / 1078 / 1038 |
| duplicate-name share % | 17.2 / 16.1 / 15.8 | 0 / 0 / 0 |

Reading: duplicate names disappear. Population, births, deaths and sales rise (warmup institutions, tracked births). Marriages roughly halve and regional trade is lower in 2 of 3 seeds (one seed is higher): both come from the default bundle as a whole, not isolated per item; cause not investigated. Runtime ~3.5 min per 10-year run incl. warmup.
- Universal travel (`--universal-travel`, PR 48) is also on by default for a new year0 world and off with `--legacy-run`. Its trade drop was within noise (13 seeds, mean -8, SE ~10; docs/decisions/universal-travel.md). The table above predates it.

## Addendum: interaction metrics (opt-in inventory, 2026-12-16)

- `--interaction-metrics` is also on by default for a new year0 world (stored as the `interaction_metrics_version` marker) and off with `--legacy-run`. It only records phenomenon interaction counts and does not change world dynamics; existing saves are unaffected.
