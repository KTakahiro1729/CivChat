# Goal inertia: last quarter's goal gets a bonus that grows with success and breaks on failure or mourning

対応 PR: #17
Why: goals were redrawn almost every quarter (74% change rate, `civil_life.act`), so they never became habits (docs: civchat_life_texture/diagnosis.md item 1, proposal E).

Decision:
- `goal_inertia.py`. In `civil_life.act` the previous goal gets `bonus` added to its score (needs*values + noise + affect `goal_bias` as before). `baseline` and `decision_scores` logging are unchanged.
- State per person in `life`: `inertia` (coefficient .5-1.5, drawn once, individual difference) and `commit` (0-1).
- `commit`: new goal -> .5; same goal and success -> +.2; same goal and failure -> -.4 (floor 0, cap 1).
- `bonus = .2 * inertia * commit * (1 - mourning) * (1 + 3*norm_bias(work))`.
  - Events: failures break it through `commit`. Bereavement (PR #14) scales it down by the current mourning level, so a fresh loss lets goals drift.
  - Emotions: unchanged; they still add `goal_bias`, which can outweigh the bonus (max .18 vs max .2*1.5*1.36).
  - Norms/emergence: a `work`-activity family norm moves stickiness by up to +-36%, same pattern as marriage (`norm_bias`). No new emergence op (YAGNI); if wanted later, add a per-region `w['goal_inertia'][region]` base like `w['marriage']`.
- Behaviour change: goals persist longer; action mix and `life_choice` events shift. There is no environment-variable switch (`CIVCHAT_GOAL_INERTIA_LEGACY` is not read by any code; removed from this guidance, A-06).
- Not done: goal-specific stickiness, aging effects, goal-driven target choice (travel destination, proposal F).

Measured (tools/goal_inertia_exp/ab.py, seeds 40001-3, year0 save, 5 years): goal change rate legacy .69-.75 -> default .47-.51 per year; population 890-900 in both; median cash year 5 legacy 222/234/235 vs default 227/238/234.
