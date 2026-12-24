"""Run the baseline simulation for each condition and seed in an experiment."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
from statistics import median

import adaptive
import development_cycle
import emotions
import engine
import experiment_spec
import run


CONFIGURATION = (
    'baseline: phase via adaptive.configure, annual review off; '
    'only the baseline condition is implemented -- any other condition '
    'raises instead of silently running the baseline (F-05)'
)

# F-05 (2026-12-21 review): run_plan.conditions used to be labels only:
# every condition ran the identical baseline setup, so all conditions
# produced the same simulation under different names. The only
# condition whose setup is actually implemented here is 'baseline'.
# Asking for any other condition is an error, not a silent baseline run.
IMPLEMENTED_CONDITIONS = ('baseline',)


def condition_settings(condition):
    if condition not in IMPLEMENTED_CONDITIONS:
        raise ValueError(
            f'condition {condition!r} is not implemented in multi_seed; '
            f'implemented conditions: {list(IMPLEMENTED_CONDITIONS)}')
    return dict(adaptive_phase='adaptive', development_cycle='off')


def load_spec(path) -> dict:
    if not experiment_spec.verify(path):
        raise ValueError(f'invalid experiment spec: {path}')
    return experiment_spec.load(path)


def build_matrix(spec, seeds) -> list[dict]:
    plan = spec['run_plan']
    if len(seeds) != plan['repetitions']:
        raise ValueError('seed count must match run_plan.repetitions')
    if len(set(seeds)) != len(seeds):
        raise ValueError('seeds must be unique')
    return [
        {'condition': condition, 'seed': seed, 'entry_id': f'{condition}#{seed}'}
        for condition in plan['conditions']
        for seed in seeds
    ]


def run_entry(entry, years, work_root) -> dict:
    if years < 1:
        raise ValueError('years must be at least 1')
    name = re.sub(r'[^\w.-]', '_', entry['entry_id'])
    if name in ('', '.', '..'):
        raise ValueError('invalid entry directory name')
    root = Path(work_root) / name
    if root.exists() or root.is_symlink():
        raise FileExistsError(f'entry directory already exists: {root}')
    run.fork(run.save_dir('year0'), root)
    try:
        world, physics = run.load(root)
        settings = condition_settings(entry['condition'])
        world['seed'] = entry['seed']
        adaptive.configure(world, settings['adaptive_phase'])
        development_cycle.configure(world, settings['development_cycle'],
                                    require_review=False)
        emotions.initialize(world)
        # engine.step advances the world without writing a population report,
        # so the yearly summary is measured here. median_cash is the median of
        # live persons' cash holdings (the bereavement_exp/ab.py measure); it
        # is not the SOL index and is not labelled as such.
        events_total = 0
        adults = minors = 0
        median_cash = 0.0
        for _ in range(years):
            first_event = world['event_seq']
            for _ in range(4):
                physics, _ = engine.step(world, physics, novelty=False)
            events_total += world['event_seq'] - first_event
            cash = [
                world['money'][key] / 100
                for key, actor in world['actors'].items()
                if actor['type'] == 'person' and engine.live(actor)
            ]
            adults = len(cash)
            minors = sum(not child.get('adult') for child in world['children'].values())
            median_cash = round(median(cash), 2)
        return {
            'condition': entry['condition'],
            'condition_settings': settings,
            'seed': entry['seed'],
            'years': years,
            'final_period': world['period'],
            'adults': adults,
            'minors': minors,
            'median_cash': median_cash,
            'events_total': events_total,
        }
    finally:
        shutil.rmtree(root)


def execute(spec_path, seeds, years, work_root, runner=None) -> dict:
    spec = load_spec(spec_path)
    matrix = build_matrix(spec, seeds)
    if runner is None:
        runner = run_entry
    return {
        'spec_hash': experiment_spec.spec_hash(spec),
        'seed_selection': spec['run_plan']['seed_selection'],
        'configuration': CONFIGURATION,
        'results': [runner(entry, years, work_root) for entry in matrix],
    }


def aggregate_digest(aggregate) -> str:
    canonical = json.dumps(
        aggregate['results'], sort_keys=True, separators=(',', ':'), ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('spec', type=Path)
    parser.add_argument('seeds_csv')
    parser.add_argument('years', type=int)
    parser.add_argument('work_root', type=Path)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    try:
        if args.out.exists() or args.out.is_symlink():
            raise FileExistsError(f'output already exists: {args.out}')
        seeds = [int(seed) for seed in args.seeds_csv.split(',')]
        aggregate = execute(args.spec, seeds, args.years, args.work_root)
        aggregate['digest'] = aggregate_digest(aggregate)
        with args.out.open('x', encoding='utf-8') as output:
            json.dump(aggregate, output, ensure_ascii=False)
    except (OSError, ValueError) as exc:
        parser.exit(1, f'{exc}\n')
    print(aggregate['digest'])


if __name__ == '__main__':
    main()
