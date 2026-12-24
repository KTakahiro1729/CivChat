"""P8 (life-course: transitions, occupation path, reputation, cohorts) tests.

Acceptance (plan section 1.6, unit P8): the measured occupation
change rate falls inside the pre-registered band (0.1%-2.0% per
adult-year); reputation inheritance with coefficient 0 is identical
to the present behaviour; the cohort effect vanishes under the
birth-year shuffle control. Flag-off equality is checked via
tools/flag_baseline (new 'lifecourse' configuration).
"""
import random
import unittest
from collections import Counter

import engine as e
import lifecourse as lc


def fake_rng(w, key):
    return random.Random(f"{w['seed']}:{key}")


class FakeLog:
    def __init__(self):
        self.events = []

    def __call__(self, w, kind, **kw):
        ev = {'kind': kind, **kw}
        self.events.append(ev)
        return ev


class StubApi:
    def live(self, a):
        return a.get('alive', True)

    def pay(self, w, a, b, n, reason):
        if w['money'][a] < n:
            return False
        w['money'][a] -= n
        w['money'][b] = w['money'].get(b, 0) + n
        return True


def hand_world(prob=1.0):
    actors = {
        '01': {'age': 30, 'alive': True, 'location': 'L1',
               'occupation': 'miner'},
        '02': {'age': 40, 'alive': True, 'location': 'L1',
               'occupation': 'farmer'},
        '03': {'age': 18, 'alive': True, 'location': 'L1',
               'occupation': 'miner'},
        '04': {'age': 50, 'alive': True, 'location': 'L1',
               'occupation': 'farmer'},
    }
    w = {'seed': 5, 'period': 3, 'actors': actors,
         'money': {'01': 10000, '02': 10000, '03': 10000, '04': 100,
                   'BACKGROUND': 0}}
    lc.configure(w, True, occupation_annual_prob=prob)
    return w


class RecordTransition(unittest.TestCase):
    def test_flag_off_records_nothing(self):
        w = hand_world()
        lc.configure(w, False)
        self.assertFalse(lc.record_transition(w, '01', 'occupation',
                                              'miner', 'farmer', 500))
        self.assertNotIn('transitions', w['actors']['01'])
        self.assertNotIn('lifecourse_stats', w)

    def test_records_with_cost_and_stats(self):
        w = hand_world()
        self.assertTrue(lc.record_transition(w, '01', 'residence',
                                             'L1', 'L2', 300))
        rows = lc.transitions_of(w, '01')
        self.assertEqual(rows, [{'kind': 'residence', 'from': 'L1',
                                 'to': 'L2', 'cost_cents': 300,
                                 'period': 4}])
        self.assertEqual(w['lifecourse_stats']['by_kind'],
                         {'residence': 1})


class OccupationSweep(unittest.TestCase):
    def test_change_pays_cost_and_records(self):
        w = hand_world(prob=1.0)
        log = FakeLog()
        out = lc.occupation_sweep(w, fake_rng, log, StubApi())
        changed = {row['actor'] for row in out}
        # 01 and 02 are eligible and funded; 03 is too young; 04
        # cannot pay the 500-cent cost.
        self.assertEqual(changed, {'01', '02'})
        self.assertEqual(w['actors']['01']['occupation'], 'farmer')
        self.assertEqual(w['actors']['02']['occupation'], 'miner')
        self.assertEqual(w['money']['01'], 9500)
        rows = lc.transitions_of(w, '01', 'occupation')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['cost_cents'], 500)
        self.assertEqual([ev['kind'] for ev in log.events],
                         ['occupation_change', 'occupation_change'])

    def test_industry_and_income_follow_skills_stay(self):
        # A-03: industry is recomputed from the new occupation
        # (sectors.classify). Receipts take the first of four annual
        # steps towards the median receipts of the other people in
        # the new occupation at the same location, read from the
        # snapshot before the sweep: 01 moves 111 -> 139 towards
        # 02's 222, and 02 moves 222 -> 194 towards 01's 111 (03 has
        # no finances and is not a peer). Skills and special
        # activities stay with the person
        # (docs/decisions/occupation-change-income-skills.md).
        actors = {
            '01': {'age': 30, 'alive': True, 'location': 'L1',
                   'occupation': '農民', 'industry': 'food',
                   'finances': {'annual_receipts': 111},
                   'skills': {'work': .5}, 'special': ['learn']},
            '02': {'age': 40, 'alive': True, 'location': 'L1',
                   'occupation': '炭鉱労働者', 'industry': 'fuel',
                   'finances': {'annual_receipts': 222},
                   'skills': {'work': .6}, 'special': ['care']},
            # Too young to change; keeps '農民' present as a target
            # after 01 has already changed away from it.
            '03': {'age': 18, 'alive': True, 'location': 'L1',
                   'occupation': '農民', 'industry': 'food'},
        }
        w = {'seed': 5, 'period': 3, 'actors': actors,
             'money': {'01': 10000, '02': 10000, '03': 0, 'BACKGROUND': 0}}
        lc.configure(w, True, occupation_annual_prob=1.0)
        lc.occupation_sweep(w, fake_rng, FakeLog(), StubApi())
        a, b = actors['01'], actors['02']
        self.assertEqual((a['occupation'], a['industry']),
                         ('炭鉱労働者', 'fuel'))
        self.assertEqual((b['occupation'], b['industry']),
                         ('農民', 'food'))
        self.assertEqual(a['finances']['annual_receipts'], 139)
        self.assertEqual(b['finances']['annual_receipts'], 194)
        self.assertEqual(
            a['occupation_income_adjustment']['years_remaining'], 3)
        self.assertEqual(
            b['occupation_income_adjustment']['years_remaining'], 3)
        self.assertEqual(a['skills'], {'work': .5})
        self.assertEqual(a['special'], ['learn'])

    def test_income_moves_gradually_to_peer_median(self):
        actors = {
            '01': {'age': 30, 'alive': True, 'location': 'L1',
                   'occupation': 'miner',
                   'finances': {'annual_receipts': 100},
                   'skills': {'work': .5}, 'special': ['learn'],
                   'occupation_income_adjustment': {
                       'occupation': 'miner', 'years_remaining': 4,
                       'started_period': 0}},
            '02': {'age': 40, 'alive': True, 'location': 'L1',
                   'occupation': 'miner',
                   'finances': {'annual_receipts': 200}},
            '03': {'age': 40, 'alive': True, 'location': 'L1',
                   'occupation': 'miner',
                   'finances': {'annual_receipts': 300}},
            '04': {'age': 40, 'alive': True, 'location': 'L1',
                   'occupation': 'miner',
                   'finances': {'annual_receipts': 1000}},
            # None of these is a peer: another location, another
            # occupation, an organization, and invalid receipts.
            '05': {'age': 40, 'alive': True, 'location': 'L2',
                   'occupation': 'miner',
                   'finances': {'annual_receipts': 10000}},
            '06': {'age': 40, 'alive': True, 'location': 'L1',
                   'occupation': 'farmer',
                   'finances': {'annual_receipts': 10000}},
            '07': {'type': 'organization', 'alive': True,
                   'location': 'L1', 'occupation': 'miner',
                   'finances': {'annual_receipts': 10000}},
            '08': {'age': 40, 'alive': True, 'location': 'L1',
                   'occupation': 'miner',
                   'finances': {'annual_receipts': float('nan')}},
        }
        w = {'seed': 5, 'period': 3, 'actors': actors,
             'money': {'BACKGROUND': 0}}
        lc.configure(w, True, occupation_annual_prob=0.0)
        log = FakeLog()
        seen = []
        for period in (3, 7, 11, 15):
            w['period'] = period
            lc.occupation_sweep(w, fake_rng, log, StubApi())
            seen.append(actors['01']['finances']['annual_receipts'])
        # Median peer receipts are 300; four equal annual steps.
        self.assertEqual(seen, [150, 200, 250, 300])
        self.assertNotIn('occupation_income_adjustment', actors['01'])
        self.assertEqual(actors['01']['skills'], {'work': .5})
        self.assertEqual(actors['01']['special'], ['learn'])
        adjustments = [ev for ev in log.events
                       if ev['kind'] == 'occupation_income_adjustment']
        self.assertEqual([ev['target_receipts'] for ev in adjustments],
                         [300, 300, 300, 300])
        self.assertEqual([ev['peer_count'] for ev in adjustments],
                         [3, 3, 3, 3])

    def test_income_adjustment_uses_start_of_sweep_snapshot(self):
        actors = {
            '01': {'age': 30, 'alive': True, 'location': 'L1',
                   'occupation': 'miner',
                   'finances': {'annual_receipts': 100},
                   'occupation_income_adjustment': {
                       'occupation': 'miner', 'years_remaining': 1}},
            '02': {'age': 30, 'alive': True, 'location': 'L1',
                   'occupation': 'miner',
                   'finances': {'annual_receipts': 300},
                   'occupation_income_adjustment': {
                       'occupation': 'miner', 'years_remaining': 1}},
            '03': {'age': 40, 'alive': True, 'location': 'L1',
                   'occupation': 'miner',
                   'finances': {'annual_receipts': 200}},
        }
        w = {'seed': 5, 'period': 3, 'actors': actors,
             'money': {'BACKGROUND': 0}}
        lc.configure(w, True, occupation_annual_prob=0.0)
        lc.occupation_sweep(w, fake_rng, FakeLog(), StubApi())
        # From the snapshot, 01's peers are 300 and 200 (median 250)
        # and 02's peers are 100 and 200 (median 150). Processing
        # 01 first must not change 02's target.
        self.assertEqual(actors['01']['finances']['annual_receipts'], 250)
        self.assertEqual(actors['02']['finances']['annual_receipts'], 150)

    def test_income_adjustment_pauses_without_peer_then_resumes(self):
        actors = {
            '01': {'age': 30, 'alive': True, 'location': 'L1',
                   'occupation': 'miner',
                   'finances': {'annual_receipts': 100},
                   'occupation_income_adjustment': {
                       'occupation': 'miner', 'years_remaining': 2}},
        }
        w = {'seed': 5, 'period': 3, 'actors': actors,
             'money': {'BACKGROUND': 0}}
        lc.configure(w, True, occupation_annual_prob=0.0)
        lc.occupation_sweep(w, fake_rng, FakeLog(), StubApi())
        self.assertEqual(actors['01']['finances']['annual_receipts'], 100)
        self.assertEqual(
            actors['01']['occupation_income_adjustment']
            ['years_remaining'], 2)

        actors['02'] = {'age': 40, 'alive': True, 'location': 'L1',
                        'occupation': 'miner',
                        'finances': {'annual_receipts': 300}}
        w['period'] = 7
        lc.occupation_sweep(w, fake_rng, FakeLog(), StubApi())
        self.assertEqual(actors['01']['finances']['annual_receipts'], 200)
        self.assertEqual(
            actors['01']['occupation_income_adjustment']
            ['years_remaining'], 1)

        # An occupation change outside the sweep cancels the old
        # occupation's remaining adjustment.
        actors['01']['occupation'] = 'farmer'
        w['period'] = 11
        lc.occupation_sweep(w, fake_rng, FakeLog(), StubApi())
        self.assertEqual(actors['01']['finances']['annual_receipts'], 200)
        self.assertNotIn('occupation_income_adjustment', actors['01'])

    def test_income_adjust_years_must_be_positive_int(self):
        w = hand_world()
        for years in (0, -1, 1.5, True):
            with self.assertRaises(ValueError):
                lc.configure(
                    w, True, occupation_income_adjust_years=years)

    def test_only_at_year_boundary(self):
        w = hand_world(prob=1.0)
        w['period'] = 4  # next period 5 is not a year boundary
        self.assertEqual(lc.occupation_sweep(w, fake_rng, FakeLog(),
                                             StubApi()), [])


class OccupationRateAcceptance(unittest.TestCase):
    def test_rate_inside_preregistered_band(self):
        # Aggregated over several seeds: a single small world is too
        # noisy for a 1%-per-year path (the declaration's measurement
        # is the harness aggregate, not one run).
        total_changes = 0
        total_adult_years = 0.0
        for seed in (42, 7, 101, 2024, 555, 9001, 13, 777):
            w = e.init(seed, 44)
            lc.configure(w, True)
            e.begin(w)
            for _season in range(12):
                e.step(w)
                adults = sum(1 for a in w['actors'].values()
                             if e.live(a) and a.get('age', 0) >= 18)
                total_adult_years += adults / 4
            total_changes += sum(w.get('lifecourse_stats', {})
                                 .get('occupation_changes', {}).values())
        rate = total_changes / total_adult_years
        self.assertGreaterEqual(rate, 0.001)
        self.assertLessEqual(rate, 0.02)


class Reputation(unittest.TestCase):
    def _world(self, coef):
        w = {'seed': 5, 'period': 0,
             'actors': {'P': {}, 'C': {}, 'O': {}}}
        lc.configure(w, True, reputation_inherit_coef=coef)
        return w

    def test_note_and_prior(self):
        w = self._world(0.0)
        lc.note_reputation(w, 'O', 'P', 0.8)
        lc.note_reputation(w, 'O', 'P', 0.6)
        self.assertAlmostEqual(lc.reputation_prior(w, 'O', 'P'), 0.7)
        self.assertIsNone(lc.reputation_prior(w, 'O', 'C'))

    def test_coef_zero_creates_nothing(self):
        w = self._world(0.0)
        lc.note_reputation(w, 'O', 'P', 0.9)
        self.assertEqual(lc.inherit_reputation(w, 'C', ['P']), 0)
        self.assertNotIn('C', w['reputation']['O'])

    def test_inheritance_blends_and_washes_out(self):
        w = self._world(0.5)
        for _ in range(4):
            lc.note_reputation(w, 'O', 'P', 0.8)
        self.assertEqual(lc.inherit_reputation(w, 'C', ['P']), 1)
        row = w['reputation']['O']['C']
        self.assertEqual(row['prior_weight'], 2.0)  # 0.5 x 4 evidence
        self.assertAlmostEqual(lc.reputation_prior(w, 'O', 'C'), 0.8)
        # The child's own evidence washes the prior out.
        for _ in range(6):
            lc.note_reputation(w, 'O', 'C', 0.0)
        blended = lc.reputation_prior(w, 'O', 'C')
        self.assertAlmostEqual(blended, (0.8 * 2.0) / (2.0 + 6.0))
        self.assertLess(blended, 0.3)


class Cohorts(unittest.TestCase):
    def setUp(self):
        self.sharing = {
            'A': Counter({'e1': 1, 'e2': 1, 'e3': 1}),
            'B': Counter({'e1': 1, 'e2': 1, 'e3': 1}),
            'C': Counter({'e4': 1, 'e5': 1, 'e6': 1}),
            'D': Counter({'e4': 1, 'e5': 1, 'e6': 1}),
        }
        self.years = {'A': 2000, 'B': 2000, 'C': 2001, 'D': 2001}

    def test_cohorts_from_shared_recall(self):
        self.assertEqual(lc.cohorts(self.sharing, threshold=2),
                         [['A', 'B'], ['C', 'D']])

    def test_effect_vanishes_under_shuffle(self):
        effect = lc.cohort_effect(self.years, self.sharing)
        self.assertEqual(effect, 3.0)
        shuffled = {'A': 2001, 'B': 2000, 'C': 2000, 'D': 2001}
        shuffled_effect = lc.cohort_effect(shuffled, self.sharing)
        self.assertLess(shuffled_effect, effect)
        self.assertLessEqual(shuffled_effect, 0.0)


if __name__ == '__main__':
    unittest.main()
