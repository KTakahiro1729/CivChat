"""N-1 category competition tests.

Design (declaration of 2026-12-21, section 1.5): the competition
drive is competition_sweep() inside emotion_evolution, called from
season_end() after the transmission sweep. A category is an M1
label of the bearer's trait row; within one bearer, two labels are
drawn per season with probability competition_rate and tendency
moves from the lower to the higher (at most 0.05), conserving the
bearer's M1 total. The switch --emotion-category-competition is an
experiment variable (plan 3.9 species (i)): with the switch off, or
with the rate at zero, the sweep consumes no RNG and changes
nothing. The rate is a world parameter (species (iv)).
"""
import random
import unittest

import emotion_evolution as ee
import emotions
import engine as e
import stances
import structural_evolution as se


def fake_rng(w, key):
    return random.Random(f"{w['seed']}:{key}")


class FakeLog:
    def __init__(self):
        self.events = []
        self._seq = 0

    def __call__(self, w, kind, **kw):
        self._seq += 1
        ev = {'id': self._seq, 'period': w['period'] + 1, 'kind': kind}
        ev.update(kw)
        self.events.append(ev)
        return ev


class FixedApi:
    def live(self, actor):
        return True

    def amount(self, w, k):
        return 10 ** 9

    def rng(self, w, key):
        return fake_rng(w, key)

    def log(self, *args, **kwargs):
        pass


def make_world(compete=False, **params):
    w = e.init(42, 44)
    w['social_dynamics_version'] = 1
    se.configure(w)
    stances.configure(w, True)
    ee.configure(w, True, category_competition=compete, **params)
    e.begin(w)
    return w


def add_person(w, actor_id, age=30):
    w['actors'][actor_id] = {
        'id': actor_id, 'type': 'person', 'alive': True, 'age': age,
        'location': 'site-a', 'preferences': {}, 'origin': 'descendant',
        'finances': {'cash': 0.0}}
    return w['actors'][actor_id]


def skewed_row(w, actor_id):
    row = ee.ensure_row(w, actor_id, fake_rng)
    labels = list(emotions.ALL)
    for i, label in enumerate(labels):
        row['m1'][label] = round(0.05 + 0.05 * i, 6)
    return row


class SwitchOff(unittest.TestCase):
    def test_no_key_no_change_no_rng(self):
        w = make_world(compete=False, competition_rate=1.0)
        add_person(w, 'a1')
        row = skewed_row(w, 'a1')
        before = dict(row['m1'])
        self.assertFalse(ee.category_competition_enabled(w))
        self.assertNotIn('emotion_category_competition', w)
        moved = ee.competition_sweep(w, fake_rng, FakeLog(), FixedApi())
        self.assertEqual(moved, [])
        self.assertEqual(row['m1'], before)

    def test_zero_rate_changes_nothing(self):
        w = make_world(compete=True, competition_rate=0.0)
        add_person(w, 'a1')
        row = skewed_row(w, 'a1')
        before = dict(row['m1'])
        self.assertTrue(ee.category_competition_enabled(w))
        moved = ee.competition_sweep(w, fake_rng, FakeLog(), FixedApi())
        self.assertEqual(moved, [])
        self.assertEqual(row['m1'], before)
        self.assertEqual(
            w['emotion_evolution']['stats'].get('competitions', 0), 0)


class Competition(unittest.TestCase):
    def test_transfer_conserves_total_and_moves_low_to_high(self):
        w = make_world(compete=True, competition_rate=1.0)
        add_person(w, 'a1')
        row = skewed_row(w, 'a1')
        before = dict(row['m1'])
        total_before = sum(before.values())
        moved = ee.competition_sweep(w, fake_rng, FakeLog(), FixedApi())
        self.assertEqual(len(moved), 1)
        entry = moved[0]
        self.assertGreater(before[entry['winner']], before[entry['loser']])
        self.assertAlmostEqual(row['m1'][entry['winner']],
                               before[entry['winner']] + entry['step'],
                               places=6)
        self.assertAlmostEqual(row['m1'][entry['loser']],
                               before[entry['loser']] - entry['step'],
                               places=6)
        self.assertGreater(entry['step'], 0.0)
        self.assertLessEqual(entry['step'], 0.05)
        self.assertAlmostEqual(sum(row['m1'].values()), total_before,
                               places=5)
        self.assertEqual(set(row['m1']), set(before))
        self.assertEqual(
            w['emotion_evolution']['stats']['competitions'], 1)

    def test_deterministic_same_world_same_result(self):
        results = []
        for _ in range(2):
            w = make_world(compete=True, competition_rate=1.0)
            add_person(w, 'a1')
            row = skewed_row(w, 'a1')
            ee.competition_sweep(w, fake_rng, FakeLog(), FixedApi())
            results.append(dict(row['m1']))
        self.assertEqual(results[0], results[1])

    def test_no_row_created_and_minors_and_dead_skipped(self):
        w = make_world(compete=True, competition_rate=1.0)
        add_person(w, 'norow')
        add_person(w, 'kid', age=10)
        skewed_row(w, 'kid')
        add_person(w, 'dead')
        skewed_row(w, 'dead')
        w['actors']['dead']['alive'] = False
        moved = ee.competition_sweep(w, fake_rng, FakeLog(), FixedApi())
        self.assertEqual(moved, [])
        self.assertNotIn('norow', w['emotion_evolution']['traits'])

    def test_season_end_runs_competition(self):
        w = make_world(compete=True, competition_rate=1.0)
        add_person(w, 'a1')
        skewed_row(w, 'a1')
        out = ee.season_end(w, fake_rng, FakeLog(), FixedApi())
        self.assertEqual(out['competitions'], 1)
        self.assertEqual(
            w['emotion_evolution']['stats']['divergence'][-1]['period'],
            w['period'] + 1)

    def test_configure_off_removes_switch(self):
        w = make_world(compete=True, competition_rate=1.0)
        self.assertIn('emotion_category_competition', w)
        ee.configure(w, False)
        self.assertNotIn('emotion_category_competition', w)
        self.assertFalse(ee.enabled(w))


if __name__ == '__main__':
    unittest.main()
