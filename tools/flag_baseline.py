"""Flag-on digest baselines for run.py advance feature flags.

Why this exists (Opus consultation, 2026-12-17): the standing gate only
proves that trajectories are unchanged while every feature flag is OFF.
Any future rewiring of engine.py period hooks (e.g. the static wiring
table planned after P10) can change flag-ON trajectories without the
gate noticing. This script runs a fixed one-year world for each opt-in
feature flag on its own and for all of them combined, and records the
world digest (run_compare.digest of the loaded world) and the event
stream digest (run_compare.digest of run_compare.event_stream), which
are the same canonical forms the replay comparison uses.

Usage:
    python tools/flag_baseline.py record   # (re)write the golden file
    python tools/flag_baseline.py record --only precedent,all_on
                                            # re-record only those rows,
                                            # merged into the existing golden
    python tools/flag_baseline.py check    # compare against the golden
    python tools/flag_baseline.py check --canary
                                            # gate subset only (base,
                                            # all_on, representative
                                            # composites; plan 3.9)
    python tools/flag_baseline.py check --canary --only prices,media
                                            # canary plus the configs a
                                            # change touches

The golden file is tools/flag_baseline_golden.json. A digest change is
not automatically wrong, but it must be explainable from the change
that caused it; an unexplained change means a flag combination started
interfering with another feature's trajectory.

Safety rules for recording (added with the T3 repair, after an external
review pointed out that the original record path wrote compute_all()
output verbatim): a row that carries an error, or lacks a digest, is
never written to the golden -- recording refuses and leaves the file
untouched. A selective record merges into the existing golden instead
of replacing it, and both record and check verify that the golden's
config-name set matches CONFIGS exactly, so a config that disappears
from the golden (or lingers there after removal from CONFIGS) is
detected instead of silently dropped.
"""
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
GOLDEN = BASE / 'tools' / 'flag_baseline_golden.json'

EXP = ['--experimental']

# name -> extra argv for `advance` (base argv is added by the runner).
# Only feature-activation flags are listed; run-control flags (--years,
# --phase, --out, ...) are not features. New-world defaults that a year0
# branch always carries (stable-event-identity, artifact-dependencies,
# universal-travel, interaction-metrics) are part of every config,
# including "base". --timing is a creation-time alternative and stays at
# its default except in its own config.
CONFIGS = [
    ('base', []),
    ('sf_off', ['--sf-off'] + EXP),
    ('learning', ['--learning'] + EXP),
    ('learning_teaching', ['--learning', '--learning-teaching'] + EXP),
    ('history_records', ['--history-records'] + EXP),
    ('precedent', ['--history-records', '--precedent'] + EXP),
    ('governance_boundary', ['--governance-boundary'] + EXP),
    ('norm_claims', ['--norm-claims'] + EXP),
    ('world_records', ['--history-records', '--econ-records', '--world-records'] + EXP),
    ('stances', ['--stances'] + EXP),
    ('stances_official', ['--learning', '--stances'] + EXP),
    ('lifecourse', ['--lifecourse'] + EXP),
    ('emotion_evolution', ['--stances', '--emotion-evolution'] + EXP),
    ('emotion_shuffle', ['--stances', '--emotion-evolution', '--emotion-transmission', '0.3', '--emotion-shuffle'] + EXP),
    ('dissonance', ['--learning', '--stances', '--dissonance'] + EXP),
    ('constraint_tools', ['--stances', '--constraint-tools'] + EXP),
    ('prices', ['--prices'] + EXP),
    ('institution_links', ['--institution-slots', '--institution-links'] + EXP),
    ('procedure_versions', ['--stances', '--procedure-versions'] + EXP),
    ('execution_gas', ['--execution-gas'] + EXP),
    ('cognitive_interface', ['--learning', '--stances', '--cognitive-interface'] + EXP),
    ('rule_experience', ['--learning', '--history-records', '--rule-experience'] + EXP),
    ('media', ['--stances', '--media'] + EXP),
    ('institution_slots', ['--institution-slots'] + EXP),
    ('history_loss', ['--history-records', '--history-loss'] + EXP),
    ('history_loss_capacity', ['--history-records', '--history-loss', '--history-archive-capacity', '5'] + EXP),
    ('history_loss_reactivation', ['--history-records', '--history-loss', '--history-reactivation-scale', '2'] + EXP),
    ('econ_records', ['--econ-records'] + EXP),
    ('econ_base', ['--econ-records', '--econ-base'] + EXP),
    ('background_terms', ['--econ-records', '--econ-base', '--background-terms'] + EXP),
    ('affect_contagion', ['--affect-contagion', '0.3'] + EXP),
    ('political_history', ['--political-history']),
    ('diplomatic_negotiation', ['--diplomatic-negotiation']),
    ('demographic_cohorts', ['--demographic-cohorts'] + EXP),
    ('cohort_migration', ['--demographic-cohorts', '--cohort-migration'] + EXP),
    ('material_economy', ['--demographic-cohorts', '--material-economy'] + EXP),
    ('conditional_history', ['--conditional-history'] + EXP),
    ('causal_opportunities', ['--causal-opportunities'] + EXP),
    ('opaque_dynamics', ['--opaque-dynamics'] + EXP),
    ('functional_culture', ['--functional-culture']),
    ('relational_emergence', ['--relational-emergence']),
    ('structural_evolution', ['--structural-evolution']),
    ('affective_culture', ['--affective-culture']),
    ('ordinary_credit_term', ['--ordinary-credit-term', '12'] + EXP),
    ('observation', ['--observe-count', '100', '--observe-log', 'observed']),
    ('mortality_law', ['--mortality-law', 'ordinary'] + EXP),
    ('innovation_randomness', ['--innovation-randomness', '50']),
    ('annual_review_on', ['--annual-review', 'on']),
    ('timing_immediate', ['--timing', 'immediate']),
    ('all_on', ['--sf-off', '--learning', '--learning-teaching', '--history-records', '--precedent',
                '--governance-boundary',
                '--econ-records', '--econ-base', '--background-terms', '--history-loss', '--norm-claims', '--world-records',
                '--affect-contagion', '0.3', '--political-history',
                '--diplomatic-negotiation', '--demographic-cohorts',
                '--cohort-migration', '--material-economy',
                '--conditional-history', '--causal-opportunities',
                '--opaque-dynamics', '--functional-culture',
                '--relational-emergence', '--structural-evolution',
                '--affective-culture', '--ordinary-credit-term', '12',
                '--observe-count', '100', '--observe-log', 'observed',
                '--mortality-law', 'ordinary', '--innovation-randomness', '50',
                '--annual-review', 'on'] + EXP),
]

DIGEST_CODE = r'''
import json, sys
sys.path.insert(0, {base!r})
from pathlib import Path
import run, run_compare
root = Path(sys.argv[1])
w, _p = run.load(root)
# I3 repair: run.load restores emotion records lazily as an
# emotion_storage.EmotionStore (a Mapping, not JSON serializable), so
# run_compare.digest(w) raised TypeError for every config. Materialize
# the lazy vessels before digesting, exactly as tools/i6_verify.py
# does; the materialized content is identical, so digests stay
# comparable with the pre-lazy golden. Cold phenomena items get the
# same treatment for symmetry.
import emotion_storage, phenomena
records = w.get('emotion_records')
if isinstance(records, emotion_storage.EmotionStore):
    w = dict(w, emotion_records=records.materialize_all())
state = phenomena.state(w) if 'phenomena' in w else None
if state is not None and isinstance(state.get('items'),
                                    phenomena.ColdItems):
    w = dict(w, phenomena=dict(state, items=state['items'].materialize()))
stream = run_compare.event_stream(root)
print(json.dumps(dict(period=w['period'],
                      world=run_compare.digest(w),
                      events=run_compare.digest(stream),
                      event_count=len(stream))))
'''


def run_config(name, extra, workdir):
    out = Path(workdir) / name
    argv = [sys.executable, 'run.py', 'advance', '--start', 'year0',
            '--out', str(out), '--years', '1', '--warmup', '0'] + extra
    started = time.monotonic()
    proc = subprocess.run(argv, cwd=BASE, capture_output=True, text=True,
                          timeout=900)
    seconds = round(time.monotonic() - started, 1)
    if proc.returncode != 0:
        return dict(name=name, argv=extra, error=proc.returncode,
                    stderr=proc.stderr.strip().splitlines()[-1:]
                    if proc.stderr.strip() else [], seconds=seconds)
    stop = None
    for line in proc.stdout.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get('event') == 'stop':
            stop = row
    digest_proc = subprocess.run(
        [sys.executable, '-c', DIGEST_CODE.format(base=str(BASE)), str(out)],
        cwd=BASE, capture_output=True, text=True, timeout=300)
    if digest_proc.returncode != 0:
        return dict(name=name, argv=extra, error='digest',
                    stderr=digest_proc.stderr.strip().splitlines()[-3:],
                    seconds=seconds)
    dig = json.loads(digest_proc.stdout.strip().splitlines()[-1])
    return dict(name=name, argv=extra, period=dig['period'],
                gate=stop.get('gate') if stop else None,
                world_digest=dig['world'], events_digest=dig['events'],
                event_count=dig['event_count'], seconds=seconds)


# Canary set (2026-12-19, plan section 3.9 case C): the gate no longer
# runs every config. It runs base, the all_on ceiling, and a
# representative composite from each flag family (multi-flag chains
# where interference would actually show up). The remaining configs
# run on a schedule as advice only (see
# .github/workflows/flag-baseline-full.yml). A change that touches a
# specific flag adds that flag's config on top via `check --only`.
CANARY_CONFIGS = [
    'base',
    'learning_teaching',
    'precedent',
    'world_records',
    'emotion_shuffle',
    'dissonance',
    'background_terms',
    'material_economy',
    'history_loss_reactivation',
    'all_on',
]

CONFIG_NAMES = [name for name, _extra in CONFIGS]


def validate_rows(rows, source):
    """Problems that must never reach (or stay in) the golden file."""
    problems = []
    seen = set()
    for row in rows:
        name = row.get('name')
        if name in seen:
            problems.append(f'{source}: duplicate config {name!r}')
        seen.add(name)
        if 'error' in row:
            problems.append(f'{source}: config {name!r} carries an error '
                            f"row ({row['error']!r}); refusing to use it")
        elif not row.get('world_digest') or not row.get('events_digest'):
            problems.append(f'{source}: config {name!r} lacks a digest')
    return problems


def check_name_set(names, source):
    """The golden must cover exactly CONFIGS: a config that vanished
    from the golden, or one left behind after removal from CONFIGS,
    is a problem, not a silent pass."""
    problems = []
    for name in CONFIG_NAMES:
        if name not in names:
            problems.append(f'{source}: config {name!r} missing')
    for name in names:
        if name not in CONFIG_NAMES:
            problems.append(f'{source}: config {name!r} not in CONFIGS')
    return problems


def compute_all(only=None):
    results = []
    # The workdir must live on the repo filesystem, not /tmp (a small
    # tmpfs): one run output is tens of MB. Each config's output is
    # deleted right after its digest is taken.
    with tempfile.TemporaryDirectory(prefix='.flag_baseline_', dir=BASE) as workdir:
        for name, extra in CONFIGS:
            if only is not None and name not in only:
                continue
            row = run_config(name, extra, workdir)
            results.append(row)
            shutil.rmtree(Path(workdir) / name, ignore_errors=True)
            state = row.get('world_digest', 'ERROR')[:12]
            print(f"{name}: period={row.get('period')} events={row.get('event_count')} "
                  f"world={state} ({row.get('seconds')}s)", flush=True)
    return results


def load_golden():
    return json.loads(GOLDEN.read_text(encoding='utf-8'))


def do_record(only):
    results = compute_all(only)
    problems = validate_rows(results, 'computed')
    if problems:
        print('RECORD REFUSED (golden left untouched):')
        for problem in problems:
            print(' ', problem)
        return 1
    if only is None:
        problems = check_name_set([r['name'] for r in results], 'computed')
        if problems:
            print('RECORD REFUSED (golden left untouched):')
            for problem in problems:
                print(' ', problem)
            return 1
        merged = results
    else:
        unknown = [n for n in only if n not in CONFIG_NAMES]
        if unknown:
            print(f'RECORD REFUSED: unknown configs {unknown}')
            return 1
        golden = load_golden()
        problems = validate_rows(golden, 'golden')
        # Rows being re-recorded may legitimately be absent from the
        # golden (that is why they are re-recorded); every other golden
        # row must still be a current config, or it would be dropped
        # silently by the merge.
        kept = [r for r in golden if r['name'] not in only]
        problems += [p for p in check_name_set(
            [r['name'] for r in kept] + list(only), 'golden')
            if 'not in CONFIGS' in p]
        if problems:
            print('RECORD REFUSED (golden left untouched):')
            for problem in problems:
                print(' ', problem)
            return 1
        by_name = {r['name']: r for r in kept}
        by_name.update({r['name']: r for r in results})
        merged = [by_name[name] for name in CONFIG_NAMES
                  if name in by_name]
        problems = check_name_set([r['name'] for r in merged], 'merged')
        if problems:
            print('RECORD REFUSED (golden left untouched):')
            for problem in problems:
                print(' ', problem)
            return 1
    # Report added vs changed separately, and refuse if anything
    # outside the requested scope moved (an unexplained diff).
    old_by_name = {}
    if GOLDEN.exists():
        old_by_name = {r['name']: r for r in load_golden()}
    fields = ('period', 'gate', 'world_digest', 'events_digest',
              'event_count', 'argv')
    added, changed, unexplained = [], [], []
    for row in merged:
        old = old_by_name.get(row['name'])
        if old is None:
            added.append(row['name'])
            continue
        diff_fields = [f for f in fields if row.get(f) != old.get(f)]
        if diff_fields:
            changed.append((row['name'], diff_fields))
            if only is not None and row['name'] not in only:
                unexplained.append((row['name'], diff_fields))
    if unexplained:
        print('RECORD REFUSED (golden left untouched): changes outside '
              'the --only scope have no explanation:')
        for item in unexplained:
            print(' ', item)
        return 1
    GOLDEN.write_text(json.dumps(merged, ensure_ascii=False, indent=1),
                      encoding='utf-8')
    scope = 'all' if only is None else ','.join(sorted(only))
    print(f'recorded {len(merged)} configs ({scope}) to {GOLDEN}')
    print(f'  added: {added or "none"}')
    print(f'  changed: {changed or "none"}')
    print(f'  unchanged: {len(merged) - len(added) - len(changed)}')
    return 0


def parse_only(argv):
    only = None
    if '--canary' in argv:
        only = set(CANARY_CONFIGS)
    if '--only' in argv:
        raw = argv[argv.index('--only') + 1]
        extra = {name.strip() for name in raw.split(',') if name.strip()}
        only = extra if only is None else only | extra
    return only


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else 'check'
    if mode == 'record':
        return do_record(parse_only(sys.argv))
    only = parse_only(sys.argv)
    if only is not None:
        unknown = [n for n in only if n not in CONFIG_NAMES]
        if unknown:
            print(f'CHECK REFUSED: unknown configs {unknown}')
            return 1
    results = compute_all(only)
    golden_rows = load_golden()
    golden = {row['name']: row for row in golden_rows}
    fields = ('period', 'gate', 'world_digest', 'events_digest', 'event_count')
    diffs = []
    for problem in validate_rows(results, 'computed'):
        diffs.append((problem,))
    if only is None:
        # A full check also verifies the golden covers exactly CONFIGS;
        # a subset check (canary / --only) only verifies its own rows.
        for problem in check_name_set([r['name'] for r in golden_rows], 'golden'):
            diffs.append((problem,))
    for row in results:
        old = golden.get(row['name'])
        if old is None:
            diffs.append((row['name'], 'missing from golden'))
            continue
        for field in fields:
            if row.get(field) != old.get(field):
                diffs.append((row['name'], field, old.get(field), row.get(field)))
    if diffs:
        print('BASELINE DIFFS:')
        for diff in diffs:
            print(' ', diff)
        return 1
    print(f'baseline OK: {len(results)} configs match the golden')
    return 0


if __name__ == '__main__':
    sys.exit(main())
