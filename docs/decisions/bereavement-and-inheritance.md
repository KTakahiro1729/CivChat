# Bereavement and inheritance follow bond depth and leave a decaying mourning state

対応 PR: #14
Problem (life-texture diagnosis #4): 84 deaths gave 43 bereaved emotion records (same-location family only, `awareness='unverified'`, so they never touched `affect_state`); depth of the bond was not recorded; heirs were 38/84 mere acquaintances; loss left no lasting trace.

Decision (smallest version, new module `bereavement.py`):
- Depth of a bond: `depth(w,dead,k)` = mean(trust, affinity) of the stronger tie direction, +.3 if family, +.2 if spouse/parent/child. Not capped.
- Bereaved = living persons with depth >= .5, wherever they live (was: same-location family). Each gets a death emotion record every time (role `bereaved`, rate 1.0; context carries `other` and `depth`). The record is no longer `unverified`, so it feeds `affect_state` like other emotions.
- Mourning state: `w['mourning'][k]={level,period,of}`. Death adds `min(1,depth)*.5` to the current level (cap 1); level decays x.85 per quarter (about .52 after 1 year, .27 after 2). `affect_dynamics.snapshot` adds a sadness-shaped vector (`VECTORS['悲しみ']*level`) on top of the stored state; `own()` is the stored state and is what `ingest`/`consume` use, so mourning is never baked into the stored vector. Later choices change through the existing consumers (goal/activity/acceptance bias), no new consumer.
- Inheritance: the single heir is the candidate with the highest `depth` (was: child > family > trust). Estate handling is otherwise unchanged.
- Scope: no new economy path, no change to who dies, no norms/naming/marriage code. Not done: split inheritance, funerals, grief-specific goals, memory entries for the dead.
- Legacy: there is no environment-variable switch (`CIVCHAT_BEREAVEMENT_LEGACY` is not read by any code; removed from this guidance, A-06).

Measured (tools/bereavement_exp/ab.py, seeds 40001-3, year0 save, 5 years):
- Deaths per year and population are identical in both modes (mourning does not change mortality or births).
- Death emotion records per death (cumulative, 5 years): legacy 19/43, 24/45, 14/40 (mean .45); default 29/43, 31/45, 26/40 (mean .68). Every bereaved person gets a mourning entry.
- Median cash of living persons, year 5: legacy 224.1/235.9/236.1; default 222.0/234.4/234.9 (within 1%, noise level).
- Records per death stay below 1 because many dead have no tie with depth >= .5; that is a relationship-data limit (97% of ties are acquaintance), not a bereavement-code limit.
