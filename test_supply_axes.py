"""Regression tests for the Q7 observation axes (tools/supply_axes.py),
one per finding 126-133 of the 2026-12-21 large review.

The journal reader and the run loader are replaced with fakes, so
each test states its events and its final world directly.
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent / 'tools'))

import n9a_axes  # noqa: E402
import supply_axes  # noqa: E402

WORK = supply_axes.SUPPLY_REASONS[0]


def pay(period, payee, cents):
    return {'kind': 'payment', 'period': period, 'payee': payee,
            'cents': cents, 'reason': WORK}


def act(period, actor, hours):
    return {'kind': 'activity', 'period': period, 'actor': actor,
            'activity': 'work', 'hours': hours, 'successes': 0}


def world(actors, period=250, **extra):
    w = {'actors': {k: {} for k in actors},
         'neighbors': {k: [] for k in actors},
         'period': period}
    w.update(extra)
    return w


class SupplyAxes(unittest.TestCase):
    def compute(self, w, events, journal_file=True):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        if journal_file:
            (root / 'events.sqlite').write_bytes(b'fake')

        def fake_iter(_root, kinds):
            return iter([e for e in events if e['kind'] in kinds])

        import run as run_module
        with mock.patch.object(n9a_axes, '_iter_events', fake_iter), \
                mock.patch.object(run_module, 'load',
                                  return_value=(w, None)):
            return supply_axes.compute_axes(root)

    # 126 + 127: an empty block stays in the series, and turnover
    # compares against that empty block, not the last paid block.
    def test_empty_block_kept_and_turnover_uses_it(self):
        w = world(['a', 'b'])
        events = [pay(1, 'a', 100), pay(201, 'a', 100)]
        axes = self.compute(w, events)
        s1 = axes['S1_supply_distribution']
        self.assertEqual(sorted(s1['blocks']), ['0', '1', '2'])
        self.assertEqual(s1['blocks']['1']['total_cents'], 0)
        self.assertEqual(s1['blocks']['1']['recipients'], 0)
        s3 = axes['S3_turnover']
        self.assertEqual(sorted(s3), ['0', '1', '2'])
        self.assertEqual(s3['1']['recipients'], 0)
        # Same recipient in blocks 0 and 2, but block 1 was empty:
        # the overlap with the immediately preceding block is 0.
        self.assertEqual(s3['2']['jaccard_with_previous'], 0.0)
        self.assertIsNone(s3['0']['jaccard_with_previous'])

    # 132: block 0 is periods 1-100, so period 100 is in block 0
    # and period 101 opens block 1.
    def test_block_boundary_starts_at_period_1(self):
        w = world(['a'], period=101)
        events = [pay(100, 'a', 100), pay(101, 'a', 200)]
        axes = self.compute(w, events)
        blocks = axes['S1_supply_distribution']['blocks']
        self.assertEqual(blocks['0']['total_cents'], 100)
        self.assertEqual(blocks['1']['total_cents'], 200)
        self.assertEqual(supply_axes._block_of(1), 0)
        self.assertEqual(supply_axes._block_of(100), 0)
        self.assertEqual(supply_axes._block_of(101), 1)

    # 131: no journal -> S1 and S4 are None, not zero rows.
    def test_missing_journal_is_not_a_zero(self):
        w = world(['a'])
        axes = self.compute(w, [], journal_file=False)
        self.assertIsNone(axes['S1_supply_distribution'])
        self.assertIsNone(axes['S4_non_fiscal_subtotal'])
        self.assertIsNone(axes['S3_turnover'])
        # A journal file that yields no events is the same case.
        axes = self.compute(w, [], journal_file=True)
        self.assertIsNone(axes['S1_supply_distribution'])
        self.assertIsNone(axes['S4_non_fiscal_subtotal'])

    def _correlation_world(self):
        # d has the largest receipt but no recorded need / creative
        # value; e has both recorded as exactly 0.
        actors = ['a', 'b', 'c', 'd', 'e']
        w = world(actors, supply_principle='activity',
                  supply_need_total={'a': 3, 'b': 2, 'c': 1, 'e': 0},
                  supply_creative_total={'a': 3, 'b': 2, 'c': 1, 'e': 0})
        events = [pay(1, 'a', 30), pay(1, 'b', 20), pay(1, 'c', 10),
                  pay(1, 'd', 999),
                  act(1, 'a', 3), act(1, 'b', 2), act(1, 'c', 1),
                  act(1, 'd', 9), act(1, 'e', 0)]
        return w, events

    # 128 + 129: every correlation uses the same population, made
    # of actors with a recorded value for every variable; d (missing
    # record) is excluded rather than filled with 0, e (recorded 0)
    # is included.
    def test_correlations_share_one_population_and_missing_is_not_zero(self):
        w, events = self._correlation_world()
        s2 = self.compute(w, events)['S2_principle_correlation']
        self.assertEqual(s2['population_size'], 4)
        self.assertEqual(s2['recorded_counts']['need'], 4)
        # Over a,b,c,e receipts and need are perfectly aligned; with
        # d filled in as need=0 the correlation would drop below 1.
        self.assertEqual(s2['correlations']['need'], 1.0)
        self.assertEqual(s2['correlations']['activity'], 1.0)
        self.assertEqual(s2['correlations']['creative'], 1.0)

    # 130: a tie for highest is not 'highest'; the margin is shown.
    def test_tied_highest_is_not_highest(self):
        w, events = self._correlation_world()
        check = self.compute(w, events)['S2_principle_correlation'][
            'manipulation_check']
        self.assertFalse(check['own_is_highest'])
        self.assertTrue(check['own_tied_highest'])
        self.assertEqual(check['margin_to_best_other'], 0.0)

    def test_strictly_highest(self):
        w, events = self._correlation_world()
        w['supply_need_total'] = {'a': 1, 'b': 2, 'c': 3, 'e': 4}
        w['supply_creative_total'] = {'a': 1, 'b': 2, 'c': 3, 'e': 4}
        check = self.compute(w, events)['S2_principle_correlation'][
            'manipulation_check']
        self.assertTrue(check['own_is_highest'])
        self.assertFalse(check['own_tied_highest'])
        self.assertEqual(check['margin_to_best_other'], 2.0)

    # 133: per-block universes follow entry and death / departure,
    # not the final world's actor set.
    def test_per_block_universe_follows_entry_and_exit(self):
        w = world(['early', 'late'])
        events = [pay(1, 'gone', 50),
                  {'kind': 'death', 'period': 50, 'actor': 'gone'},
                  {'kind': 'adult_entry', 'period': 201, 'actor': 'late'},
                  pay(201, 'late', 70)]
        axes = self.compute(w, events)
        blocks = axes['S1_supply_distribution']['blocks']
        # Block 0: early + gone (late has not entered yet).
        self.assertEqual(blocks['0']['universe'], 2)
        # Block 1: early only.
        self.assertEqual(blocks['1']['universe'], 1)
        # Block 2: early + late (gone is no longer present).
        self.assertEqual(blocks['2']['universe'], 2)
        # Whole run: all three actors.
        self.assertEqual(axes['S1_supply_distribution']['universe'], 3)

    # S5 companion to 126: empty blocks are reported too.
    def test_real_economy_empty_block_kept(self):
        w = world(['a'])
        events = [pay(1, 'a', 10),
                  {'kind': 'regional_real_economy', 'period': 1,
                   'unmet': 5, 'consumed': 5},
                  {'kind': 'regional_real_economy', 'period': 201,
                   'unmet': 0, 'consumed': 10}]
        s5 = self.compute(w, events)['S5_real_economy_fulfilment']
        self.assertEqual(sorted(s5), ['0', '1', '2'])
        self.assertEqual(s5['1']['unmet'], 0)
        self.assertIsNone(s5['1']['unmet_ratio'])


if __name__ == '__main__':
    unittest.main()
