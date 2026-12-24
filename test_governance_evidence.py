import unittest

import engine as e
import governance as gov
import institutions as inst
import structural_evolution as se


class GovernanceEvidence(unittest.TestCase):
    def world(self):
        w = e.init(42, 44)
        w['social_dynamics_version'] = 1
        se.configure(w)
        e.begin(w)
        return w

    def group(self, w, name):
        inst.found(w, '01', name, dict(op='organize', kind='mutual_aid', dues_cents=10), e.log)
        g = w['institutions'][name]
        g['members'] = ['01', '02', '03']
        return g

    def test_dissolution(self):
        w = self.world()
        g = self.group(w, 'a')
        w['period'] = 3
        g['history'] = [dict(period=p, contributors=n, transfers=0, distributed=0)
                        for p, n in enumerate([3, 0, 1, 0], 1)]
        gov.evolve(w, e)
        self.assertEqual(g['status'], 'dissolved')
        self.assertEqual(g['close_reason'], 'inactive_members')
        evidence = g['close_evidence']
        self.assertEqual(evidence, dict(rule='inactive_members', window=3, threshold_contributors=2,
                                        entries=[dict(period=2, contributors=0),
                                                 dict(period=3, contributors=1),
                                                 dict(period=4, contributors=0)], decision=True))
        self.assertTrue(gov.judge_dissolution(evidence))

    def test_active_period_prevents_dissolution(self):
        w = self.world()
        g = self.group(w, 'a')
        w['period'] = 2
        g['history'] = [dict(period=p, contributors=n, transfers=0, distributed=0)
                        for p, n in enumerate([1, 2, 0], 1)]
        gov.evolve(w, e)
        self.assertEqual(g.get('status', 'active'), 'active')
        self.assertNotIn('close_evidence', g)

    def test_judge_dissolution(self):
        evidence = dict(window=2, threshold_contributors=3, decision=False,
                        entries=[dict(period=1, contributors=2), dict(period=2, contributors=0)])
        self.assertTrue(gov.judge_dissolution(evidence))
        self.assertFalse(gov.judge_dissolution(dict(evidence, threshold_contributors=2)))
        self.assertFalse(gov.judge_dissolution(dict(evidence, window=3)))

    def test_merge(self):
        w = self.world()
        a = self.group(w, 'a')
        b = self.group(w, 'b')
        b['members'].append('04')
        b['alternative_of'] = 'a'
        gov.evolve(w, e)
        self.assertEqual(b['status'], 'merged')
        self.assertEqual(b['close_reason'], 'overlap')
        self.assertEqual(len(a['members']), 4)
        evidence = b['close_evidence']
        self.assertEqual(evidence, dict(
            rule='overlap', period=1, other='a', members_self=4, members_other=3,
            common=3, common_min=2, overlap_ratio=1., overlap_threshold=.6,
            policy_equal=True, dues_self=10, dues_other=10,
            votes=[dict(yes=3, total=4, threshold=.5), dict(yes=2, total=3, threshold=.5)],
            decision=True))
        self.assertTrue(gov.judge_merge(evidence))

    def test_judge_merge(self):
        vote = dict(yes=3, total=4, threshold=.5)
        evidence = dict(common=2, common_min=2, overlap_ratio=.6, overlap_threshold=.6,
                        policy_equal=None, votes=[vote, vote], decision=False)
        self.assertTrue(gov.judge_merge(evidence))
        for change in [dict(common=1), dict(overlap_ratio=.59), dict(policy_equal=False),
                       dict(votes=[vote, dict(vote, yes=2)]), dict(votes=[dict(vote, yes=2), vote])]:
            with self.subTest(change=change):
                self.assertFalse(gov.judge_merge(dict(evidence, decision=True, **change)))
