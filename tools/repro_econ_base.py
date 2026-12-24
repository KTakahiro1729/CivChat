"""Intermediate gate for N3: reproduce the current world on the
generalized substrate (revised design section 7.2, stage 4).

Stage 3 generalized the substrate (econ_base: typed-item transfers as
behaviour, settlement denominations, the current currency re-expressed
as the default medium). Stage 4 is the gate that must pass before any
tool layer is enabled on top: reconstitute the current fixed-currency
world on the generalized substrate and check that its behaviour is
identical to the baseline run. Any place that does not reproduce is
not patched over here; it is surfaced as a candidate implicit
assumption of the current implementation (a place where the current
code silently presupposes the currency) and recorded as such.

Concretely, this script runs the fixed one-year year0 world twice --
configuration A 'base' (--econ-records) and configuration B
'econ_base' (--econ-records; the substrate itself is unconditional
since the --econ-base graduation, plan A, 2026-12-20), both with the experimental
flags of the flag-baseline harness -- and compares the loaded worlds
(excluding only the substrate's own version key) and the event-stream
digests. It also applies the N0 observation snapshot to the B world
under the default conversion table and under a changed table, and
confirms by digest that the world itself is unchanged by observation
(the section 12-1-3 additional tests: yardstick-substitution
invariance and observation on/off agreement, at the substrate level).

Usage:
    python tools/repro_econ_base.py   # exit 1 on any mismatch
"""
import copy
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

EXP = ['--experimental']
CONFIGS = [
    ('base', ['--econ-records'] + EXP),
    ('econ_base', ['--econ-records'] + EXP),
]

DIGEST_CODE = r'''
import json, sys
sys.path.insert(0, {base!r})
from pathlib import Path
import run, run_compare
root = Path(sys.argv[1])
w, _p = run.load(root)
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
        raise RuntimeError(
            f'{name}: advance failed ({proc.returncode}): '
            + (proc.stderr.strip().splitlines() or [''])[-1])
    digest_proc = subprocess.run(
        [sys.executable, '-c', DIGEST_CODE.format(base=str(BASE)), str(out)],
        cwd=BASE, capture_output=True, text=True, timeout=300)
    if digest_proc.returncode != 0:
        raise RuntimeError(f'{name}: digest failed: '
                           + digest_proc.stderr.strip()[-500:])
    dig = json.loads(digest_proc.stdout.strip().splitlines()[-1])
    print(f"{name}: period={dig['period']} events={dig['event_count']} "
          f"world={dig['world'][:12]} events_digest={dig['events'][:12]} "
          f"({seconds}s)", flush=True)
    return out, dig


def main():
    import observation_metrics
    import run
    import run_compare

    with tempfile.TemporaryDirectory(prefix='.repro_econ_base_',
                                     dir=BASE) as workdir:
        outs, digs = {}, {}
        for name, extra in CONFIGS:
            outs[name], digs[name] = run_config(name, extra, workdir)
        a, _ = run.load(outs['base'])
        b, _ = run.load(outs['econ_base'])
        # Materialize lazy vessels before digesting (same repair as
        # tools/flag_baseline.py's DIGEST_CODE).
        import emotion_storage, phenomena
        def _materialize(w):
            records = w.get('emotion_records')
            if isinstance(records, emotion_storage.EmotionStore):
                w = dict(w, emotion_records=records.materialize_all())
            state = phenomena.state(w) if 'phenomena' in w else None
            if state is not None and isinstance(state.get('items'),
                                                phenomena.ColdItems):
                w = dict(w, phenomena=dict(
                    state, items=state['items'].materialize()))
            return w
        a, b = _materialize(a), _materialize(b)
        world = run_compare.compare_worlds(
            a, b, exclude=('econ_base_version',))
        stream_a = run_compare.event_stream(outs['base'])
        stream_b = run_compare.event_stream(outs['econ_base'])
        events = run_compare.compare_events(stream_a, stream_b)
        print(f"world equal: {world['equal']} "
              f"(digest A={world['digest_a']}, B={world['digest_b']}, "
              f"first_diff={world['first_diff']})")
        print(f"events equal: {events['equal']} "
              f"(count A={events['count_a']}, B={events['count_b']}, "
              f"digest A={digs['base']['events']}, "
              f"B={digs['econ_base']['events']})")

        # Observation on the B world: default vs changed yardstick.
        # The world must be bit-identical before and after both
        # snapshots; only the snapshot's converted numbers may move.
        before = run_compare.digest(copy.deepcopy(b))
        observation_metrics.snapshot(
            b, [observation_metrics.DEFAULT_CONVERSION_TABLE])
        changed_table = copy.deepcopy(
            observation_metrics.DEFAULT_CONVERSION_TABLE)
        changed_table['version'] = 'observation-conversion-repro-v2'
        changed_table['cash']['index_units_per_source_unit'] = 0.02
        observation_metrics.snapshot(b, [changed_table])
        after = run_compare.digest(copy.deepcopy(b))
        observed_unchanged = before == after
        print(f'observation leaves world unchanged: '
              f'{observed_unchanged} (digest before={before}, '
              f'after={after})')

    ok = world['equal'] and events['equal'] and observed_unchanged
    print('REPRODUCTION: ' + ('MATCH' if ok else 'MISMATCH'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
