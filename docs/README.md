# docs/ 目次

このフォルダの文書の案内。各文書が何の正本かだけを示し、内容の要約や機能の説明は各文書自体に譲る。

## 仕様書

現行仕様の正本。実装と食い違う場合は、まずここが現行かどうかを疑うこと。

- [cumulative-emergence.md](cumulative-emergence.md) — 累積創発（v6.0）の仕様
- [authoritative-material-economy.md](authoritative-material-economy.md) — 地域物資台帳の仕様
- [demographic-cohorts.md](demographic-cohorts.md) — 権威年齢コホートの仕様
- [cohort-migration.md](cohort-migration.md) — コホート移住の仕様
- [conditional-history.md](conditional-history.md) — 条件付き歴史復元の仕様
- [causal-opportunities.md](causal-opportunities.md) — 未知機会の因果実行の仕様
- [opaque-dynamics.md](opaque-dynamics.md) — 不透明現象の系譜の仕様
- [bounded-historical-refinement.md](bounded-historical-refinement.md) — 有界な歴史精緻化の仕様
- [political-history.md](political-history.md) — 政治史の仕様
- [negotiated-diplomacy-observation.md](negotiated-diplomacy-observation.md) — 交渉外交と観測の分離の仕様
- [relational-emergence.md](relational-emergence.md) — 関係創発の仕様
- [structural-evolution.md](structural-evolution.md) — 構造進化の仕様
- [functional-culture.md](functional-culture.md) — 機能的文化依存の仕様
- [observation-metrics.md](observation-metrics.md) — 観測基盤（N0）の仕様

## 判断記録（decisions/）

なぜそう決めたかの正本。仕様の読み替えや廃止の判断はここを根拠にする。各記録の冒頭に対応 PR を記す運用（遡及分は特定できたものだけ付記済み）。

- [unique-person-names.md](decisions/unique-person-names.md) — 人名の重複回避
- [one-name-per-life.md](decisions/one-name-per-life.md) — 一生一つの名前
- [naming-as-culture.md](decisions/naming-as-culture.md) — 命名を文化機構に
- [naming-rules.md](decisions/naming-rules.md) — 地域規則による名前生成
- [marriage-as-culture.md](decisions/marriage-as-culture.md) — 婚姻を文化機構に
- [background-occupation-mix.md](decisions/background-occupation-mix.md) — 背景住民の職業・財務の多様化（init_v2）
- [occupation-change-income-skills.md](decisions/occupation-change-income-skills.md) — 職業変更で産業区分と所得は追随し、特技は個人の蓄積として残る判断
- [background-households.md](decisions/background-households.md) — 背景住民の世帯・親族の生成（init_v2）
- [no-adult-replenishment.md](decisions/no-adult-replenishment.md) — 成人補充の廃止
- [population-from-tracked-births-deaths.md](decisions/population-from-tracked-births-deaths.md) — 人口を追跡出生・死亡で駆動
- [food-shortfall-to-births-deaths.md](decisions/food-shortfall-to-births-deaths.md) — 食料不足から出生・死亡への接続
- [minor-mortality.md](decisions/minor-mortality.md) — 未成年死亡の追加
- [bereavement-and-inheritance.md](decisions/bereavement-and-inheritance.md) — 死別と相続、減衰する喪
- [goal-inertia.md](decisions/goal-inertia.md) — 目標慣性
- [norm-composite-cap.md](decisions/norm-composite-cap.md) — 複合規範の上限と退避
- [prehistory-warmup.md](decisions/prehistory-warmup.md) — 前史ウォームアップの移植範囲
- [life-timeline-readonly.md](decisions/life-timeline-readonly.md) — `run.py life` を読み取り専用に
- [lossless-event-archive.md](decisions/lossless-event-archive.md) — イベント履歴の無損失アーカイブ
- [versioned-storage-runtime.md](decisions/versioned-storage-runtime.md) — アーカイブ互換と現行ランタイムの分離
- [history-sharing.md](decisions/history-sharing.md) — 歴史共有の配布形式の方針
- [world-law-experiments.md](decisions/world-law-experiments.md) — 世界法則実験の扱い
- [experiment-reliability.md](decisions/experiment-reliability.md) — 実験の再現性・封印と検証
- [migrant-identity-fixed-before-constraints.md](decisions/migrant-identity-fixed-before-constraints.md) — 移住者の身元確定と拒否記録の監査

## スキーマ・検証データ

コードと検証が参照するデータであり、文書ではない。

- イベントスキーマ: `demographic_event_schema.jsonl`、`cohort_migration_event_schema.jsonl`、`material_economy_event_schema.jsonl`
- 検証データ: `demographic_validation.json`、`cohort_migration_validation.json`、`material_validation.json`、`refinement_validation.json`
- 計測データ: `gate_session_benchmark.json`
