# Minors can die (infants, children, teens)

対応 PR: #21
Decision: once a year (`engine.finish`, before `community.year`) each living minor (`w['children']`, not yet adult, not born this year) dies with chance `hazard(age) * death_factor(region)`, capped at 0.5. Hazard per year: age 0: 5%, ages 1-4: 1.5%, ages 5-17: 0.4%. `death_factor` is the existing food-shortfall factor (1 + 2u), so shortage raises minor deaths too.

- A dead minor is marked `adult='dead'` and `died=<period>` (truthy, so every existing "minor" filter skips it; the record and name stay, ids do not collide). Its money goes to the first living parent.
- Event `death` is logged with `child`/`parents`. Parents get mourning (`bereavement.mourn_parents`, +0.5 each). The death is added to the region's deaths in `track_population`.
- New worlds get `w['minor_mortality']=1`; year0 branches are upgraded like `food_pressure`. Old saves keep "minors never die". There is no environment-variable switch (`CIVCHAT_LEGACY_MINOR_DEATH` is not read by any code; removed from this guidance, A-06).
- Basis (commit 68e47e5 + this change, 3 seeds x 10 years, pop_tracked and food_pressure on, `tools/minor_death_exp/ab.py`): minor deaths 18-31 per 10 years (legacy 0); mourning records at year 10 64-76 -> 107-117; adults 895-899 unchanged; world population at year 10 233-239M -> 226-237M; cumulative births 232-244 -> 224-257 (no feedback visible). Total deaths per 1000 people rise only from about 7 to about 9.5 because the tracked cohort has few infants (about 24 births a year).
- Not done: a regional/norm table in the style of PR #12 (YAGNI until rates are calibrated); adult death rates (only age 45+ at the moment, ~9 per 1000 adults) are untouched.

Assumption: the hazards are round numbers between modern and strongly pre-industrial rates, not calibrated. Revisit if a demographic table for the setting exists, if population still rises over ~2%/yr at year 20+, or if infant mortality should differ by region or norm.
