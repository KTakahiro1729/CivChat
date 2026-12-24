# Naming parameters are a per-region table that emergence can rewrite

対応 PR: #16
Decision (owner: option 1 of civchat_naming_culture/design.md, no initial regional differences):
- `naming.py`: `w['naming'][region]={'kin':.6,'fashion':.4,'faith':2.5,'inherit':<library value>}` (lazy, saved with the world). `names.pick` reads them instead of the fixed constants (parent's given-name bonus, per-exposure weight, faith-name weight, surname inheritance probability).
- Norm correction: `norm_bias(first parent,'family')` adds 3x to `kin`; `norm_bias(...,'social')` scales `fashion` by (1+3x).
- Emergence op `adjust_naming {field: kin|fashion|faith|inherit, value: |v|<=.2}` shifts the acting person's market table. Limits: kin 0-2, fashion 0-1.2, faith .5-5, inherit .3-1. In `causal_rules.OPS` and `emergence.PORTABLE`.
- Defaults equal the old constants, so output is unchanged until an op or norm acts. There is no environment-variable switch (`CIVCHAT_NAMING_LEGACY` is not read by any code; removed from this guidance, A-06). Uniqueness (`legacy_names`) is independent.
- Not done: surname rules (patronym), occupation/family names, vocabulary growth.
- Check: test_naming.py (600 births, parent name 'ミラ': kin -> share is in the PR description).
