# Composite norms are capped; the norm registry can reach a quasi-steady state

対応 PR: #18
Decision: optional env flag, default off (legacy behavior and existing saves unchanged).
- The composite-norm member cap in `ordinary_innovation.combine_norms` is fixed: 512 when structural evolution is on, otherwise 0 (D-05). It is not configurable: `CIVCHAT_NORM_COMPOSITE_CAP` is not read by any code and was removed from this guidance. At most that many composite norms (`norm:<hash>`, built from two practice norms) exist in `w['ordinary_norms']`. When a new composite arises at the cap, the least-held composite (oldest on ties) is evicted from the registry and from every live person's beliefs (`evict_composite`, event `ordinary_norm_forgotten`). Births continue, the count does not grow.
- Considered and dropped: forgetting norms nobody holds for N years. Measured (seeds 40001-3, 10 years, no emergence): every registry norm has at least one live holder, so the rule removed 0-1 norms. Norm growth comes from held norms, not orphans.
- Not touched: `practice:region:activity` norms. They are bounded by region x activity (about 100) but still grow slowly within 10 years (33-37 at year 10 with the cap vs 36-44 without; 10-12 at year 1).

Measured (tools/norm_exp/run.py, year0 save, seeds 40001-3, 10 years, norms / composites at year 10):
- off: 36/9, 44/14, 43/14, composites still rising (+2-4/yr).
- cap 8: 35/8, 38/8, 37/8. Composites flat at 8 from year 7-9; evictions 1-6/yr and 4-5 new composites/yr from year 6, so norms keep changing.
- Choose N near the desired steady count; 8 is only what was tested.
