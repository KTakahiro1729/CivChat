"""Check that observation-only features preserve world state and causal events."""

import argparse
from contextlib import nullcontext
from copy import deepcopy
import hashlib
import json
from unittest.mock import patch

import affect_dynamics
import engine
import life_timeline
import run_compare
import structural_evolution


def baseline_world(seed, actors):
    w = engine.init(seed, actors)
    w.update(social_dynamics_version=1, emotion_version=1,
             affect_dynamics_version=1)
    engine.begin(w)
    return w


def scrub_interactions(w):
    removed = 0
    for entry in w.get('phenomena', {}).get('history', ()):
        if 'interactions' in entry:
            del entry['interactions']
            removed += 1
    return removed


def interaction_output(w):
    """Actual recorded interaction metrics, not the enabling flag."""
    return [entry['interactions'] for entry in w.get('phenomena', {}).get('history', ())
            if entry.get('interactions')]


TOGGLES = {
    'affect_snapshots': dict(
        name='affect_snapshots',
        description='Record affect snapshots during each period.',
        excluded_world_keys=('affect_snapshots',),
        off=lambda w: patch.object(affect_dynamics, 'record_snapshots',
                                   lambda w: None),
        engaged=lambda w: bool(w.get('affect_snapshots')),
    ),
    'interaction_metrics': dict(
        name='interaction_metrics',
        description='Record interaction counts in phenomena history.',
        excluded_world_keys=('interaction_metrics_version',),
        on=structural_evolution.configure_metrics,
        # B2: the version flag alone proves nothing; the toggle counts as
        # engaged only when interaction records were actually produced.
        engaged=lambda w: bool(interaction_output(w)),
        scrub=scrub_interactions,
    ),
}


def advance(w, periods):
    for _ in range(periods):
        engine.step(w)
    return w


def _ordered_digest(obj):
    """Digest that preserves dict insertion order.

    run_compare.digest sorts dict keys, so two worlds that differ only
    in the insertion order of a dict compare equal there even though
    iteration order can steer later steps (review 169). The trajectory
    comparison therefore uses this order-preserving digest; the final
    world/event comparison keeps the run_compare form.
    """
    canonical = json.dumps(obj, separators=(',', ':'),
                           ensure_ascii=False).encode('utf-8')
    return hashlib.sha256(canonical).hexdigest()


def _trajectory(w, periods, exclude=(), scrub=None):
    """Per-period (period, digest) pairs, so mid-run divergence is
    visible (B3). The period is the world's own period after the step,
    not the position in this list (review 166). When `scrub` is given
    it is applied to a deep copy of each period's snapshot, in the
    same run that produces the final world (review 164)."""
    entries = []
    for _ in range(periods):
        engine.step(w)
        snapshot = deepcopy(w) if scrub is not None else w.copy()
        if scrub is not None:
            scrub(snapshot)
        for key in exclude:
            snapshot.pop(key, None)
        entries.append((w.get('period'), _ordered_digest(snapshot)))
    return entries


def run_side(seed, periods, actors, toggle_name, side):
    w = baseline_world(seed, actors)
    apply = TOGGLES[toggle_name].get(side)
    context = apply(w) if apply is not None else None
    with context if context is not None else nullcontext():
        return advance(w, periods)


def _run_side_trajectory(seed, periods, actors, toggle_name, side,
                         exclude=(), scrub=None):
    """Run one side once and return (final world, trajectory entries).

    The scrubbed fields are themselves the toggle's output, so a raw
    digest comparison would always differ; the trajectory digests are
    taken with that output removed, per period. Final state and
    trajectory come from this single run (review 164: previously the
    scrubbed trajectory was produced by a second, separate run, so
    the final world and the trajectory could disagree).
    """
    w = baseline_world(seed, actors)
    apply = TOGGLES[toggle_name].get(side)
    context = apply(w) if apply is not None else None
    with context if context is not None else nullcontext():
        entries = _trajectory(w, periods, exclude, scrub)
    return w, entries


def _trajectory_report(off_entries, on_entries):
    first = next(((period, a, b) for (period, a), (_, b)
                  in zip(off_entries, on_entries) if a != b), None)
    return dict(equal=first is None and len(off_entries) == len(on_entries),
                periods=len(off_entries),
                first_diff_period=first[0] if first is not None else None)


def comparison_report(name, off, on, exclude=(), engaged=False, scrub=None,
                      trajectory=None):
    events = run_compare.compare_events(off['events'], on['events'])
    scrubbed_fields = 0
    if scrub is not None:
        off, on = deepcopy(off), deepcopy(on)
        scrubbed_fields = scrub(off) + scrub(on)
    world = run_compare.compare_worlds(off, on, exclude)
    # B1: a check whose subject never actually ran must not pass. The
    # verdict requires engagement as well as equality.
    equal = bool(engaged) and world['equal'] and events['equal']
    if trajectory is not None:
        equal = equal and trajectory['equal']
    return dict(toggle=name, equal=equal, world=world, events=events,
                excluded_world_keys=list(exclude), engaged=engaged,
                scrubbed_fields=scrubbed_fields, trajectory=trajectory)


def check_toggle(toggle_name, seed=1, periods=8, actors=100):
    if periods < 1:
        raise ValueError('periods must be at least 1: a check that '
                         'advances no season proves nothing')
    toggle = TOGGLES[toggle_name]
    exclude = toggle['excluded_world_keys']
    scrub = toggle.get('scrub')
    off, off_entries = _run_side_trajectory(seed, periods, actors, toggle_name,
                                            'off', exclude, scrub)
    on, on_entries = _run_side_trajectory(seed, periods, actors, toggle_name,
                                          'on', exclude, scrub)
    trajectory = _trajectory_report(off_entries, on_entries)
    engaged = toggle['engaged']
    # Engagement must be in the expected direction: the off side must
    # not engage and the on side must (review 165). A toggle that
    # engaged only on the off side is a failed check, not a pass.
    return comparison_report(toggle['name'], off, on, exclude,
                             not engaged(off) and engaged(on),
                             scrub, trajectory)


def check_custom(setup, seed=1, periods=8, actors=100, engaged=None):
    """Non-interference check for a caller-supplied setup.

    `engaged`, when given, is a probe like a toggle's: the check only
    passes when the off side does not engage it and the on side does.
    Without a probe the caller asserts what the setup changed, so the
    setup is treated as engaged -- but a run of zero periods is never
    a check at all and is rejected (review 167).
    """
    if periods < 1:
        raise ValueError('periods must be at least 1: a check that '
                         'advances no season proves nothing')
    off = baseline_world(seed, actors)
    setup(off, 'off')
    off_entries = _trajectory(off, periods)
    on = baseline_world(seed, actors)
    setup(on, 'on')
    on_entries = _trajectory(on, periods)
    trajectory = _trajectory_report(off_entries, on_entries)
    engaged_flag = True if engaged is None else (
        not engaged(off) and engaged(on))
    return comparison_report('custom', off, on, engaged=engaged_flag,
                             trajectory=trajectory)


def check_derivation(seed=1, periods=4, actors=100):
    w = advance(baseline_world(seed, actors), periods)
    k = next(k for k, actor in w['actors'].items()
             if actor['type'] == 'person' and engine.live(actor))
    before = run_compare.digest(w)
    life_timeline.profile(w, k)
    return dict(derivation='life_timeline.profile',
                unchanged=before == run_compare.digest(w), actor=k)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--toggle', choices=(*TOGGLES, 'all'), default='all')
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--periods', type=int, default=8)
    parser.add_argument('--actors', type=int, default=100)
    args = parser.parse_args()
    parameters = dict(seed=args.seed, periods=args.periods, actors=args.actors)
    if args.toggle == 'all':
        reports = [check_toggle(name, **parameters) for name in TOGGLES]
        derivation = check_derivation(**parameters)
        equal = all(report['equal'] for report in reports) and derivation['unchanged']
        result = [*reports, derivation]
    else:
        result = check_toggle(args.toggle, **parameters)
        equal = result['equal']
    print(json.dumps(result, ensure_ascii=False))
    return 0 if equal else 1


if __name__ == '__main__':
    raise SystemExit(main())
