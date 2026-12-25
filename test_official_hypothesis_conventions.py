"""Official hypothesis review convention in world state
(2026-12-25, following N-6 units 2-4).

The review interval (review_cooldown) lives in
w['official_hypothesis_conventions'] as one world-wide set, seeded
with the former constant value, and its history is recorded through
quasi_parameters. These tests show: the seeded value equals the
constant and is not overwritten, a world without the state key
reads the constant and season_end seeds the state as a backstop,
the history records the value and its changes and records nothing
where the machinery is not enabled, and a changed state value
actually governs the review interval.
"""
import unittest

import engine as e
import official_hypothesis as oh
import quasi_parameters as qp
from test_official_hypothesis import (FakeLog, FixedApi, add_row,
                                      adopt, fake_rng, make_world)


def reviews(g):
    return [m for m in g['motions']
            if m.get('origin') == 'review:prediction_error']


class ReviewConvention(unittest.TestCase):
    def test_seeded_value_matches_constant_and_is_kept(self):
        w, _g = make_world()
        oh.configure(w)
        self.assertEqual(w['official_hypothesis_conventions'],
                         {'review_cooldown': oh.REVIEW_COOLDOWN})
        w['official_hypothesis_conventions']['review_cooldown'] = \
            oh.REVIEW_COOLDOWN + 1
        oh.configure(w)
        self.assertEqual(
            w['official_hypothesis_conventions']['review_cooldown'],
            oh.REVIEW_COOLDOWN + 1)

    def test_absent_state_reads_constant_and_season_end_seeds(self):
        w, g = make_world()
        self.assertNotIn('official_hypothesis_conventions', w)
        self.assertEqual(oh.params(w),
                         {'review_cooldown': oh.REVIEW_COOLDOWN})
        api = FixedApi()
        adopt(w, g, api)
        oh.season_end(w, fake_rng, FakeLog(), api)
        self.assertEqual(w['official_hypothesis_conventions'],
                         {'review_cooldown': oh.REVIEW_COOLDOWN})

    def test_history_records_value_and_changes(self):
        w, _g = make_world()
        oh.configure(w)
        qp.record(w)
        self.assertEqual(
            qp.history(w, 'official_hypothesis_conventions'),
            [(w['period'] + 1,
              {'review_cooldown': oh.REVIEW_COOLDOWN})])
        w['official_hypothesis_conventions']['review_cooldown'] = \
            oh.REVIEW_COOLDOWN + 1
        w.update(period=w['period'] + 1)
        qp.record(w)
        self.assertEqual(
            qp.changes(w, 'official_hypothesis_conventions'),
            [(w['period'] + 1,
              {'review_cooldown': oh.REVIEW_COOLDOWN},
              {'review_cooldown': oh.REVIEW_COOLDOWN + 1})])

    def test_not_recorded_when_not_enabled(self):
        w = e.init(42, 44)
        oh.configure(w)
        self.assertNotIn('official_hypothesis_conventions', w)
        qp.record(w)
        self.assertEqual(
            qp.history(w, 'official_hypothesis_conventions'), [])
        w, _g = make_world(learning_on=False)
        oh.configure(w)
        self.assertNotIn('official_hypothesis_conventions', w)
        qp.record(w)
        self.assertEqual(
            qp.history(w, 'official_hypothesis_conventions'), [])

    def test_state_value_governs_review_interval(self):
        # With the interval in the state set to one season, a
        # second review motion for the same version is proposed
        # the next season; at the former constant value the same
        # sequence is suppressed (test_official_hypothesis
        # ReviewTrigger).
        w, g = make_world()
        oh.configure(w)
        w['official_hypothesis_conventions']['review_cooldown'] = 1
        api = FixedApi()
        adopt(w, g, api)
        for i, k in enumerate(g['members']):
            add_row(w, k, w['period'], 1.0, 1.0, f'rep-{i}')
        oh.season_end(w, fake_rng, FakeLog(), api)
        self.assertEqual(len(reviews(g)), 1)
        g['motions'][-1]['status'] = 'rejected'
        w['period'] += 1
        for i, k in enumerate(g['members']):
            add_row(w, k, w['period'], 1.0, 1.0, f'rep2-{i}')
        oh.season_end(w, fake_rng, FakeLog(), api)
        self.assertEqual(len(reviews(g)), 2)


if __name__ == '__main__':
    unittest.main()
