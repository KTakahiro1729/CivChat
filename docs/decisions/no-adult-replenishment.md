# No adult replenishment from the background population

対応 PR: #3
Decision: `engine.begin` no longer tops up living adults to `config['persons']` from the regional background. Population decline is to be handled by mechanisms inside the world, not by an engine refill.

- The initial cohort is filled by the first `begin` (marker `w["adults_filled"]`); only later top-ups are removed. Organization top-up is unchanged.
- New worlds get `w['no_adult_replenish']=1`. Saves without the key keep the old behaviour (no retroactive change).
- Legacy behaviour for new worlds: there is no environment-variable switch (`CIVCHAT_LEGACY_REPLENISH` is not read by any code; removed from this guidance, A-06).
- Basis: control runs (civchat_20y/control_experiments.md) showed 20 years without top-up left 30-55 fewer adults, with population and economy intact.
- Out of scope: wiring to world population or food (plan P2); a `--legacy` option in run.py.
