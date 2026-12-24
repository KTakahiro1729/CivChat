"""Regression tests for the innovation success-counting and diffusion
repairs (large-review package 6, E1-E4):

- E1: a passed skill check whose implementation produces nothing (no
  goods/peers for a loan, a failed aid transfer, ...) is not a success.
- E2: diffusion requires a verified success, so the unrealized cases
  above never spread to other actors.
- E3: the 24-per-period practice window rotates by period, so members
  past the first 24 also practice.
- E4: diffusion candidates are evaluated in a hash order, not actor-ID
  order, so the first 12 evaluated are not the 12 smallest IDs.
"""
import unittest

import innovation_runtime as ir


class Rng:
    """Deterministic stub: every draw returns the same value."""

    def __init__(self, value=0.0):
        self.value = value

    def random(self):
        return self.value

    def choice(self, seq):
        return seq[0]


class Api:
    BG = 'background'
    LIB = {}

    def __init__(self, rng):
        self._rng = rng
        self.logs = []

    def rng(self, w, key):
        return self._rng

    def live(self, a):
        return a.get('alive', True)

    def clamp(self, x, lo=0.0, hi=1.0):
        return max(lo, min(hi, x))

    def pay(self, w, j, bg, cents, label):
        if w['money'][j] < cents:
            return False
        w['money'][j] -= cents
        return True

    def log(self, w, kind, **kw):
        self.logs.append((kind, kw))

    def make(self, w, j, kind, name, units, price):
        oid = f'obj{len(w["objects"])}'
        w['objects'][oid] = dict(owner=j, kind=kind, topic=name,
                                 units=units, price=price)
        w['actors'][j]['known_objects'].append(oid)
        return oid

    def sell(self, *args, **kwargs):
        return False

    def relation(self, w, a, b):
        return w['ties'].setdefault(a + ':' + b,
                                    dict(trust=.9, affinity=.5))


def actor():
    return dict(type='adult', location='L', alive=True, hours=100,
                preferences={'work': .5}, skills={}, known_objects=[],
                knowledge=[], habits={}, mood=.5)


def world(ids, period=0):
    return dict(period=period, actors={i: actor() for i in ids},
                money={i: 1000 for i in ids},
                neighbors={i: [] for i in ids}, objects={}, ties={})


REC = dict(id='inno1', actor='m0', name='thing')


class SuccessCounting(unittest.TestCase):
    def run_one(self, w, state, spec, rng_value=0.0):
        api = Api(Rng(rng_value))
        ir.run(w, None, REC, state, api, None, spec)
        return api

    def test_loan_without_goods_is_not_a_success(self):
        w = world(['m0'])
        state = {}
        self.run_one(w, state, dict(mode='loan', activity='work',
                                    hours=1, cents=0))
        self.assertEqual(state['attempts'], 1)
        self.assertEqual(state.get('successes', 0), 0)
        self.assertEqual(state['unrealized'], 1)
        self.assertEqual(state.get('failures', 0), 0)
        self.assertNotIn('thing', w['actors']['m0']['knowledge'])
        self.assertNotIn('last_success', state)

    def test_failed_aid_transfer_is_not_a_success(self):
        w = world(['m0', 'p0'])
        w['neighbors']['m0'] = ['p0']
        w['money']['m0'] = 0  # nothing to transfer: pay() cannot succeed
        state = {}
        self.run_one(w, state, dict(mode='aid', activity='work', hours=1,
                                    cents=0, transfer=50))
        self.assertEqual(state.get('successes', 0), 0)
        self.assertEqual(state['unrealized'], 1)
        self.assertNotIn('transferred', state)

    def test_implemented_practice_is_a_success(self):
        w = world(['m0'])
        state = {}
        self.run_one(w, state, dict(mode='habit', activity='work',
                                    hours=1, cents=0))
        self.assertEqual(state['successes'], 1)
        self.assertNotIn('unrealized', state)
        self.assertIn('thing', w['actors']['m0']['knowledge'])
        self.assertEqual(state['last_success'], 1)

    def test_attempt_event_uses_implemented_definition(self):
        # Review 38/154: the event's success flag is the implemented
        # outcome, not the raw skill check.
        w = world(['m0'])
        state = {}
        api = self.run_one(w, state, dict(mode='loan', activity='work',
                                          hours=1, cents=0))
        attempts = [kw for kind, kw in api.logs
                    if kind == 'innovation_attempt']
        self.assertEqual(attempts, [{'actor': 'm0', 'innovation': 'inno1',
                                     'success': False}])
        w = world(['m0'])
        state = {}
        api = self.run_one(w, state, dict(mode='habit', activity='work',
                                          hours=1, cents=0))
        attempts = [kw for kind, kw in api.logs
                    if kind == 'innovation_attempt']
        self.assertEqual(attempts[0]['success'], True)

    def test_breakdown_is_exhaustive(self):
        # Review 39: successes + failures + unrealized == attempts,
        # including an already-owned tool (review 40/162).
        w = world(['m0'])
        state = {}
        spec = dict(mode='tool', activity='work', hours=1, cents=0)
        self.run_one(w, state, spec)
        self.assertEqual(state['successes'], 1)
        self.run_one(w, state, spec)
        self.assertEqual(state['attempts'], 2)
        self.assertEqual(state['successes'], 1)
        self.assertEqual(state['unrealized'], 1)
        self.assertEqual(state['attempts'],
                         state.get('successes', 0)
                         + state.get('failures', 0)
                         + state.get('unrealized', 0))

    def test_unrealized_innovation_does_not_diffuse(self):
        w = world(['m0', 'x1'])
        w['neighbors']['m0'] = ['x1']
        w['ties']['x1:m0'] = dict(trust=.9, affinity=.5)
        state = {}
        spec = dict(mode='loan', activity='work', hours=1, cents=0)
        self.run_one(w, state, spec)
        w['period'] = 1
        self.run_one(w, state, spec)
        self.assertEqual(state.get('successes', 0), 0)
        self.assertNotIn('x1', state['members'])
        self.assertEqual(state.get('joins', 0), 0)


class PracticeRotation(unittest.TestCase):
    def test_window_rotates_by_period(self):
        ids = [f'm{i:02d}' for i in range(30)]
        w = world(ids)
        state = {'members': list(ids)}
        spec = dict(mode='habit', activity='work', hours=1, cents=0)
        api = Api(Rng(0.0))
        ir.run(w, None, dict(REC, actor=ids[0]), state, api, None, spec)
        practiced_first = {i for i in ids if w['actors'][i]['hours'] == 99}
        self.assertEqual(practiced_first, set(ids[:24]))
        w['period'] = 1
        ir.run(w, None, dict(REC, actor=ids[0]), state, api, None, spec)
        # Members 24..29 sat out period 0 but practice in period 1.
        for i in ids[24:]:
            self.assertEqual(w['actors'][i]['hours'], 99, i)
        # Members 18..23 practiced in period 0 only.
        for i in ids[18:24]:
            self.assertEqual(w['actors'][i]['hours'], 99, i)
        # Members 0..17 practiced in both periods.
        for i in ids[:18]:
            self.assertEqual(w['actors'][i]['hours'], 98, i)


class DiffusionOrder(unittest.TestCase):
    def test_candidates_not_evaluated_in_id_order(self):
        cand = [f'c{i:02d}' for i in range(20)]
        w = world(['m0'] + cand)
        w['neighbors']['m0'] = list(cand)
        for c in cand:
            w['ties'][c + ':m0'] = dict(trust=.9, affinity=.5)
        state = {'members': ['m0'], 'successes': 1}
        api = Api(Rng(0.0))
        ir.run(w, None, REC, state, api, None,
               dict(mode='habit', activity='work', hours=1, cents=0))
        joined = [j for j in state['members'] if j != 'm0']
        self.assertEqual(len(joined), 12)
        self.assertNotEqual(set(joined), set(sorted(cand)[:12]))


if __name__ == '__main__':
    unittest.main()
