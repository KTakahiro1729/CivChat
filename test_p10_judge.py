"""P10 preregistration (advance preparation) tests: the judge's
indicator computation on synthetic worlds, including the drift
baseline comparison and the P6c / P7 outputs (included by the
2026-12-19 dependency judgment)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / 'tools'))

import p10_judge


PARAMS = {'copy_error_rate': 0.05, 'transmission_rate': 0.3,
          'hybrid_rate': 0.1}


def world(divergence=(0.1, 0.2, 0.4), population=(100, 110, 130, 160),
          baseline=False):
    w = {
        'seed': 7,
        'population_history': list(population),
        'emotion_evolution': {'params': dict(PARAMS),
                              'stats': {'divergence': [
                                  {'period': i + 1, 'value': v}
                                  for i, v in enumerate(divergence)]}},
        'institutions': {},
    }
    if baseline:
        w['emotion_transmission_shuffle'] = True
    return w


class Indicators(unittest.TestCase):
    def test_i1_single_pair_is_insufficient(self):
        # F-07: one run per side pronounces nothing, however large
        # the single difference looks.
        treatment = world(divergence=(0.1, 0.5))
        baseline = world(divergence=(0.1, 0.2), baseline=True)
        out = p10_judge.compute_indicators(treatment, baseline)
        self.assertEqual(out['I1']['verdict'], 'insufficient_runs')
        self.assertEqual(out['I1']['treatment_final_divergence'], 0.5)
        self.assertEqual(out['I1']['eligibility'], [])

    def test_i1_exceeds_baseline_multi_run(self):
        treatments = [world(divergence=(0.1, v))
                      for v in (0.50, 0.52, 0.48, 0.51)]
        baselines = [world(divergence=(0.1, v), baseline=True)
                     for v in (0.20, 0.22, 0.19, 0.21)]
        out = p10_judge.compute_indicators(treatments, baselines)
        self.assertEqual(out['I1']['verdict'], 'exceeds_baseline')
        self.assertLessEqual(out['I1']['permutation_p'], 0.05)
        self.assertEqual(out['I1']['treatment_runs'], 4)

    def test_i1_not_above_baseline(self):
        treatments = [world(divergence=(0.1, v))
                      for v in (0.20, 0.22, 0.19, 0.21)]
        baselines = [world(divergence=(0.1, v), baseline=True)
                     for v in (0.50, 0.52, 0.48, 0.51)]
        out = p10_judge.compute_indicators(treatments, baselines)
        self.assertEqual(out['I1']['verdict'], 'not_above_baseline')

    def test_i1_overlapping_runs_are_not_above(self):
        # Interleaved finals: the mean difference is small and the
        # permutation test cannot separate the sides.
        treatments = [world(divergence=(0.1, v))
                      for v in (0.30, 0.34, 0.28, 0.36)]
        baselines = [world(divergence=(0.1, v), baseline=True)
                     for v in (0.31, 0.29, 0.35, 0.27)]
        out = p10_judge.compute_indicators(treatments, baselines)
        self.assertEqual(out['I1']['verdict'], 'not_above_baseline')

    def test_i1_no_baseline(self):
        out = p10_judge.compute_indicators(world())
        self.assertEqual(out['I1']['verdict'], 'no_baseline')

    def test_i1_ineligible_baseline(self):
        treatment = world(divergence=(0.1, 0.2, 0.4))
        stopped_early = world(divergence=(0.1, 0.2), baseline=True)
        out = p10_judge.compute_indicators(treatment, stopped_early)
        self.assertEqual(out['I1']['verdict'], 'ineligible_baseline')
        self.assertTrue(any('periods' in problem
                            for problem in out['I1']['eligibility']))
        unshuffled = world(divergence=(0.1, 0.2, 0.4))
        out = p10_judge.compute_indicators(treatment, unshuffled)
        self.assertEqual(out['I1']['verdict'], 'ineligible_baseline')
        self.assertTrue(any('shuffle' in problem
                            for problem in out['I1']['eligibility']))
        different_rates = world(divergence=(0.1, 0.2, 0.4), baseline=True)
        different_rates['emotion_evolution']['params'][
            'transmission_rate'] = 0.2
        out = p10_judge.compute_indicators(treatment, different_rates)
        self.assertEqual(out['I1']['verdict'], 'ineligible_baseline')
        self.assertTrue(any('parameters' in problem
                            for problem in out['I1']['eligibility']))

    def test_i1_not_computable_final(self):
        treatment = world(divergence=(0.1, None))
        baseline = world(divergence=(0.1, 0.2), baseline=True)
        out = p10_judge.compute_indicators(treatment, baseline)
        self.assertEqual(out['I1']['verdict'], 'not_computable')
        self.assertIsNone(out['I1']['treatment_final_divergence'])

    def test_i2_correlation_flag(self):
        # F-07: the flag is on first differences, with enough
        # differenced pairs. Quadratic growth in both series gives
        # near-perfectly correlated changes.
        divergence = tuple(0.01 * i * i for i in range(10))
        population = tuple(100 + 10 * i * i for i in range(10))
        out = p10_judge.compute_indicators(
            world(divergence=divergence, population=population))
        self.assertIsNotNone(out['I2']['pearson_r'])
        self.assertEqual(out['I2']['flag'], 'associated')
        self.assertGreaterEqual(out['I2']['paired_periods'],
                                p10_judge.MIN_DIFFERENCED_PAIRS)

    def test_i2_trending_levels_do_not_flag_on_differences(self):
        # Two unrelated series that both trend upward correlate on
        # levels but their changes are opposed here, so the revised
        # flag must not fire.
        divergence = tuple(0.1 * i for i in range(10))
        population = tuple(100 + (100 - 5 * i) * (i % 2)
                           + 10 * i for i in range(10))
        out = p10_judge.compute_indicators(
            world(divergence=divergence, population=population))
        self.assertNotEqual(out['I2']['flag'], 'associated')

    def test_i2_not_computable_flag(self):
        out = p10_judge.compute_indicators(world(divergence=(0.1, 0.2)))
        self.assertIsNone(out['I2']['pearson_r'])
        self.assertEqual(out['I2']['flag'], 'not_computable')

    def test_i2_pairs_by_period_across_gaps(self):
        w = world()
        w['emotion_evolution']['stats']['divergence'] = [
            {'period': 1, 'value': 0.1},
            {'period': 2, 'value': None},
            {'period': 3, 'value': 0.4},
            {'period': 4, 'value': 0.8},
        ]
        w['population_history'] = [100, 999, 130, 160]
        out = p10_judge.compute_indicators(w)
        # Period 2 is out (no value); the rest pair with the
        # population of their own period, not their position, so
        # three level pairs remain and two differenced pairs are
        # formed -- too few to flag, hence not_computable.
        self.assertEqual(out['I2']['paired_periods'], 2)
        self.assertEqual(out['I2']['flag'], 'not_computable')

    def test_i3_breakdown_and_half_life(self):
        w = world()
        w['dissonance'] = {'events': [
            {'status': 'closed', 'resolution': 'exit',
             'period_first': 1, 'period_last': 3},
            {'status': 'open', 'resolution': None,
             'period_first': 2, 'period_last': 2}], 'open': {}}
        out = p10_judge.compute_indicators(w)
        self.assertEqual(out['I3']['breakdown']['exit'], 1)
        self.assertEqual(out['I3']['half_life'], 3)

    def test_i4_adoptions_and_enforcements(self):
        w = world()
        w['institutions'] = {'a': {'stances': {'tool': {'versions': [
            {'action': 'adopt'}, {'action': 'repeal'},
            {'action': 'adopt'}]}}}}
        w['constraint_tools'] = {'enforcements': [1, 2], 'cases': [1]}
        out = p10_judge.compute_indicators(w)
        self.assertEqual(out['I4']['tool_adoptions'], 2)
        self.assertEqual(out['I4']['enforcements'], 2)

    def test_premise_counts_ride_along(self):
        w = world()
        w['constraint_tools'] = {'enforcements': [], 'cases': []}
        w['institutions'] = {
            'a': {'motions': [{'field': 'stance'}, {'field': 'dues'},
                              {'field': 'stance'}],
                  'stances': {'hypothesis': {'versions': [
                      {'action': 'adopt'}]}}},
            'b': {'motions': [{'field': 'stance'}],
                  'stances': {'tool': {'versions': [
                      {'action': 'adopt'}, {'action': 'repeal'}]}}},
        }
        out = p10_judge.compute_indicators(w)
        self.assertEqual(out['I4']['premise'],
                         {'stance_motions': 3,
                          'institutions_with_current_stance': 1,
                          'institutions_ever_adopted_stance': 2})

    def test_premise_current_stance_is_per_type_not_scan_order(self):
        # Review 70/71: a current hypothesis stance counts even when
        # a repealed tool stance is scanned after it (and in the
        # reverse order), and adopted-then-repealed institutions are
        # counted separately from never-adopted ones.
        for stances in (
                {'hypothesis': {'versions': [{'action': 'adopt'}]},
                 'tool': {'versions': [{'action': 'adopt'},
                                       {'action': 'repeal'}]}},
                {'tool': {'versions': [{'action': 'adopt'},
                                       {'action': 'repeal'}]},
                 'hypothesis': {'versions': [{'action': 'adopt'}]}}):
            w = world()
            w['constraint_tools'] = {'enforcements': [], 'cases': []}
            w['institutions'] = {'a': {'motions': [], 'stances': stances},
                                 'b': {'motions': [], 'stances': {}}}
            out = p10_judge.compute_indicators(w)
            self.assertEqual(
                out['I4']['premise']['institutions_with_current_stance'],
                1)
            self.assertEqual(
                out['I4']['premise']['institutions_ever_adopted_stance'],
                1)

    def test_missing_layers_report_none(self):
        out = p10_judge.compute_indicators({'institutions': {}})
        self.assertIsNone(out['I1'])
        self.assertIsNone(out['I3'])
        # The preregistration prescribes None for a missing layer:
        # a world without constraint tools has no I4, not an I4 of
        # zeros (which would read as a layer that ran and produced
        # nothing).
        self.assertIsNone(out['I4'])


if __name__ == '__main__':
    unittest.main()
