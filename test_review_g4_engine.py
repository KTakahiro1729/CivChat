"""New-review group 4, core-engine fixes: A-03, A-04, A-08, A-13.

A-09 and A-10 live in community.py and are left for the unit that is
already changing that file; A-14 (giant functions in engine.py) is a
readability matter with no numeric claim and is not refactored here.
"""
import random
import unittest
from unittest import mock

import engine as e
import legacy_v4
import lifecourse as lc
import warmup


def fake_rng(w, key):
    return random.Random(f"{w['seed']}:{key}")


class FakeLog:
    def __call__(self, w, kind, **kw):
        return {'kind': kind, **kw}


class StubApi:
    def live(self, a):
        return a.get('alive', True)

    def pay(self, w, a, b, n, reason):
        if w['money'][a] < n:
            return False
        w['money'][a] -= n
        w['money'][b] = w['money'].get(b, 0) + n
        return True


class OccupationChangeIndustry(unittest.TestCase):
    """A-03: industry follows the new occupation."""

    def test_industry_reclassified_on_change(self):
        actors = {
            '01': {'age': 30, 'alive': True, 'location': 'L1',
                   'occupation': '炭鉱夫', 'industry': 'fuel'},
            '02': {'age': 40, 'alive': True, 'location': 'L1',
                   'occupation': '農民', 'industry': 'food'},
            # Holders who do not themselves change (too young / cannot
            # pay), so both occupations stay on offer all sweep.
            '03': {'age': 18, 'alive': True, 'location': 'L1',
                   'occupation': '炭鉱夫', 'industry': 'fuel'},
            '04': {'age': 50, 'alive': True, 'location': 'L1',
                   'occupation': '農民', 'industry': 'food'},
        }
        w = {'seed': 5, 'period': 3, 'actors': actors,
             'money': {'01': 10000, '02': 10000, '03': 10000, '04': 100,
                       'BACKGROUND': 0}}
        lc.configure(w, True, occupation_annual_prob=1.0)
        out = lc.occupation_sweep(w, fake_rng, FakeLog(), StubApi())
        self.assertEqual({row['actor'] for row in out}, {'01', '02'})
        self.assertEqual(actors['01']['occupation'], '農民')
        self.assertEqual(actors['01']['industry'], 'food')
        self.assertEqual(actors['02']['occupation'], '炭鉱夫')
        self.assertEqual(actors['02']['industry'], 'fuel')


class TravelNotDuplicated(unittest.TestCase):
    """A-04: optional_activities 'travel' plus universal_travel must
    not run the travel activity twice for one actor in one period."""

    def test_travel_runs_once(self):
        w = e.init(40001, 60)
        w['universal_travel'] = 1
        w['social_dynamics_version'] = 1
        target = None
        for k, a in w['actors'].items():
            if a['type'] == 'person' and 'travel' not in a['special']:
                a['optional_activities'] = ['travel']
                target = k
                break
        self.assertIsNotNone(target)
        seen = []
        real_activity = e.activity

        def counting_activity(world, k, name):
            if k == target:
                seen.append(name)
            return real_activity(world, k, name)

        with mock.patch.object(e, 'activity', counting_activity):
            e.step(w)
        self.assertEqual(seen.count('travel'), 1, seen)


class WarmupEmergenceOff(unittest.TestCase):
    """A-08: the warm-up copy must not carry emergence_version into
    engine.step, whatever the real world was configured with."""

    def test_emergence_version_dropped_on_copy(self):
        w = e.init(40001, 60)
        w['emergence_version'] = 1
        seen = []

        def fake_step(world, physics=None, novelty=True):
            seen.append(world.get('emergence_version'))
            return physics, True

        with mock.patch.object(e, 'step', fake_step):
            warmup.advance_copy(w, None, 1)
        self.assertEqual(len(seen), 4)
        self.assertEqual(seen, [None] * 4)


class LegacyInitialSkills(unittest.TestCase):
    """A-13: legacy_v4.initial writes the special skill under its
    name (LIB[x][3]), not under the output rate (LIB[x][4])."""

    def test_skill_keys_are_names(self):
        w = legacy_v4.initial(40001)
        for k, a in w['actors'].items():
            for key in a['skills']:
                self.assertIsInstance(key, str, (k, key))
            for name in a['special']:
                self.assertEqual(a['skills'][legacy_v4.LIB[name][3]], .65,
                                 (k, name))


if __name__ == '__main__':
    unittest.main()
