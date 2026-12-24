# Initial households and kin for background adults

対応 PR: #6
Decision: with `init_v2`, `community.prepare` seeds households at period 0 by `seed_households` instead of promoting random "family" ties to marriages with exactly one child.

- Unmarried background adults (20+) at the same site are sorted by age and paired with adjacent people (probability .6 under 30, .9 for 30-54, .45 from 55, gap <= 8). Spouses end up close in age (mean gap ~0.5 years in a trial); accepted for simplicity.
- Each couple gets children via `init_pop.minor_ages`: children ever born ~ weights `BIRTHS`, births start at parent age 20-28; only children under 18 are materialised (older ones are outside the cohort). Result: ~34% of the population is under 18, ~85% of adults married.
- Main characters 03, 06, 07, 17, 19 get a spouse (added in `engine.begin` before the adult fill, so cohort size is unchanged) and the minor children listed in `init_pop.CANON`, per the 3.0 initial-world table. 01 is unchanged.
- Gated by `init_v2` like background-occupation-mix. (The `CIVCHAT_LEGACY_INIT` environment variable formerly mentioned here is not read by any code and does not switch anything; removed from this guidance, A-06.) Existing saves unchanged.
- Out of scope: grandparents/siblings, cross-site kin, remarriage, calibrating fertility to the regional birth rates.
