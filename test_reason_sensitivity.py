import unittest
from copy import deepcopy

import engine
import governance
import institutions
import reason_sensitivity as sensitivity
import structural_evolution


class ReasonSensitivity(unittest.TestCase):
    def setUp(self):
        self.dissolution = dict(
            rule='inactive_members', window=3, threshold_contributors=2, decision=True,
            entries=[dict(period=p, contributors=n) for p, n in enumerate([0, 1, 0], 1)],
        )
        self.merge = dict(
            rule='overlap', common=2, common_min=2, overlap_ratio=0.65,
            overlap_threshold=0.6, policy_equal=None, decision=True,
            votes=[dict(yes=3, total=4, threshold=0.5),
                   dict(yes=4, total=5, threshold=0.6)],
        )

    def test_dissolution(self):
        self.assertTrue(sensitivity.rejudge(self.dissolution))
        self.assertFalse(sensitivity.rejudge(self.dissolution, dict(threshold_contributors=1)))
        self.assertTrue(sensitivity.rejudge(self.dissolution, dict(threshold_contributors=3)))
        self.assertTrue(sensitivity.rejudge(self.dissolution, dict(window=2)))
        self.assertEqual(sensitivity.margin(self.dissolution), 0)

    def test_merge(self):
        self.assertTrue(sensitivity.rejudge(self.merge))
        self.assertFalse(sensitivity.rejudge(self.merge, dict(common_min=3)))
        self.assertFalse(sensitivity.rejudge(self.merge, dict(overlap_threshold=0.7)))
        self.assertTrue(sensitivity.rejudge(self.merge, dict(common_min=1)))
        self.assertEqual(sensitivity.margin(self.merge), 0)

    def test_vote_scaling_preserves_evidence(self):
        evidence = dict(self.merge, votes=[dict(yes=3, total=5, threshold=0.6)])
        original = deepcopy(evidence)
        self.assertFalse(sensitivity.rejudge(evidence))
        self.assertTrue(sensitivity.rejudge(evidence, dict(vote_threshold_scale=0.9)))
        self.assertEqual(evidence, original)

    def test_collect_evidence(self):
        world = dict(institutions={'b': dict(close_evidence=self.dissolution), 'a': {}})
        dissolution = dict(institution='b', rule='inactive_members', evidence=self.dissolution)
        self.assertEqual(sensitivity.collect_evidence(world), [dissolution])
        world['institutions']['a']['close_evidence'] = self.merge
        merge = dict(institution='a', rule='overlap', evidence=self.merge)
        self.assertEqual(sensitivity.collect_evidence(world), [merge, dissolution])

    def test_analyze(self):
        world = dict(institutions=dict(a=dict(close_evidence=self.dissolution),
                                       b=dict(close_evidence=self.merge)))
        report = sensitivity.analyze(sensitivity.collect_evidence(world))
        self.assertEqual(report['baseline_mismatches'], 0)
        expected_flips = {
            'inactive_members:threshold_contributors=1': 1,
            'inactive_members:threshold_contributors=3': 0,
            'inactive_members:window=2': 0,
            'overlap:common_min=1': 0,
            'overlap:common_min=3': 1,
            'overlap:overlap_threshold=0.5': 0,
            'overlap:overlap_threshold=0.7': 1,
            'overlap:vote_threshold_scale=0.9': 0,
            'overlap:vote_threshold_scale=1.1': 0,
        }
        self.assertEqual(report['aggregate'],
                         {key: dict(total=1, flipped=count)
                          for key, count in expected_flips.items()})

    def test_loosening_variations_not_assessable_on_positive_only_evidence(self):
        # F-06: flipped=0 for loosening variations is structural when
        # every stored decision is True; it must not read as robust.
        world = dict(institutions=dict(a=dict(close_evidence=self.dissolution),
                                       b=dict(close_evidence=self.merge)))
        report = sensitivity.analyze(sensitivity.collect_evidence(world))
        self.assertTrue(report['evidence_scope']['positive_only'])
        for key in sensitivity.LOOSENING_VARIATIONS:
            self.assertEqual(report['variation_verdicts'][key],
                             'not_assessable_positive_only_evidence', key)
        self.assertEqual(
            report['variation_verdicts']['inactive_members:threshold_contributors=1'],
            'sensitive')

    def test_unknown_rule(self):
        with self.assertRaises(ValueError):
            sensitivity.rejudge(dict(rule='unknown'))

    def test_engine_dissolution(self):
        world = engine.init(42, 44)
        world['social_dynamics_version'] = 1
        structural_evolution.configure(world)
        engine.begin(world)
        institutions.found(world, '01', 'a',
                           dict(op='organize', kind='mutual_aid', dues_cents=10), engine.log)
        group = world['institutions']['a']
        group['members'] = ['01', '02', '03']
        world['period'] = 3
        group['history'] = [dict(period=p, contributors=n, transfers=0, distributed=0)
                            for p, n in enumerate([3, 0, 1, 0], 1)]
        governance.evolve(world, engine)
        records = sensitivity.collect_evidence(world)
        self.assertEqual(records, [dict(institution='a', rule='inactive_members',
                                        evidence=group['close_evidence'])])
        result = sensitivity.analyze(records)['records'][0]
        self.assertTrue(result['stored_decision'])
        self.assertTrue(result['baseline_match'])


if __name__ == '__main__':
    unittest.main()
