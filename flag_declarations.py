"""Single declaration table for the `advance` feature flags.

Plan: flag-declaration unification (rethink proposal B, 2026-12-20).
This module is the one place that declares every `advance` option:
its option strings, argparse kind / type / choices / default / help,
its provisional species (plan 3.9 (i)-(iv)), whether it is isolated
behind `--experimental`, its RNG domain and touched state keys
(both provisional transcriptions where the wiring does not state
them directly), its `all_on` membership, and the flag_baseline
config composition. Derived from it:

- cli_commands/advance.register(): the argparse definitions;
- cli_commands/advance.run(): the isolated-feature check
  (isolated_names) and the year-zero-only check (year_zero_names);
- .github/scripts/sim_chain.py: the year-zero flag stripping for
  continuation segments (year_zero_value_counts);
- tools/flag_baseline.CONFIGS and its all_on row
  (derive_baseline_configs).

The `requires` field is the structured form of the dependency the
help strings state in prose ("requires --stances"): the module
dependencies procedure_versions -> stances, institution_links ->
institution_slots and procedure_archive_capacity ->
procedure_versions are declared here, in this one table, and
cli_commands/advance validates them through
dependency_violations() (large review 2026-12-20, U-29). Dependencies
of flags whose configure() wiring predates this field keep their
hand-written checks in advance.run() for now.

Species values are provisional transcriptions of the current
guarantee practice, NOT final classifications (plan 3.9 assigns
final classification to the unit that touches each flag):
activation flags covered by a baseline config are "i/ii", value
arguments and run controls are "iv", record/observation layers
are "iii". Likewise, isolated membership and all_on membership
transcribe current behaviour exactly: a flag that is not isolated
today declares isolated=False explicitly, and a flag absent from
all_on today declares all_on=None explicitly, so the choice is
visible in the declaration instead of a silent omission in a
separate hand-written list. Changing either membership is a
behaviour change and needs its own unit (it moves the golden).

Not derived from this table (deliberately, to keep behaviour
identical): the value-validation logic and the configure() calls
in advance.run() (each feature module takes different arguments),
and the flags of every other subcommand.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Flag:
    options: tuple          # option strings, e.g. ("--learning",)
    dest: str
    action: str             # 'store_true' | 'store' | 'append'
    type_name: object       # None | "int" | "float"
    choices: object         # None | tuple | ("__range__", lo, hi)
    has_default: bool
    default: object
    help: object            # None | str
    metavar: object         # None | str
    group: object           # None | mutually-exclusive group name
    species: str            # provisional: "i/ii" | "iii" | "iv"
    isolated: bool          # requires --experimental (current behaviour)
    rng_domain: object      # None | str (provisional)
    state_keys: object      # None | tuple of world keys set in advance.py
    all_on: object          # None | tuple of value tokens for all_on
    requires: object = None  # None | tuple of dests this flag depends on
    nargs: object = None    # None | int (multi-value options, e.g. 4)
    year_zero_only: bool = False  # run.py rejects it at period != 0


FLAGS = (
    Flag(options=('--experimental',), dest='experimental', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable isolated experimental features; required with --demographic-cohorts, --cohort-migration, --conditional-history, --causal-opportunities, --opaque-dynamics, --mortality-law and the other experimental flags (opt-in inventory 2026-12-16)', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--start',), dest='start', action='store', type_name=None, choices=('latest', 'year0'), has_default=True, default='latest', help=None, metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--run',), dest='run', action='store', type_name=None, choices=None, has_default=False, default=None, help='existing save instead of --start', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--out',), dest='out', action='store', type_name=None, choices=None, has_default=False, default=None, help='new independent branch', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--years',), dest='years', action='store', type_name='int', choices=None, has_default=False, default=None, help=None, metavar=None, group='years_seasons', species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--seasons',), dest='seasons', action='store', type_name='int', choices=None, has_default=False, default=None, help=None, metavar=None, group='years_seasons', species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--phase',), dest='phase', action='store', type_name=None, choices=('keep', 'on', 'off', 'alternating'), has_default=True, default='keep', help=None, metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--schedule',), dest='schedule', action='store', type_name=None, choices=None, has_default=False, default=None, help=None, metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--warmup',), dest='warmup', action='store', type_name='int', choices=None, has_default=False, default=None, help='prehistory years (year0 start only; default 10 for a new world, 0 with --legacy-run or --mortality-law): carry institutions and norms, not persons', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--legacy-run',), dest='legacy_run', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='new year0 world with the previous behaviour: no default stable-event-identity, artifact-dependencies, warmup 10, yearly checkpoints, naming rules, or the init/pop/food/minor-mortality/no-replenish markers', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--opaque-dynamics',), dest='opaque_dynamics', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='experimental continuing and derived unnamed phenomena; independent branch', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--causal-opportunities',), dest='causal_opportunities', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='activate experimental opaque material effects from conditional opportunities; independent branch', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--material-economy',), dest='material_economy', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='experimental quarterly material ledger; requires authoritative cohorts and independent branch', metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--material-scenario',), dest='material_scenario', action='store', type_name=None, choices=None, has_default=False, default=None, help='JSON production profile, shocks and freight closures; requires --material-economy', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--cohort-migration',), dest='cohort_migration', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='conserved age-cohort migration, independent branch with demographic cohorts', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--migration-rate-bps',), dest='migration_rate_bps', action='store', type_name='int', choices=None, has_default=False, default=None, help='annual mobility rate for ages 18–46, 0..1000', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--migration-sizing',), dest='migration_sizing', action='store', type_name=None, choices=('unbounded', 'initial-destination-size'), has_default=False, default=None, help='experimental destination-size friction sensitivity', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--migration-closures',), dest='migration_closures', action='store', type_name=None, choices=None, has_default=False, default=None, help='JSON list of committed region-corridor closures', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--cohort-allocation',), dest='cohort_allocation', action='store', type_name=None, choices=('conditional-v1', 'numpy-pcg64-hypergeom-v1'), has_default=False, default=None, help='optional pinned identity sampler; requires --demographic-cohorts', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--demographic-cohorts',), dest='demographic_cohorts', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='authoritative age-cohort population experiment; independent branch, Python 3.12+', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--conditional-history',), dest='conditional_history', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='experimental read-only conditional population history; independent branch', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--observe-count',), dest='observe_count', action='store', type_name='int', choices=None, has_default=False, default=None, help='number of observed actors, not simulation population; independent branch', metavar=None, group=None, species='iii', isolated=False, rng_domain=None, state_keys=None, all_on=('100',)),
    Flag(options=('--observe-log',), dest='observe_log', action='store', type_name=None, choices=('full', 'observed', 'summary'), has_default=False, default=None, help='checkpoint log retention, full journal unchanged; independent branch', metavar=None, group=None, species='iii', isolated=False, rng_domain=None, state_keys=None, all_on=('observed',)),
    Flag(options=('--diplomatic-negotiation',), dest='diplomatic_negotiation', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable negotiated agreements and commodity-aware trade; independent branch', metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--political-history',), dest='political_history', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable experimental government, diplomacy and transport dynamics on an independent branch', metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--artifact-dependencies',), dest='artifact_dependencies', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='track physical schema-2 production provenance; independent branch', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=('artifact_dependency_version',), all_on=None),
    Flag(options=('--universal-travel',), dest='universal_travel', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='every person evaluates travel by motive; on by default for a new year0 world, off with --legacy-run', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=('universal_travel',), all_on=None),
    Flag(options=('--stable-event-identity',), dest='stable_event_identity', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='separate experienced-event randomness from journal IDs; independent branch', metavar=None, group=None, species='iv', isolated=False, rng_domain='event-identity', state_keys=None, all_on=None),
    Flag(options=('--checkpoint-each-year',), dest='checkpoint_each_year', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='commit yearly without reloading, in addition to gates and final target', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--ordinary-credit-term',), dest='ordinary_credit_term', action='store', type_name='int', choices=('__range__', 1, 41), has_default=False, default=None, help='experimental ordinary loan/credit maturity in seasons; independent branch', metavar='1..40', group=None, species='iv', isolated=True, rng_domain=None, state_keys=('ordinary_credit_term',), all_on=('12',)),
    Flag(options=('--background-strength',), dest='background_strength', action='store', type_name='float', choices=None, has_default=False, default=None, help='background sector strength (T4): 1.0 is legacy behaviour, 0 is the closed-economy baseline with no background purchases; independent branch', metavar='FLOAT', group=None, species='iv', isolated=True, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--supply-principle',), dest='supply_principle', action='store', type_name=None, choices=('activity', 'need', 'unconditional', 'random', 'relational', 'creative', 'none'), has_default=False, default=None, help='supply principle for the background sector (Q7 experiment): how the seasonal purchase envelope is weighted across actors; activity is the legacy basis, none pays no background purchase; stored in the world at configure time, so continuation segments keep the principle without re-passing the flag; independent branch', metavar=None, group=None, species='i', isolated=True, rng_domain=None, state_keys=('supply_principle',), all_on=None),
    Flag(options=('--q6-bothstop',), dest='q6_bothstop', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='Q6 law-identification condition (a): stop the living-cost collection side of law 12 (due still fixed, no arrears accrued, household-spent accounting kept); combine with --background-strength 0 for the income side; stored in the world at configure time; new year-zero branch only', metavar=None, group=None, species='i', isolated=True, rng_domain=None, state_keys=('law_id',), all_on=None, year_zero_only=True),
    Flag(options=('--q6-internal',), dest='q6_internal', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='Q6 law-identification condition (b): internal marketisation on the (a) base: living-cost payments go to the producers of the household goods (basket split, previous-period output proportions, PUBLIC producers excluded) instead of the background sector; stored in the world at configure time; new year-zero branch only', metavar=None, group=None, species='i', isolated=True, rng_domain=None, state_keys=('law_id',), all_on=None, year_zero_only=True),
    Flag(options=('--q6-noprof',), dest='q6_noprof', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='Q6 law-identification condition (c): the food industry is excluded from the initial world at branch creation and gated out of later entry; stored in the world at configure time; new year-zero branch only', metavar=None, group=None, species='i', isolated=True, rng_domain=None, state_keys=('law_id',), all_on=None, year_zero_only=True),
    Flag(options=('--q6-notrade',), dest='q6_notrade', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='Q6 law-identification condition (d): inter-actor sales are stopped (engine.sell and society.bargain never execute; social, family and aid exchanges remain); stored in the world at configure time; new year-zero branch only', metavar=None, group=None, species='i', isolated=True, rng_domain=None, state_keys=('law_id',), all_on=None, year_zero_only=True),
    Flag(options=('--prepare-only',), dest='prepare_only', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='commit a new year-zero branch and its plan without advancing a season', metavar=None, group=None, species='iv', isolated=True, rng_domain=None, state_keys=None, all_on=None, year_zero_only=True),
    Flag(options=('--annual-review',), dest='annual_review', action='store', type_name=None, choices=('on', 'off'), has_default=False, default=None, help='external annual review gate only; new independent branch', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=('on',)),
    Flag(options=('--sf-off',), dest='sf_off', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='disable future-mining physics in a new year-zero branch', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=(), year_zero_only=True),
    Flag(options=('--learning',), dest='learning', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the domain-generic learning foundation in a new year-zero branch', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=(), year_zero_only=True),
    Flag(options=('--learning-teaching',), dest='learning_teaching', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable P5 teaching (stage 2 outcome feedback and stage 3a hypothesis transmission between holders) in a new year-zero branch; requires --learning', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=(), year_zero_only=True),
    Flag(options=('--learning-teach-trust-coef',), dest='learning_teach_trust_coef', action='store', type_name='float', choices=None, has_default=False, default=None, help='coefficient of the sender teaching track record in the adoption score for transmitted hypotheses (P5); 0 (default) removes the term; requires --learning-teaching', metavar='FLOAT', group=None, species='iv', isolated=True, rng_domain=None, state_keys=None, all_on=None, year_zero_only=True),
    Flag(options=('--history-records',), dest='history_records', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the P1 history record layer (typed refs, motion ids, symmetric decision records) in a new year-zero branch', metavar=None, group=None, species='iii', isolated=True, rng_domain=None, state_keys=None, all_on=(), year_zero_only=True),
    Flag(options=('--econ-records',), dest='econ_records', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the N1 econ record layer (exchange/obligation vessels, naming acts) in a new year-zero branch', metavar=None, group=None, species='iii', isolated=True, rng_domain=None, state_keys=None, all_on=(), year_zero_only=True),
    Flag(options=('--axiom-records',), dest='axiom_records', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the C-0 axiom-inspection additional records (axiom_record_version=1: choice aggregates for purchase/life goal/activity, contract offers, holding changes, yearly preference snapshots; observation only, consumes no randomness) in a new year-zero branch', metavar=None, group=None, species='iii', isolated=True, rng_domain=None, state_keys=None, all_on=(), year_zero_only=True),
    Flag(options=('--precedent',), dest='precedent', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the P3 precedent reading (A-2: governance votes read the institution archive) in a new year-zero branch; requires --history-records', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=(), year_zero_only=True),
    Flag(options=('--governance-boundary',), dest='governance_boundary', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the T3 execution boundary (D3: passed governance changes apply together at the end of the vote round, judged under the previous settings, with append-only rule versions) in a new year-zero branch', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=(), year_zero_only=True),
    Flag(options=('--background-terms',), dest='background_terms', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the N4 consideration terms for the background sector (level B1: purchases settle in currency and in kind under the recorded supply conditions) in a new year-zero branch', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=(), year_zero_only=True),
    Flag(options=('--norm-claims',), dest='norm_claims', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the T5 explicit causal binding for published norm claims (a claim bound to no activity is recorded with binding=None: a record with no effect) in a new year-zero branch', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=(), year_zero_only=True),
    Flag(options=('--world-records',), dest='world_records', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the N8 in-world records (dictionary compression in world archives, undecodable obligations frozen as residues, evidential/constitutive record modes) in a new year-zero branch; requires --history-records and --econ-records', metavar=None, group=None, species='iii', isolated=True, rng_domain=None, state_keys=None, all_on=(), year_zero_only=True),
    Flag(options=('--stances',), dest='stances', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the P6a ADOPT_STANCE instrument (institutions adopt and repeal official stances through governance motions; content types are registered, stances are versioned) in a new year-zero branch', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=(), year_zero_only=True),
    Flag(options=('--lifecourse',), dest='lifecourse', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the P8 life-course layer (transition history with costs, the rare costly occupation-change path, the reputation adapter with inheritance, cohort derivation) in a new year-zero branch', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=(), year_zero_only=True),
    Flag(options=('--emotion-evolution',), dest='emotion_evolution', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the P9 emotion trait evolution (inheritance with copy error at majority, contact transmission with a commitment/experience bias, official emotion profiles as stances, hybridization from co-occurring emotions) in a new year-zero branch; requires --stances for the official profile', metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--emotion-copy-error',), dest='emotion_copy_error', action='store', type_name='float', choices=None, has_default=False, default=None, help='per-element copy error rate for trait inheritance (P9); default 0; requires --emotion-evolution', metavar='RATE', group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--emotion-transmission',), dest='emotion_transmission', action='store', type_name='float', choices=None, has_default=False, default=None, help='per-season contact transmission rate for emotion traits (P9); default 0; requires --emotion-evolution', metavar='RATE', group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--emotion-hybrid',), dest='emotion_hybrid', action='store', type_name='float', choices=None, has_default=False, default=None, help='per-pair hybridization rate for co-occurring emotions (P9); default 0; requires --emotion-evolution', metavar='RATE', group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--emotion-shuffle',), dest='emotion_shuffle', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='run every contact transmission with senders drawn from other locations (the P10 drift baseline: same world and rates, transmission only is replaced by the shuffle control); stored in the world at configure time, so continuation segments keep the mode without re-passing the flag; requires --emotion-evolution', metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--emotion-m1-readout',), dest='emotion_m1_readout', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='read the evolved M1 trait rows back into emotion generation (M1 readout connection): emotions.observe uses the bearer\'s evolved M1 row as its tendencies instead of re-deriving them from seed and preferences (no second preference multiplier); bearers without a trait row keep the conventional derivation; stored in the world at configure time, so continuation segments keep the mode without re-passing the flag; requires --emotion-evolution', metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=('emotion_m1_readout',), all_on=None),
    Flag(options=('--emotion-m2-readout',), dest='emotion_m2_readout', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='read the evolved M2 trait rows back into affect-state updates (M2 readout connection): affect_dynamics.ingest uses the bearer\'s evolved M2 row as the base coefficient vector instead of the species VECTORS entry (the affective_culture concept correction still applies on top); bearers without a trait row keep the species vector; stored in the world at configure time, so continuation segments keep the mode without re-passing the flag; requires --emotion-evolution', metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=('emotion_m2_readout',), all_on=None),
    Flag(options=('--emotion-category-competition',), dest='emotion_category_competition', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the N-1 category competition between emotion categories (within each bearer, two M1 categories compete each season and tendency moves from the lower to the higher, conserving the bearer total); this switch is the experiment variable of the N-1 comparison (plan 3.9 species (i)); stored in the world at configure time, so continuation segments keep the mode without re-passing the flag; requires --emotion-evolution', metavar=None, group=None, species='i', isolated=False, rng_domain='emotion-evolution:compete', state_keys=('emotion_category_competition',), all_on=None),
    Flag(options=('--emotion-competition',), dest='emotion_competition', action='store', type_name='float', choices=None, has_default=False, default=None, help='per-season category competition rate for emotion traits (N-1); default 0; requires --emotion-evolution and --emotion-category-competition', metavar='RATE', group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--separation-window',), dest='separation_window', action='store', type_name=None, choices=None, has_default=False, default=None, help='declare a separation window between two sites (item 28): while journal period START <= p < END, travel, postal exchange and migration between the pair are suppressed and the window opening/closing is journalled; stored in the world at configure time, so continuation segments keep the window without re-passing the flag; new year-zero branch only', metavar=('SITE_A', 'SITE_B', 'START', 'END'), group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=('separation_window',), all_on=('リュセ市', 'ヴァルノ王都', '2', '4'), nargs=4, year_zero_only=True),
    Flag(options=('--media',), dest='media', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the N5 media instrument (institutions designate media by function through ADOPT_STANCE; acceptance of objects is learned) in a new year-zero branch; requires --stances; when the designation states dues_units, dues settle in the designated object through media.settle and members short of stock pay cash; a designation without dues_units leaves dues in cash', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=(), year_zero_only=True),
    Flag(options=('--dissonance',), dest='dissonance', action='store_true', type_name=None, choices=None, has_default=False, default=None, help="enable the P6c dissonance detection (an official stance whose implied predictions do worse than a member's own belief on the member's own evidence is recorded as a dissonance, with its resolution path observed) in a new year-zero branch; requires --learning and --stances", metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--constraint-tools',), dest='constraint_tools', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the P7 constraint tools (institutions adopt catalog tools through ADOPT_STANCE: automatic motion fees and review cycles, discretionary dissonance fines; the catalog is a closed schema, which is the physical boundary check) in a new year-zero branch; requires --stances', metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--stance-proposals',), dest='stance_proposals', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the stance adoption proposer (governance endogenous motions may propose adopting a hypothesis shared by a majority of belief-holding members, a medium designating an object held by a majority of members when --media is also enabled, or a catalog constraint tool, as an official stance; the proposal is only a motion and adoption is still decided by the vote) in a new year-zero branch; requires --stances', metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=None, year_zero_only=True),
    Flag(options=('--prices',), dest='prices', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the N6 generalized prices and activity costs (a price is an exchange condition between objects; a single-medium price table exists only under a medium designation; costs are denominated in cash, objects or time) in a new year-zero branch; enabling the layer only -- no run-path settlement calls prices.settle_at_price yet', metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--institution-links',), dest='institution_links', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the N11 cross-cutting institution transitions (conditional multi-operation transitions over all slots, inheritance as a cross transition, multi-parent lineage DAG, three separate legitimacy records with no world-level verdict) in a new year-zero branch; requires --institution-slots', metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=(), requires=('institution_slots',)),
    Flag(options=('--procedure-versions',), dest='procedure_versions', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the N12 procedure versions (procedures adopted as stances form an immutable version chain; changes take effect from the next execution boundary and are judged under the old procedure; the world-internal archive mirror can lose versions, making validity unconfirmable as a recorded state) in a new year-zero branch; requires --stances', metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=(), requires=('stances',)),
    Flag(options=('--procedure-archive-capacity',), dest='procedure_archive_capacity', action='store', type_name='int', choices=None, has_default=False, default=None, help='bound each world-internal procedure archive mirror to N versions, oldest shed first (N12); requires --procedure-versions', metavar='N', group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None, requires=('procedure_versions',)),
    Flag(options=('--execution-gas',), dest='execution_gas', action='store_true', type_name=None, choices=None, has_default=False, default=None, help="enable the N13 in-world execution gas (basic operations actually performed are metered; with influence above zero their cost is charged to members' time and archive capacity) in a new year-zero branch", metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--execution-gas-influence',), dest='execution_gas_influence', action='store', type_name='float', choices=None, has_default=False, default=None, help='quasi-parameter: how strongly execution gas bites into in-world resources (N13); 0 (default) is the no-gas control condition; requires --execution-gas', metavar='FLOAT', group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--cognitive-interface',), dest='cognitive_interface', action='store_true', type_name=None, choices=None, has_default=False, default=None, help="enable the N14 cognitive interface (a bounded bias from official stances to members' learning, mediated only by learned trust in the institution as a source; officialness itself carries no weight) in a new year-zero branch; requires --learning and --stances", metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--rule-experience',), dest='rule_experience', action='store_true', type_name=None, choices=None, has_default=False, default=None, help="enable the L1-experience layer (rule outcomes recorded with their parties -- votes, institution dissolution/merger, archive and teacher loss -- enter the parties' experience fields, with a disposition readout for experience-based judgment) in a new year-zero branch; requires --learning", metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--rule-outcome-feedback',), dest='rule_outcome_feedback', action='store_true', type_name=None, choices=None, has_default=False, default=None, help="enable the Q6 #4 connection (causal_outcome results enter the actor's experience field and memories at season end, affect observes them at the innovation_attempt rate, and emergence evidence carries the latest outcome into the vector caution floor) in a new year-zero branch; stored in the world at configure time, so continuation segments keep the mode without re-passing the flag; requires --learning and --rule-experience", metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=('rule_outcome_feedback_version',), all_on=None, requires=('learning', 'rule_experience'), year_zero_only=True),
    Flag(options=('--institution-slots',), dest='institution_slots', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the N10 slot expression of institutions (the existing kinds re-expressed as functional slot presets, scope set independently of membership, inter-institution relations recorded) in a new year-zero branch', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=(), year_zero_only=True),
    Flag(options=('--history-loss',), dest='history_loss', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable the P4 loss application (belief.lost for dead bearers, archive loss for dissolved institutions) in a new year-zero branch; requires --history-records', metavar=None, group=None, species='i/ii', isolated=True, rng_domain=None, state_keys=None, all_on=(), year_zero_only=True),
    Flag(options=('--history-archive-capacity',), dest='history_archive_capacity', action='store', type_name='int', choices=None, has_default=False, default=None, help='bound each recorded institution archive to N total rows (history + motions; shed by record-kind priority -- history rows first, then motion rows, oldest first within each kind) in a new year-zero branch; requires --history-loss', metavar='N', group=None, species='iv', isolated=True, rng_domain=None, state_keys=None, all_on=('5',), year_zero_only=True),
    Flag(options=('--history-reactivation-scale',), dest='history_reactivation_scale', action='store', type_name='float', choices=None, has_default=False, default=None, help='trace scale for P4 reactivation of lost beliefs/archives: per-period probability 1-exp(-trace/scale); requires --history-loss', metavar='FLOAT', group=None, species='iv', isolated=True, rng_domain=None, state_keys=None, all_on=None, year_zero_only=True),
    Flag(options=('--history-reactivation-flat-rate',), dest='history_reactivation_flat_rate', action='store', type_name='float', choices=None, has_default=False, default=None, help='trace-independent flat per-period reactivation probability (control for --history-reactivation-scale); requires --history-loss', metavar='FLOAT', group=None, species='iv', isolated=True, rng_domain=None, state_keys=None, all_on=None, year_zero_only=True),
    Flag(options=('--affect-contagion',), dest='affect_contagion', action='store', type_name='float', choices=(0.0, 0.1, 0.3), has_default=False, default=None, help='optional direct affect contagion rate; new independent branch', metavar=None, group=None, species='iv', isolated=True, rng_domain=None, state_keys=None, all_on=('0.3',)),
    Flag(options=('--mortality-law',), dest='mortality_law', action='store', type_name=None, choices=None, has_default=False, default=None, help='ordinary or fixed:19..150; independent fork only', metavar=None, group=None, species='iv', isolated=True, rng_domain=None, state_keys=None, all_on=('ordinary',)),
    Flag(options=('--law-knowledge',), dest='law_knowledge', action='store', type_name=None, choices=('public', 'observed'), has_default=False, default=None, help=None, metavar=None, group=None, species='iv', isolated=True, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--law-credit-response',), dest='law_credit_response', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='optional credit response to perceived lifespan', metavar=None, group=None, species='iv', isolated=True, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--timing',), dest='timing', action='store', type_name=None, choices=('adaptive', 'immediate'), has_default=False, default=None, help=None, metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=('immediate',)),
    Flag(options=('--functional-culture',), dest='functional_culture', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable artifact dependencies on an independent branch', metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--relational-emergence',), dest='relational_emergence', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='promote persistent observed relations; implies structural evolution, new independent branch', metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--interaction-metrics',), dest='interaction_metrics', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='measure interaction dynamics; on by default for a new year0 world, off with --legacy-run', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--structural-evolution',), dest='structural_evolution', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable experimental structural evolution on independent branch', metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--innovation-randomness',), dest='innovation_randomness', action='store', type_name='int', choices=('__range__', 0, 101), has_default=False, default=None, help='uniform candidate selection percentage; new branch only (default 30 for new cumulative worlds)', metavar='0..100', group=None, species='iv', isolated=False, rng_domain='innovation-selection', state_keys=None, all_on=('50',)),
    Flag(options=('--innovation-stream',), dest='innovation_stream', action='append', type_name=None, choices=None, has_default=True, default=[], help='independent opportunity, materials or selection salt; new branch only', metavar='STREAM=INT', group=None, species='iv', isolated=False, rng_domain='innovation-selection', state_keys=None, all_on=None),
    Flag(options=('--affective-culture',), dest='affective_culture', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='enable experimental affective concepts on independent branch', metavar=None, group=None, species='i/ii', isolated=False, rng_domain=None, state_keys=None, all_on=()),
    Flag(options=('--mechanisms',), dest='mechanisms', action='store', type_name=None, choices=None, has_default=False, default=None, help='reviewed portable mechanism catalog, new world only', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--llm-propose',), dest='llm_propose', action='store_true', type_name=None, choices=None, has_default=False, default=None, help='answer propose-stage creation requests with a local llama.cpp model instead of waiting at the gate; compile answers still require the upper model/human', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--experiment-spec',), dest='experiment_spec', action='store', type_name=None, choices=None, has_default=False, default=None, help='path to a verified experiment specification to record in the run', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--llm-model',), dest='llm_model', action='store', type_name=None, choices=None, has_default=False, default=None, help='GGUF model path for --llm-propose (default: CIVCHAT_LLM_MODEL or the bundled Qwen3-1.7B-Q8_0)', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--llm-server',), dest='llm_server', action='store', type_name=None, choices=None, has_default=False, default=None, help='llama-server binary path for --llm-propose (default: CIVCHAT_LLAMA_SERVER or the bundled llama.cpp build)', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
    Flag(options=('--llm-source',), dest='llm_source', action='store', type_name=None, choices=('local', 'gemini'), has_default=False, default=None, help='propose source for --llm-propose: local llama.cpp (default) or the custom.gemini connector (gemini-3.1-flash-lite)', metavar=None, group=None, species='iv', isolated=False, rng_domain=None, state_keys=None, all_on=None),
)

BY_DEST = {f.dest: f for f in FLAGS}
BY_OPTION = {opt: f for f in FLAGS for opt in f.options}

# Order of the pre-unification hand-written lists, kept as data and
# checked against the per-flag declarations by test_flag_declarations
# (a flag declaring isolated/all_on membership must appear here and
# vice versa, so the two can never drift apart silently).
ISOLATED_ORDER = ('demographic_cohorts', 'cohort_migration', 'conditional_history', 'causal_opportunities', 'opaque_dynamics', 'mortality_law', 'law_knowledge', 'law_credit_response', 'prepare_only', 'affect_contagion', 'ordinary_credit_term', 'background_strength', 'supply_principle', 'q6_bothstop', 'q6_internal', 'q6_noprof', 'q6_notrade', 'sf_off', 'learning', 'learning_teaching', 'learning_teach_trust_coef', 'history_records', 'econ_records', 'axiom_records', 'precedent', 'governance_boundary', 'background_terms', 'history_loss', 'history_archive_capacity', 'history_reactivation_scale', 'history_reactivation_flat_rate', 'norm_claims', 'world_records', 'stances', 'lifecourse', 'media', 'institution_slots', 'separation_window')
ALL_ON_ORDER = ('sf_off', 'learning', 'learning_teaching', 'history_records', 'precedent', 'governance_boundary', 'econ_records', 'axiom_records', 'background_terms', 'history_loss', 'norm_claims', 'world_records', 'affect_contagion', 'political_history', 'diplomatic_negotiation', 'demographic_cohorts', 'cohort_migration', 'material_economy', 'conditional_history', 'causal_opportunities', 'opaque_dynamics', 'functional_culture', 'relational_emergence', 'structural_evolution', 'affective_culture', 'ordinary_credit_term', 'observe_count', 'observe_log', 'mortality_law', 'innovation_randomness', 'annual_review', 'stances', 'lifecourse', 'media', 'institution_slots', 'institution_links', 'procedure_versions', 'execution_gas', 'cognitive_interface', 'rule_experience', 'constraint_tools', 'prices', 'timing', 'history_archive_capacity', 'separation_window')
# Order of the pre-derivation hand-written year-zero check in
# advance.run() (the period != 0 rejection). Kept as data for the same
# reason as ISOLATED_ORDER: test_flag_declarations checks it against
# the per-flag year_zero_only declarations.
YEAR_ZERO_ORDER = ('prepare_only', 'sf_off', 'learning', 'learning_teaching', 'learning_teach_trust_coef', 'history_records', 'econ_records', 'axiom_records', 'precedent', 'governance_boundary', 'background_terms', 'history_loss', 'history_archive_capacity', 'history_reactivation_scale', 'history_reactivation_flat_rate', 'norm_claims', 'world_records', 'stances', 'lifecourse', 'media', 'institution_slots', 'separation_window', 'q6_bothstop', 'q6_internal', 'q6_noprof', 'q6_notrade', 'stance_proposals', 'rule_outcome_feedback')

# flag_baseline config composition: (name, steps, needs_experimental).
# Each step is (dest, value-or-None). The all_on row has steps=None:
# it is derived from ALL_ON_ORDER and the per-flag all_on tokens.
BASELINE_CONFIGS = (
    ('base', (), False),
    ('sf_off', (('sf_off', None),), True),
    ('learning', (('learning', None),), True),
    ('learning_teaching', (('learning', None), ('learning_teaching', None)), True),
    ('history_records', (('history_records', None),), True),
    ('precedent', (('history_records', None), ('precedent', None)), True),
    ('governance_boundary', (('governance_boundary', None),), True),
    ('norm_claims', (('norm_claims', None),), True),
    ('world_records', (('history_records', None), ('econ_records', None), ('world_records', None)), True),
    ('stances', (('stances', None),), True),
    ('stances_official', (('learning', None), ('stances', None)), True),
    ('lifecourse', (('lifecourse', None),), True),
    ('emotion_evolution', (('stances', None), ('emotion_evolution', None)), True),
    ('emotion_shuffle', (('stances', None), ('emotion_evolution', None), ('emotion_transmission', '0.3'), ('emotion_shuffle', None)), True),
    ('emotion_m1_readout', (('stances', None), ('emotion_evolution', None), ('emotion_transmission', '0.3'), ('emotion_m1_readout', None)), True),
    ('emotion_m2_readout', (('stances', None), ('emotion_evolution', None), ('emotion_transmission', '0.3'), ('emotion_copy_error', '0.3'), ('emotion_m2_readout', None)), True),
    ('emotion_competition', (('stances', None), ('emotion_evolution', None), ('emotion_category_competition', None), ('emotion_competition', '1.0')), True),
    ('separation_window', (('separation_window', ('リュセ市', 'ヴァルノ王都', '2', '4')),), True),
    ('dissonance', (('learning', None), ('stances', None), ('dissonance', None)), True),
    ('constraint_tools', (('stances', None), ('constraint_tools', None)), True),
    ('stance_proposals', (('learning', None), ('stances', None), ('dissonance', None), ('constraint_tools', None), ('stance_proposals', None)), True),
    ('prices', (('prices', None),), True),
    ('institution_links', (('institution_slots', None), ('institution_links', None)), True),
    ('procedure_versions', (('stances', None), ('procedure_versions', None)), True),
    ('execution_gas', (('execution_gas', None),), True),
    ('execution_gas_influence', (('execution_gas', None), ('execution_gas_influence', '1.0')), True),
    ('cognitive_interface', (('learning', None), ('stances', None), ('cognitive_interface', None)), True),
    ('rule_experience', (('learning', None), ('history_records', None), ('rule_experience', None)), True),
    ('rule_outcome_feedback', (('learning', None), ('history_records', None), ('rule_experience', None), ('rule_outcome_feedback', None)), True),
    ('media', (('stances', None), ('media', None)), True),
    ('institution_slots', (('institution_slots', None),), True),
    ('history_loss', (('history_records', None), ('history_loss', None)), True),
    ('history_loss_capacity', (('history_records', None), ('history_loss', None), ('history_archive_capacity', '5')), True),
    ('history_loss_reactivation', (('history_records', None), ('history_loss', None), ('history_reactivation_scale', '2')), True),
    ('econ_records', (('econ_records', None),), True),
    ('axiom_records', (('axiom_records', None),), True),
    ('background_terms', (('econ_records', None), ('background_terms', None)), True),
    ('supply_principle_unconditional', (('supply_principle', 'unconditional'),), True),
    ('q6_bothstop', (('q6_bothstop', None),), True),
    ('q6_internal', (('q6_internal', None),), True),
    ('q6_noprof', (('q6_noprof', None),), True),
    ('q6_notrade', (('sf_off', None), ('q6_notrade', None)), True),
    ('affect_contagion', (('affect_contagion', '0.3'),), True),
    ('political_history', (('political_history', None),), False),
    ('diplomatic_negotiation', (('diplomatic_negotiation', None),), False),
    ('demographic_cohorts', (('demographic_cohorts', None),), True),
    ('cohort_migration', (('demographic_cohorts', None), ('cohort_migration', None)), True),
    ('material_economy', (('demographic_cohorts', None), ('material_economy', None)), True),
    ('conditional_history', (('conditional_history', None),), True),
    ('causal_opportunities', (('causal_opportunities', None),), True),
    ('opaque_dynamics', (('opaque_dynamics', None),), True),
    ('functional_culture', (('functional_culture', None),), False),
    ('relational_emergence', (('relational_emergence', None),), False),
    ('structural_evolution', (('structural_evolution', None),), False),
    ('affective_culture', (('affective_culture', None),), False),
    ('ordinary_credit_term', (('ordinary_credit_term', '12'),), True),
    ('observation', (('observe_count', '100'), ('observe_log', 'observed')), False),
    ('mortality_law', (('mortality_law', 'ordinary'),), True),
    ('innovation_randomness', (('innovation_randomness', '50'),), False),
    ('annual_review_on', (('annual_review', 'on'),), False),
    ('timing_immediate', (('timing', 'immediate'),), False),
    ('all_on', None, True),
)



def register_arguments(a):
    """Add every declared argument to the `advance` subparser `a`."""
    group = None
    for f in FLAGS:
        kwargs = {}
        if f.action == 'store_true':
            kwargs['action'] = 'store_true'
        elif f.action == 'append':
            kwargs['action'] = 'append'
        if f.type_name is not None:
            kwargs['type'] = {'int': int, 'float': float}[f.type_name]
        if f.choices is not None:
            if isinstance(f.choices, tuple) and f.choices[:1] == ('__range__',):
                kwargs['choices'] = range(f.choices[1], f.choices[2])
            else:
                kwargs['choices'] = list(f.choices)
        if f.has_default:
            kwargs['default'] = f.default
        if f.help is not None:
            kwargs['help'] = f.help
        if f.metavar is not None:
            kwargs['metavar'] = f.metavar
        if f.nargs is not None:
            kwargs['nargs'] = f.nargs
        target = a
        if f.group is not None:
            if group is None:
                group = a.add_mutually_exclusive_group()
            target = group
        target.add_argument(*f.options, **kwargs)


def _active(flag, value):
    if flag.action == 'store_true':
        return bool(value)
    return value is not None


def dependency_violations(namespace):
    """(flag option, missing dependency option) pairs, in declaration
    order, for every active flag whose declared `requires` dependency
    is not active. Only flags that declare `requires` are checked
    here; the remaining hand-written checks in advance.run() are
    untouched."""
    values = {flag.dest: getattr(namespace, flag.dest, None)
              for flag in FLAGS}
    out = []
    for flag in FLAGS:
        if not flag.requires or not _active(flag, values[flag.dest]):
            continue
        for dep in flag.requires:
            dep_flag = BY_DEST[dep]
            if not _active(dep_flag, values[dep]):
                out.append((flag.options[0], dep_flag.options[0]))
    return out


def isolated_names(namespace):
    """Option strings of active isolated flags, in declaration order
    (the order of the pre-unification hand-written list)."""
    return [BY_DEST[dest].options[0] for dest in ISOLATED_ORDER
            if _active(BY_DEST[dest], getattr(namespace, dest))]


def year_zero_options():
    """Option strings of every year-zero-only flag, in YEAR_ZERO_ORDER."""
    return [BY_DEST[dest].options[0] for dest in YEAR_ZERO_ORDER]


def year_zero_names(namespace):
    """Option strings of active year-zero-only flags, in
    YEAR_ZERO_ORDER (advance.run() rejects them at period != 0)."""
    return [BY_DEST[dest].options[0] for dest in YEAR_ZERO_ORDER
            if _active(BY_DEST[dest], getattr(namespace, dest))]


def _value_count(flag):
    if flag.action == 'store_true':
        return 0
    if flag.nargs is not None:
        return flag.nargs
    return 1


def year_zero_value_counts():
    """{option string: number of separate value tokens} for every
    year-zero-only flag, derived from the argparse shape: 0 for
    store_true, nargs for multi-value options, 1 otherwise. The chain
    stripper (.github/scripts/sim_chain.py) drops exactly this many
    value tokens with the flag, so a multi-value flag such as
    --separation-window (nargs=4) is stripped whole."""
    return {BY_DEST[dest].options[0]: _value_count(BY_DEST[dest])
            for dest in YEAR_ZERO_ORDER}


def continuation_strip_value_counts():
    """{option string: value-token count} for every flag a
    continuation segment must not be passed: the year-zero-only flags
    plus, transitively, every flag whose declared `requires`
    dependency is in that set.

    A dependent flag left behind after its year-zero-only dependency
    was stripped fails advance's dependency validation (the base3
    segment-2 failure, 2026-12-24: --institution-links requires
    --institution-slots, --procedure-versions requires --stances).
    Dropping the dependents too does not change the world: both
    layers were configured in segment 1, their state stays in the
    world, and configure is idempotent (version re-set and
    setdefault; a stored procedure archive capacity is left
    untouched when the flag is absent)."""
    strip = set(YEAR_ZERO_ORDER)
    changed = True
    while changed:
        changed = False
        for flag in FLAGS:
            if flag.dest in strip or not flag.requires:
                continue
            if any(dep in strip for dep in flag.requires):
                strip.add(flag.dest)
                changed = True
    return {BY_DEST[dest].options[0]: _value_count(BY_DEST[dest])
            for dest in strip}


def all_on_steps():
    steps = []
    for dest in ALL_ON_ORDER:
        tokens = BY_DEST[dest].all_on
        if not tokens:
            value = None
        elif len(tokens) == 1:
            value = tokens[0]
        else:
            # Multi-value options (e.g. --separation-window, nargs=4):
            # the whole token tuple is the step value, and
            # derive_baseline_configs extends argv with it.
            value = tokens
        steps.append((dest, value))
    return tuple(steps)


def derive_baseline_configs(exp=('--experimental',)):
    """tools/flag_baseline.CONFIGS, derived from the declarations."""
    configs = []
    for name, steps, needs_exp in BASELINE_CONFIGS:
        if steps is None:  # all_on
            steps = all_on_steps()
        argv = []
        for dest, value in steps:
            argv.append(BY_DEST[dest].options[0])
            if isinstance(value, tuple):
                argv.extend(value)
            elif value is not None:
                argv.append(value)
        if needs_exp:
            argv += list(exp)
        configs.append((name, argv))
    return configs

