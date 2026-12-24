# Background adults: regional occupation mix and finance spread

対応 PR: #5
Decision: `engine.new_adult` draws background adults from a per-region occupation table (`init_pop.MIX`) instead of cloning one of the 36 seeded people uniformly; income, expenses, assets and debts get lognormal spread (`init_pop.spread`).

- Problem: 864 of 900 initial adults were clones of 12 people. 南湾/北境/東方 had two occupations each, farmers were ~4%, and every clone of an occupation had identical finances.
- New worlds get `w['init_v2']=1` (`engine.init`; `run.py` sets it when a year-0 branch is created). Saves without the key keep the old behaviour; there is no environment-variable legacy switch for new worlds (`CIVCHAT_LEGACY_INIT` is not read by any code; removed from this guidance, A-06).
- Weights in `MIX` are design assumptions (farming/herding largest outside Lyse), not calibrated. Prototypes are reused with an occupation override (農民 from person 17) so skills/preferences stay as before.
- Sites are unchanged: with 11 sites, each region's background lives in the prototype's site or a random site of the region.
- Out of scope: household/kin structure and ages (follow-up PR), organization finances (already random sized), calibration to data.
