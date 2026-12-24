# Marriage parameters are a per-region table that emergence can rewrite

対応 PR: #12
Decision (owner: implement options 1-3, with 3 as the core so that 1 and 2 change with emergence):
- `marriage.py`: `w['marriage'][region]={'trust':.35,'rate':.08}` (lazy, saved with the world). `community.year` reads trust threshold and yearly rate from it instead of the fixed .45 / .08.
- Family-norm correction (option 2): `ordinary_innovation.norm_bias(w,k,'family')` (±.12, from the person's beliefs in `ordinary_norms` whose activity is `family`) shifts the person's threshold by -.5*bias and rate by ×(1+3*bias).
- Emergence op (option 3): `adjust_marriage {field: trust|rate, value: |v|<=.1}` shifts the region table of the acting person's market. Limits: trust .2-.6, rate .02-.2. It is in `causal_rules.OPS` and `emergence.PORTABLE`. This is the only path from emergence to the table; norms change the correction, ops change the table.
- Default trust .35 (was .45; see civchat_10y_emergent/marriage_design_memo.md). There is no environment-variable switch (`CIVCHAT_MARRIAGE_LEGACY` is not read by any code; removed from this guidance, A-06).
- Initial table is uniform; regional differences come only from emergence. `warmup.graft` carries the table.
- Not done: divorce, matchmaking, age window (19-48), partner choice order, background-entry pairing (`community.py` .6/.9/.45).

Measured (tools/marriage_exp/ab.py, seeds 40001-3, year0 save, 5 years, marriages per year, years 1..5):
- legacy: 32/23/13/14/13, 35/21/17/15/16, 30/24/16/9/12
- default (.35): 42/24/16/19/16, 34/25/24/18/21, 33/25/25/13/13
- op up after year 1 (trust +.05, rate +.04 per region): year 2 = 35, 33, 36 (default 24, 25, 25); later years return to default (candidate supply limits it).
- op down (trust -.05, rate -.04): year 2 = 9, 13, 11; later 6-16, below default.
