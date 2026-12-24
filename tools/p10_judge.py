"""P10 preregistered judgment (prepared ahead, plan proposal F).

The indicator definitions, thresholds and run shape are fixed by the
preregistration document (~/workspace/civchat/CivChat_P10事前登録
_2026-12-19.md) *before* the P10 long run exists, so that when the
run completes the judgment runs mechanically:

    python tools/p10_judge.py --run <treatment run dir> \
        --baseline-run <shuffle-control run dir>

Indicators (preregistered):
  I1 trait divergence vs drift baseline (revised method, review
     F-07). A single treatment run against a single baseline run
     cannot carry a verdict: under the null (no effect) the larger
     final value is the treatment's about half the time by chance.
     I1 therefore requires at least two treatment runs and two
     baseline runs. The verdict 'exceeds_baseline' is pronounced
     only when the treatment finals' mean is above the baseline
     finals' mean AND an exact one-sided permutation test over the
     pooled finals gives p <= 0.05. With fewer runs the verdict is
     'insufficient_runs' (the observed values are still reported);
     this is the only verdict with a gate-like reading, and even
     here the plan's rule applies: indicators and baselines only,
     no narrative selection. The comparison is only pronounced on
     eligible baselines: same seed set-up, same parameters, the
     shuffle switch on the baselines and off the treatments, and
     divergence series covering the same periods (a baseline that
     stopped early, ran unshuffled, or used different parameters is
     reported 'ineligible_baseline' with the reasons, and a final
     divergence that could not be computed is 'not_computable').
  I2 trait frequency x population dynamics correlation (revised
     method, review F-07). Pearson r is computed on the per-period
     CHANGES (first differences) of the divergence and population
     series, paired by period and pooled across treatment runs --
     not on the levels. Two trending level series correlate
     spuriously (|r| >= 0.3 in roughly two thirds of null pairs),
     while differenced series do not share that trend. |r| >= 0.3
     on at least MIN_DIFFERENCED_PAIRS differenced pairs is flagged
     'associated' (observation threshold, not a gate); with fewer
     pairs, or when r cannot be computed, the flag is
     'not_computable', so an unmeasurable correlation is never
     recorded as no association. The level correlation is still
     reported as 'level_pearson_r' for reference. Read the flag as
     what it measures: an association between changes in the
     divergence index and changes in the population. It does not
     directly measure trait frequencies against population
     dynamics.
  I3 dissonance resolution paths (P6c output, included by the
     2026-12-19 dependency judgment): the resolution breakdown
     proportions and the half-life. Observation only.
  I4 constraint adoption (P7 output, same judgment): whether any
     tool stance was adopted, and how many enforcement records the
     run produced. Observation only.
  Premise counts (stance-proposals unit, J6): I3 and I4 also carry
     the number of stance motions proposed and the number of
     institutions holding a current stance, so a zero caused by a
     missing front end is distinguishable from a zero at the later
     gates in the judgment JSON alone.

Worlds that lack a layer report None for its indicators instead of
failing: a run without the layer is itself a recorded condition.
"""

import argparse
import json
import math
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

ASSOCIATION_THRESHOLD = 0.3
MIN_RUNS_PER_SIDE = 2
PERMUTATION_ALPHA = 0.05
MIN_DIFFERENCED_PAIRS = 8


def _pearson(xs, ys):
    n = min(len(xs), len(ys))
    if n < 3:
        return None
    xs, ys = xs[:n], ys[:n]
    mx = sum(xs) / n
    my = sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0:
        return None
    return round(sxy / math.sqrt(sxx * syy), 6)


def _as_runs(world_or_runs):
    """Accept a single world dict or a list of them; return a list."""
    if world_or_runs is None:
        return []
    if isinstance(world_or_runs, (list, tuple)):
        return list(world_or_runs)
    return [world_or_runs]


def _final_divergence(w):
    series = _divergence_series(w)
    if not series:
        return None
    return series[-1]['value']


def _permutation_p(treatment_finals, baseline_finals):
    """Exact one-sided permutation p-value for the difference of
    means (treatment minus baseline), enumerating every split of
    the pooled finals into groups of the observed sizes. Returns
    None when the enumeration would be too large (the caller then
    cannot pronounce the verdict)."""
    import itertools
    pooled = list(treatment_finals) + list(baseline_finals)
    n_treat = len(treatment_finals)
    total = sum(pooled)
    observed = (sum(treatment_finals) / n_treat
                - sum(baseline_finals) / len(baseline_finals))
    splits = 0
    at_least = 0
    for combo in itertools.combinations(range(len(pooled)), n_treat):
        splits += 1
        if splits > 200000:
            return None
        chosen = sum(pooled[i] for i in combo)
        diff = (chosen / n_treat
                - (total - chosen) / (len(pooled) - n_treat))
        if diff >= observed - 1e-12:
            at_least += 1
    return round(at_least / splits, 6)


def _divergence_series(w):
    state = w.get('emotion_evolution')
    if not state:
        return None
    return state.get('stats', {}).get('divergence', [])


def _stance_premise(w):
    """Premise counts for I3/I4 (stance-proposals unit, J6): how many
    stance motions were proposed at all, how many institutions
    hold a current stance of any type, and how many ever adopted
    one (adopted-then-repealed is not never-adopted). A zero I3/I4 with zero premise
    counts means the front end never fired; a zero with nonzero
    counts means the later gates did not engage -- the two zeros
    read differently, so the counts ride along in the judgment."""
    motions = 0
    with_current = 0
    ever_adopted = 0
    for g in w.get('institutions', {}).values():
        motions += sum(1 for m in g.get('motions', [])
                       if m.get('field') == 'stance')
        chains = g.get('stances') or {}
        # Each stance type has its own chain: whether an institution
        # currently holds a stance is the disjunction over types,
        # not the last record of the last type scanned (review 70).
        current_any = False
        adopted_any = False
        for chain in chains.values():
            current = False
            for record in chain['versions']:
                if record['action'] == 'adopt':
                    current = True
                    adopted_any = True
                elif record['action'] == 'repeal':
                    current = False
            current_any = current_any or current
        if current_any:
            with_current += 1
        # Institutions that adopted at some point but hold nothing
        # now still show the mechanism fired (review 71); the
        # current count alone reads the same as never adopting.
        if adopted_any:
            ever_adopted += 1
    return {'stance_motions': motions,
            'institutions_with_current_stance': with_current,
            'institutions_ever_adopted_stance': ever_adopted}


def _baseline_eligibility(w, baseline):
    """Why the baseline run cannot carry the I1 comparison, as a
    list of problems (empty when it can). The preregistration
    fixes the baseline as the same world and the same rates with
    only the transmission shuffled, both runs complete over the
    same periods: pronouncing 'exceeds_baseline' against a
    baseline that stopped early, ran unshuffled, or used
    different parameters would judge a comparison that was never
    the registered one."""
    problems = []
    series = _divergence_series(w)
    base_series = _divergence_series(baseline)
    if not base_series:
        problems.append('baseline run has no divergence series')
    elif not series or [row['period'] for row in base_series] \
            != [row['period'] for row in series]:
        problems.append('baseline divergence series does not cover '
                        'the treatment periods')
    if baseline.get('seed') != w.get('seed'):
        problems.append('baseline seed differs from the treatment seed')
    if (baseline.get('emotion_evolution') or {}).get('params') \
            != (w.get('emotion_evolution') or {}).get('params'):
        problems.append('baseline emotion-evolution parameters '
                        'differ from the treatment parameters')
    if w.get('emotion_transmission_shuffle'):
        problems.append('treatment run itself carries the shuffle switch')
    if not baseline.get('emotion_transmission_shuffle'):
        problems.append('baseline run does not carry the shuffle switch')
    return problems


def compute_indicators(w, baseline=None):
    treatments = _as_runs(w)
    baselines = _as_runs(baseline)
    w = treatments[0] if treatments else {}
    out = {'I1': None, 'I2': None, 'I3': None, 'I4': None}
    premise = _stance_premise(w)
    series = _divergence_series(w)
    if series:
        treatment_finals = [_final_divergence(t) for t in treatments]
        baseline_finals = [_final_divergence(b) for b in baselines]
        eligibility = []
        for b in baselines:
            for problem in _baseline_eligibility(w, b):
                if problem not in eligibility:
                    eligibility.append(problem)
        p_value = None
        if not baselines:
            verdict = 'no_baseline'
        elif eligibility:
            verdict = 'ineligible_baseline'
        elif any(v is None for v in treatment_finals + baseline_finals):
            verdict = 'not_computable'
        elif len(treatments) < MIN_RUNS_PER_SIDE \
                or len(baselines) < MIN_RUNS_PER_SIDE:
            # One run per side cannot separate an effect from the
            # run-to-run spread (review F-07): report the values,
            # pronounce nothing.
            verdict = 'insufficient_runs'
        else:
            p_value = _permutation_p(treatment_finals, baseline_finals)
            mean_diff = (sum(treatment_finals) / len(treatment_finals)
                         - sum(baseline_finals) / len(baseline_finals))
            if p_value is None:
                verdict = 'not_computable'
            elif mean_diff > 0 and p_value <= PERMUTATION_ALPHA:
                verdict = 'exceeds_baseline'
            else:
                verdict = 'not_above_baseline'
        out['I1'] = {
            'treatment_final_divergence': treatment_finals[0],
            'baseline_final_divergence': (baseline_finals[0]
                                          if baseline_finals else None),
            'treatment_finals': treatment_finals,
            'baseline_finals': baseline_finals,
            'treatment_runs': len(treatments),
            'baseline_runs': len(baselines),
            'permutation_p': p_value,
            'verdict': verdict,
            'eligibility': eligibility,
        }
        # Pair by period, not by position: population_history[i]
        # is the population at the end of period i+1, and each
        # divergence entry names its own period. A period whose
        # divergence could not be computed (value None) or that
        # has no population entry is left out of the pairing
        # instead of shifting every later pair out of alignment.
        # The correlation itself is taken on first differences
        # (review F-07), pooled over the treatment runs.
        level_pairs = []
        diff_pairs = []
        for t in treatments:
            population = t.get('population_history', [])
            pairs = [(row['value'], float(population[row['period'] - 1]))
                     for row in (_divergence_series(t) or [])
                     if row['value'] is not None
                     and 0 < row['period'] <= len(population)]
            level_pairs.extend(pairs)
            diff_pairs.extend(
                (pairs[i + 1][0] - pairs[i][0],
                 pairs[i + 1][1] - pairs[i][1])
                for i in range(len(pairs) - 1))
        level_r = _pearson([v for v, _ in level_pairs],
                           [p for _, p in level_pairs])
        r = _pearson([v for v, _ in diff_pairs],
                     [p for _, p in diff_pairs])
        enough = len(diff_pairs) >= MIN_DIFFERENCED_PAIRS
        out['I2'] = {'pearson_r': r,
                     'level_pearson_r': level_r,
                     'flag': ('not_computable'
                              if r is None or not enough else
                              'associated'
                              if abs(r) >= ASSOCIATION_THRESHOLD
                              else 'not_flagged'),
                     'paired_periods': len(diff_pairs)}
    state = w.get('dissonance')
    if state is not None:
        import dissonance
        breakdown = dissonance.resolution_breakdown(w)
        total = sum(breakdown.values())
        proportions = {k: (round(v / total, 6) if total else 0.0)
                       for k, v in breakdown.items()}
        out['I3'] = {'breakdown': breakdown, 'proportions': proportions,
                     'half_life': dissonance.half_life(w),
                     'premise': premise}
    tools = w.get('constraint_tools')
    if tools is not None:
        adopted = 0
        for g in w.get('institutions', {}).values():
            chain = (g.get('stances') or {}).get('tool')
            if chain:
                adopted += sum(1 for v in chain['versions']
                               if v['action'] == 'adopt')
        out['I4'] = {'tool_adoptions': adopted,
                     'enforcements': len(tools['enforcements']),
                     'cases': len(tools['cases']),
                     'premise': premise}
    # A world without the constraint-tools layer leaves I4 as
    # None, as the preregistration prescribes for a missing layer:
    # reporting adoptions/enforcements of 0 there would read as a
    # layer that ran and produced nothing, which is a different
    # (and stronger) statement than the layer being absent.
    return out


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', required=True, action='append',
                        help='treatment run dir (repeat for multiple runs)')
    parser.add_argument('--baseline-run', action='append', default=[],
                        help='baseline run dir (repeat for multiple runs)')
    args = parser.parse_args(argv)
    import run as run_module
    treatments = [run_module.load(Path(p))[0] for p in args.run]
    baselines = [run_module.load(Path(p))[0] for p in args.baseline_run]
    print(json.dumps(compute_indicators(
        treatments if len(treatments) > 1 else treatments[0],
        baselines if len(baselines) > 1 else (baselines[0] if baselines else None)),
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
