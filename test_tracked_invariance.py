"""Small-world checks for the tracked invariance harness."""

import unittest
from unittest.mock import patch

import tracked_invariance


class TrackedInvarianceTests(unittest.TestCase):
    def test_affect_snapshots(self):
        report = tracked_invariance.check_toggle('affect_snapshots')
        self.assertTrue(report['engaged'], report)
        self.assertTrue(report['equal'], report)

    def test_interaction_metrics(self):
        report = tracked_invariance.check_toggle('interaction_metrics')
        self.assertTrue(report['engaged'], report)
        self.assertTrue(report['equal'], report)

    def test_derivation(self):
        report = tracked_invariance.check_derivation()
        self.assertTrue(report['unchanged'], report)

    def test_contamination(self):
        def setup(w, side):
            if side == 'on':
                first_actor_key = next(iter(w['actors']))
                w['money'][first_actor_key] += 100

        report = tracked_invariance.check_custom(setup)
        self.assertFalse(report['equal'], report)
        self.assertIsNotNone(report['world']['first_diff'], report)

    def test_no_toggle_determinism(self):
        report = tracked_invariance.check_custom(lambda w, side: None)
        self.assertEqual(report['world']['digest_a'], report['world']['digest_b'])
        self.assertTrue(report['events']['equal'], report)

    def test_unengaged_check_cannot_pass(self):
        # B1: identical worlds and events are not enough; a check whose
        # subject never engaged must fail.
        world = {'events': [], 'period': 0}
        report = tracked_invariance.comparison_report(
            'dummy', world, dict(world), engaged=False)
        self.assertFalse(report['equal'], report)
        report = tracked_invariance.comparison_report(
            'dummy', world, dict(world), engaged=True)
        self.assertTrue(report['equal'], report)

    def test_interaction_metrics_engagement_requires_actual_output(self):
        # B2: the version flag alone does not prove the metrics ran.
        engaged = tracked_invariance.TOGGLES['interaction_metrics']['engaged']
        self.assertFalse(engaged({'interaction_metrics_version': 1}))
        self.assertFalse(engaged({
            'interaction_metrics_version': 1,
            'phenomena': {'history': [{'period': 1}]},
        }))
        self.assertTrue(engaged({
            'interaction_metrics_version': 1,
            'phenomena': {'history': [
                {'period': 1, 'interactions': {'joins': 2}}]},
        }))

    def test_trajectory_detects_transient_divergence(self):
        # B3: a mid-run difference that is later undone leaves the final
        # world and the event stream equal, but the per-period trajectory
        # comparison must still catch it.
        real_step = tracked_invariance.engine.step
        seen = []
        calls = {}

        def step(w):
            if not any(w is other for other in seen):
                seen.append(w)
            real_step(w)
            if len(seen) == 2 and w is seen[1]:
                calls[id(w)] = calls.get(id(w), 0) + 1
                if calls[id(w)] == 2:
                    w['transient_probe'] = 1
                elif calls[id(w)] == 3:
                    del w['transient_probe']

        with patch.object(tracked_invariance.engine, 'step', step):
            report = tracked_invariance.check_custom(lambda w, side: None)
        self.assertTrue(report['world']['equal'], report)
        self.assertTrue(report['events']['equal'], report)
        self.assertFalse(report['trajectory']['equal'], report)
        # Review 166: the reported value is the world's period after
        # the step in which the divergence appeared (the second step
        # ends at period 2), not the zero-based position in the
        # digest list (which was 1).
        self.assertEqual(report['trajectory']['first_diff_period'], 2)
        self.assertFalse(report['equal'], report)

    def test_zero_periods_is_not_a_check(self):
        # Review 167: a custom check that advances no season used to
        # pass on two empty, trivially equal trajectories.
        with self.assertRaises(ValueError):
            tracked_invariance.check_custom(lambda w, side: None, periods=0)
        with self.assertRaises(ValueError):
            tracked_invariance.check_toggle('affect_snapshots', periods=0)

    def test_engagement_in_wrong_direction_fails(self):
        # Review 165: engagement on the off side only (and not on the
        # on side) used to count as engagement.
        fake = dict(
            name='reverse_probe',
            description='Engages on the off side only.',
            excluded_world_keys=('reverse_probe_state',),
            off=lambda w: w.update(reverse_probe_state=1),
            engaged=lambda w: bool(w.get('reverse_probe_state')),
        )
        with patch.dict(tracked_invariance.TOGGLES,
                        {'reverse_probe': fake}):
            report = tracked_invariance.check_toggle('reverse_probe')
        self.assertFalse(report['engaged'], report)
        self.assertFalse(report['equal'], report)

    def test_dict_insertion_order_divergence_is_detected(self):
        # Review 169 (trajectory side): run_compare's canonical form
        # sorts dict keys, so an order-only change compares equal
        # there; the trajectory digest preserves insertion order
        # because iteration order can steer later steps.
        def setup(w, side):
            probe = {'k%d' % i: i for i in range(8)}
            if side == 'on':
                probe = dict(reversed(list(probe.items())))
            w['order_probe'] = probe

        report = tracked_invariance.check_custom(setup)
        self.assertTrue(report['world']['equal'], report)
        self.assertFalse(report['trajectory']['equal'], report)
        self.assertFalse(report['equal'], report)


if __name__ == '__main__':
    unittest.main()
