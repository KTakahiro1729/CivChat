# World population follows the tracked cohort's births and deaths

対応 PR: #8
Decision: once a year (in `engine.finish`, after `community.year`) each region's `population` changes by `population * (births - deaths) / living tracked adults` of that region. The fixed quarterly rate (birth/death rate per thousand plus noise) is no longer applied to worlds that carry this rule.

- New worlds get `w['pop_tracked']=1`. Saves without the key keep the fixed rates (no retroactive change).
- Legacy behaviour for new worlds: there is no environment-variable switch (`CIVCHAT_LEGACY_POP` is not read by any code; removed from this guidance, A-06).
- Why: the world population was unrelated to any person's birth or death, so nothing in the cohort could move it. World population is read by demand (`society.clear`), public receipts (`community.budget`) and region weights of entrants (`engine.begin`), so this closes a real loop.
- Basis (3 seeds, temporary patch, 10 years): world population 218.5M -> 248-255M (+14-17%), cash median +2-8% at year 10 and +17-29% at year 20 (2 seeds), adult count unchanged.

Assumption: each tracked adult stands for `population / adults` people of the region, so the cohort's net rate is the region's rate. The tracked birth rate (a fixed 18% yearly chance for couples under 47) was not calibrated to the regional rates in `regions`, and the cohort is ~900 people, so yearly growth is noisy.

Revisit if: the cohort's net rate drifts far from the regional rates (here +1.7-3.5%/yr vs the old +0.8%/yr), the cohort shrinks below a few hundred, or births/deaths are later given per-region calibration.

Out of scope: food shortage to births/deaths (separate decision), marriage frequency.
