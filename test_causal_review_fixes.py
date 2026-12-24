"""Regression tests for the causal pool / composite-effect repairs
(large review 207-216):

- 207: dependency reads reach actor-scoped state.
- 208: a missing dependency read is counted separately
  (dependency_blocked), not read as an ordinary unmet condition.
- 209: reading a state condition does not create state.
- 210: pool stock is not lent as the holder's personal asset.
- 211: pool stock cannot be re-contributed to its own pool.
- 212: pool stock stays reachable after its owner changes.
- 213: pool distribution requires membership when members are known.
- 214: required_effects must each produce something for success.
- 215: an atomic rule rolls back when the attempt fails.
- 216: an opposing weaker claim lowers the held belief's confidence.
"""
import unittest

import causal_rules as cr
import engine as e
from test_econ_vocab import VocabTestCase, spec_with


class DependencyStateTests(unittest.TestCase):
    def test_actor_scoped_dependency_state_is_read(self):
        w = {'actors': {'a': {}}, 'period': 0, 'innovations': [
            {'id': 'p:a', 'status': 'implemented',
             'state': {'values': {}, 'actor_values': {'a': {'score': 7}}}}]}
        self.assertEqual(
            cr.read(w, {'id': 'x', 'actor': 'a'}, {}, {}, e, 'a',
                    'dependency:p:a:score'), 7)

    def test_state_read_does_not_create_state(self):
        state = {}
        fields = {'score': {'initial': 3, 'min': 0, 'max': 10,
                            'scope': 'rule'},
                  'mine': {'initial': 1, 'min': 0, 'max': 10,
                           'scope': 'actor'}}
        w = {'actors': {'a': {}}, 'period': 0, 'innovations': []}
        self.assertEqual(cr.read(w, {'id': 'x', 'actor': 'a'}, state,
                                 fields, e, 'a', 'state:score'), 3)
        self.assertEqual(cr.read(w, {'id': 'x', 'actor': 'a'}, state,
                                 fields, e, 'a', 'state:mine'), 1)
        self.assertEqual(state, {})


class PoolOwnershipTests(VocabTestCase):
    def contribute_object(self, w, state, rec, actor='01', units=2):
        oid = e.make(w, actor, 'equipment', 'fixture', 3, 100)
        ef = {'op': 'pool_contribute',
              'item': {'type': 'object', 'kind': 'equipment',
                       'units': units}}
        self.assertEqual(
            cr.effect(w, rec, state, {}, e, actor, None, ef), units)
        return oid, cr._pool_object(w, rec, 'equipment')

    def test_pool_stock_survives_owner_change(self):
        w = self.make_world()
        state = {}
        rec = self.rec('01')
        _, pool_oid = self.contribute_object(w, state, rec)
        w['objects'][pool_oid]['owner'] = '02'
        self.assertEqual(cr._pool_object(w, rec, 'equipment'), pool_oid)
        ef = {'op': 'pool_distribute',
              'item': {'type': 'object', 'kind': 'equipment', 'units': 1}}
        self.assertEqual(cr.effect(w, rec, state, {}, e, '01', None, ef), 1)

    def test_pool_stock_is_not_recontributed(self):
        w = self.make_world()
        state = {}
        rec = self.rec('01')
        _, pool_oid = self.contribute_object(w, state, rec)
        before = state['pool']['objects']['equipment']
        # The originator's only equipment-kind holding is now the
        # pool stock itself; contributing must fail, not recycle it.
        for oid in [i for i in w['actors']['01']['known_objects']
                    if w['objects'][i]['kind'] == 'equipment'
                    and oid_is_personal(w, i)]:
            w['objects'][oid]['units'] = 0
        ef = {'op': 'pool_contribute',
              'item': {'type': 'object', 'kind': 'equipment', 'units': 1}}
        self.assertEqual(cr.effect(w, rec, state, {}, e, '01', None, ef), 0)
        self.assertEqual(state['pool']['objects']['equipment'], before)
        self.assertEqual(w['objects'][pool_oid]['units'], 2)

    def test_distribution_requires_known_membership(self):
        w = self.make_world()
        state = {'members': ['01']}
        rec = self.rec('01')
        ef = {'op': 'pool_contribute',
              'item': {'type': 'currency', 'cents': 50}}
        cr.effect(w, rec, state, {}, e, '01', None, ef)
        ef = {'op': 'pool_distribute',
              'item': {'type': 'currency', 'cents': 20}}
        self.assertEqual(cr.effect(w, rec, state, {}, e, '02', None, ef), 0)
        self.assertEqual(cr.effect(w, rec, state, {}, e, '01', None, ef), 20)


def oid_is_personal(w, oid):
    return not str(w['objects'][oid].get('topic', '')).startswith('pool:')


class CompositeEffectTests(VocabTestCase):
    def test_opposing_weaker_claim_weakens_belief(self):
        w = self.make_world()
        a = w['actors']['01']
        a.setdefault('life', {'beliefs': {}})['beliefs']['claim'] = dict(
            confidence=0.9, stance=1.0, source='x', origin='r')
        ef = {'op': 'publish_norm', 'claim': 'claim',
              'confidence': 0.4, 'stance': -1.0}
        gained = cr.effect(w, self.rec('01'), {}, {}, e, '01', None, ef)
        self.assertAlmostEqual(gained, 0.4)
        self.assertAlmostEqual(
            a['life']['beliefs']['claim']['confidence'], 0.5)


class RequiredAndAtomicTests(unittest.TestCase):
    def build(self, extra):
        from test_functional_culture import world
        w = world()
        s = {'schema': 2,
             'state': {'score': {'initial': 0, 'min': 0, 'max': 10,
                                 'scope': 'rule'}},
             'rules': [dict(
                 id='r', selector='origin',
                 effects=[dict(op='produce', kind='equipment',
                               topic='tool', units=1, price=1),
                          dict(op='set_state', field='score', value=0)],
                 outcome={'effect': 0, 'minimum': 1}, **extra)]}
        cr.validate(s)
        return w, s

    def run_spec(self, w, s):
        from test_functional_culture import API
        state = {}
        cr.run(w, None, dict(id='9:z', actor='a', period=w['period'] - 1),
               state, API, s)
        return state

    def test_required_effect_failure_blocks_success(self):
        w, s = self.build({'required_effects': [1]})
        state = self.run_spec(w, s)
        self.assertEqual(state.get('successes', 0), 0)
        self.assertEqual(state.get('failures', 0), 1)

    def test_atomic_failure_rolls_back_first_effect(self):
        w, s = self.build({'required_effects': [1], 'atomic': True})
        before = len(w['objects'])
        state = self.run_spec(w, s)
        self.assertEqual(state.get('successes', 0), 0)
        self.assertEqual(len(w['objects']), before)


if __name__ == '__main__':
    unittest.main()
