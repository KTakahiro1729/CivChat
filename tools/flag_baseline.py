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
                                            # merged into the existing golden;
                                            # every other config is still
                                            # recomputed and must match the
                                            # existing golden (F-02)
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

F-02 (2026-12-21 review): a selective record used to keep the old
golden rows for every config outside --only and then compare the
merged file against that same golden, so the "changes outside the
scope" check could never fire and a regression outside the scope was
invisible. A selective record now recomputes every config and refuses
if any config outside --only differs from the existing golden.

F-11 (2026-12-21 review): each golden row now also records
event_kind_counts (how many events of each kind the one-year run
produced), so the record shows what actually ran, not only that the
config value was stored. `check` refuses a non-base row whose digests
and event_kind_counts are identical to the base row: such a config
shows no evidence that its feature ever engaged. One recorded
exception is listed in KNOWN_NO_TRAJECTORY_DIFFERENCE below
(annual_review_on: the base year0 branch already gates on
annual_review, so the explicit --annual-review on row is expected to
match base on gate, digests and event kinds alike; the row pins that
equivalence instead of evidencing a separate trajectory).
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
# Derived from flag_declarations (flag-declaration unification,
# proposal B, 2026-12-20): the config composition, including the
# all_on row, is declared once there. CANARY_CONFIGS below stays an
# explicit list (canary selection is a gate design choice, not a
# flag declaration).
sys.path.insert(0, str(BASE))
import flag_declarations
CONFIGS = flag_declarations.derive_baseline_configs(EXP)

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
kind_counts = dict()
for event in stream:
    kind = event.get('kind') or event.get('type') or 'unknown'
    kind_counts[kind] = kind_counts.get(kind, 0) + 1
print(json.dumps(dict(period=w['period'],
                      world=run_compare.digest(w),
                      events=run_compare.digest(stream),
                      event_count=len(stream),
                      event_kind_counts=kind_counts)))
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
                event_count=dig['event_count'],
                event_kind_counts=dig.get('event_kind_counts', {}),
                seconds=seconds)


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


# Configs that are expected to match base exactly, with the reason
# recorded here instead of being silently passed (F-11). Any other
# config identical to base is a problem.
KNOWN_NO_TRAJECTORY_DIFFERENCE = {
    'annual_review_on': (
        'the base year0 branch already gates on annual_review, so '
        '--annual-review on matches base on gate, digests and '
        'event_kind_counts; the row pins that equivalence'),
}


def engagement_problems(rows, source):
    """F-11: a non-base row that is identical to the base row on both
    digests and on event_kind_counts shows no evidence that the
    config's feature ever engaged during the one-year run."""
    by_name = {r.get('name'): r for r in rows}
    base = by_name.get('base')
    if base is None:
        return []
    problems = []
    for row in rows:
        if row.get('name') in (None, 'base'):
            continue
        if row.get('name') in KNOWN_NO_TRAJECTORY_DIFFERENCE:
            continue
        if not row.get('event_kind_counts'):
            problems.append(
                f"{source}: config {row['name']!r} lacks event_kind_counts; "
                'engagement cannot be assessed')
            continue
        if (row.get('world_digest') == base.get('world_digest')
                and row.get('events_digest') == base.get('events_digest')
                and row.get('event_kind_counts') == base.get('event_kind_counts')):
            problems.append(
                f"{source}: config {row['name']!r} is identical to 'base' "
                '(digests and event_kind_counts); no evidence its feature engaged)')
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
    if only is not None:
        unknown = [n for n in only if n not in CONFIG_NAMES]
        if unknown:
            print(f'RECORD REFUSED: unknown configs {unknown}')
            return 1
    # F-02: always recompute every config. For a selective record the
    # rows outside --only are recomputed too and must match the
    # existing golden; keeping the old rows and comparing the merged
    # file against that same golden could never detect an
    # out-of-scope change.
    results = compute_all(None)
    problems = validate_rows(results, 'computed')
    problems += engagement_problems(results, 'computed')
    if problems:
        print('RECORD REFUSED (golden left untouched):')
        for problem in problems:
            print(' ', problem)
        return 1
    problems = check_name_set([r['name'] for r in results], 'computed')
    if problems:
        print('RECORD REFUSED (golden left untouched):')
        for problem in problems:
            print(' ', problem)
        return 1
    old_by_name = {}
    if GOLDEN.exists():
        old_rows = load_golden()
        problems = validate_rows(old_rows, 'golden')
        if problems:
            print('RECORD REFUSED (golden left untouched):')
            for problem in problems:
                print(' ', problem)
            return 1
        old_by_name = {r['name']: r for r in old_rows}
    fields = ('period', 'gate', 'world_digest', 'events_digest',
              'event_count', 'event_kind_counts', 'argv')
    if only is None:
        merged = results
    else:
        # Out-of-scope rows must be unchanged; if the recomputation
        # differs from the golden there, the change is unexplained
        # for this record and the whole record is refused.
        unexplained = []
        for row in results:
            if row['name'] in only:
                continue
            old = old_by_name.get(row['name'])
            if old is None:
                continue
            diff_fields = [f for f in fields if row.get(f) != old.get(f)]
            if diff_fields:
                unexplained.append((row['name'], diff_fields))
        if unexplained:
            print('RECORD REFUSED (golden left untouched): changes outside '
                  'the --only scope have no explanation:')
            for item in unexplained:
                print(' ', item)
            return 1
        by_name = dict(old_by_name)
        by_name.update({r['name']: r for r in results if r['name'] in only})
        merged = [by_name[name] for name in CONFIG_NAMES if name in by_name]
        problems = check_name_set([r['name'] for r in merged], 'merged')
        if problems:
            print('RECORD REFUSED (golden left untouched):')
            for problem in problems:
                print(' ', problem)
            return 1
    added, changed = [], []
    for row in merged:
        old = old_by_name.get(row['name'])
        if old is None:
            added.append(row['name'])
            continue
        diff_fields = [f for f in fields if row.get(f) != old.get(f)]
        if diff_fields:
            changed.append((row['name'], diff_fields))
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
    fields = ('period', 'gate', 'world_digest', 'events_digest', 'event_count', 'event_kind_counts')
    diffs = []
    for problem in validate_rows(results, 'computed'):
        diffs.append((problem,))
    if only is None:
        # A full check also verifies the golden covers exactly CONFIGS;
        # a subset check (canary / --only) only verifies its own rows.
        for problem in check_name_set([r['name'] for r in golden_rows], 'golden'):
            diffs.append((problem,))
    if any(r.get('name') == 'base' for r in results):
        for problem in engagement_problems(results, 'computed'):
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
