"""P6a (ADOPT_STANCE instrument) tests.

Acceptance (plan section 1.6, unit P6a): the instrument exists and
the (a') five points are reflected as shapes -- a stance motion can
be proposed and voted, adoption appends version 1, a repeal appends
version 2; with the flag off the 'stance' field cannot be proposed
at all. Flag-off trajectory equality is checked separately via
tools/flag_baseline (new 'stances' configuration).
"""
import unittest

import engine as e
import governance as gov
import institutions as inst
import stances
import structural_evolution as se


class StubRng:
    def __init__(self, value):
        self.value = value

    def random(self):
        return self.value


class StubApi:
    """All members draw 0.0: every motion with a positive score passes."""

    def __init__(self):
        self.keys = []

    def live(self, actor):
        return True

    def amount(self, w, k):
        return 10 ** 9

    def rng(self, w, key):
        self.keys.append(key)
        return StubRng(0.0)

    def log(self, *args, **kwargs):
        pass


def make_world(stances_on=True):
    w = e.init(42, 44)
    w['social_dynamics_version'] = 1
    se.configure(w)
    if stances_on:
        stances.configure(w, True)
    e.begin(w)
    inst.found(w, '01', 'a', dict(op='organize', kind='mutual_aid',
                                  dues_cents=10), e.log)
    g = w['institutions']['a']
    g['members'] = ['01', '02', '03', '04']
    g['history'] = [dict(period=1, contributors=4, transfers=0,
                         distributed=0, balance=0)]
    w['period'] = 50
    return w, g


ADOPT = dict(action='adopt', type='hypothesis',
             content={'hypothesis': 'rain-follows-river-rise'})
REPEAL = dict(action='repeal', type='hypothesis')


class StancesInstrument(unittest.TestCase):
    def test_flag_off_cannot_propose(self):
        w, g = make_world(stances_on=False)
        api = StubApi()
        self.assertFalse(gov.propose(w, api, '01', 'a', 'stance', ADOPT,
                                     'ordinary'))
        self.assertNotIn('stances', g)

    def test_adopt_then_repeal_version_chain(self):
        w, g = make_world()
        api = StubApi()
        self.assertTrue(gov.propose(w, api, '01', 'a', 'stance', ADOPT,
                                    'ordinary:test'))
        w['period'] += 1  # motions are voted in the following round
        gov.vote(w, api, 'a', g)
        self.assertEqual(g['motions'][0]['status'], 'passed')
        current = stances.current_stance(w, g, 'hypothesis')
        self.assertIsNotNone(current)
        self.assertEqual(current['content'],
                         {'hypothesis': 'rain-follows-river-rise'})
        self.assertEqual(current['scope'], {'kind': 'members'})
        self.assertEqual(current['version'], 1)
        chain = g['stances']['hypothesis']['versions']
        self.assertEqual(len(chain), 1)
        self.assertEqual(chain[0]['procedure'], {'vote_threshold': 0.5})
        # Repeal appends version 2; the chain is never rewritten.
        self.assertTrue(gov.propose(w, api, '02', 'a', 'stance', REPEAL,
                                    'ordinary:test'))
        w['period'] += 1
        gov.vote(w, api, 'a', g)
        self.assertIsNone(stances.current_stance(w, g, 'hypothesis'))
        chain = g['stances']['hypothesis']['versions']
        self.assertEqual([r['version'] for r in chain], [1, 2])
        self.assertEqual(chain[1]['action'], 'repeal')

    def test_invalid_values_rejected(self):
        w, g = make_world()
        api = StubApi()
        for bad in (dict(action='adopt', type='unknown-type',
                         content={'hypothesis': 'x'}),
                    dict(action='adopt', type='hypothesis', content={}),
                    dict(action='adopt', type='hypothesis',
                         content={'hypothesis': 'x'},
                         scope={'kind': 'everyone'}),
                    dict(action='freeze', type='hypothesis',
                         content={'hypothesis': 'x'}),
                    'not-a-dict'):
            self.assertFalse(gov.propose(w, api, '01', 'a', 'stance', bad,
                                         'ordinary'), bad)
        self.assertEqual(g.get('motions', []), [])

    def test_registry_and_type_attributes(self):
        # (a')-1: a new content type registers without touching
        # governance. (a')-4: the trigger belongs to the type.
        stances.register_type('test-tool', review_trigger=None,
                              validate=lambda c: isinstance(c, dict))
        try:
            spec = stances.CONTENT_TYPES['test-tool']
            self.assertIsNone(spec['review_trigger'])
            self.assertEqual(
                stances.CONTENT_TYPES['hypothesis']['review_trigger'],
                'prediction_error')
            w, g = make_world()
            api = StubApi()
            self.assertTrue(gov.propose(
                w, api, '01', 'a', 'stance',
                dict(action='adopt', type='test-tool', content={}),
                'ordinary:test'))
        finally:
            del stances.CONTENT_TYPES['test-tool']

    def test_stance_does_not_touch_governance_settings(self):
        w, g = make_world()
        api = StubApi()
        before = dict(gov.settings(g))
        gov.propose(w, api, '01', 'a', 'stance', ADOPT, 'ordinary:test')
        w['period'] += 1
        gov.vote(w, api, 'a', g)
        self.assertEqual(dict(gov.settings(g)), before)

    def test_adopted_version_is_immutable_through_references(self):
        # U-25: neither the caller's value, the shared default scope,
        # nor the read accessor's result may rewrite an adopted
        # version.
        w, g = make_world()
        value = dict(action='adopt', type='hypothesis',
                     content={'hypothesis': 'h', 'form': [1, -1]})
        stances.apply_stance(w, g, value, 0.5)
        value['content']['form'][0] = 99
        stances.DEFAULT_SCOPE['kind'] = 'everyone'
        try:
            current = stances.current_stance(w, g, 'hypothesis')
            self.assertEqual(current['content']['form'], [1, -1])
            self.assertEqual(current['scope'], {'kind': 'members'})
            current['content']['form'][0] = 7
            current['scope']['kind'] = 'everyone'
            again = stances.current_stance(w, g, 'hypothesis')
            self.assertEqual(again['content']['form'], [1, -1])
            self.assertEqual(again['scope'], {'kind': 'members'})
        finally:
            stances.DEFAULT_SCOPE['kind'] = 'members'

    def test_read_creates_no_state(self):
        # U-26: reading an institution without stances writes
        # nothing.
        w, g = make_world()
        self.assertNotIn('stances', g)
        self.assertIsNone(stances.current_stance(w, g, 'hypothesis'))
        self.assertNotIn('stances', g)

    def test_apply_stance_enforces_validation(self):
        # U-27: the registration entry itself rejects values a
        # motion could not have carried.
        w, g = make_world()
        with self.assertRaises(ValueError):
            stances.apply_stance(w, g, dict(
                action='adopt', type='hypothesis', content={}), 0.5)
        with self.assertRaises(ValueError):
            stances.apply_stance(w, g, dict(
                action='adopt', type='unknown-type',
                content={'hypothesis': 'x'}), 0.5)
        self.assertNotIn('stances', g)

    def test_type_requires_condition_gates_validation(self):
        # U-28: a type may declare its own enablement condition;
        # while it does not hold, the type's motions do not validate.
        stances.register_type(
            'test-gated', validate=lambda c: isinstance(c, dict),
            requires=lambda w: w.get('test_gate_version', 0) >= 1)
        try:
            w, g = make_world()
            value = dict(action='adopt', type='test-gated', content={})
            self.assertFalse(stances.validate_value(w, g, value))
            w['test_gate_version'] = 1
            self.assertTrue(stances.validate_value(w, g, value))
        finally:
            del stances.CONTENT_TYPES['test-gated']


class BeliefVoteNeutral(unittest.TestCase):
    """C-04: a store holding beliefs only in other domains votes at
    the neutral score (solidarity term included), for both adopt
    and repeal -- not at a fixed repeal-leaning value."""

    def _world_with_other_domain_belief(self):
        w, g = make_world()
        w['beliefs'] = {'01': {
            'active': {'other_domain': 'h1'},
            'hypotheses': {'h1': {'domain_key': 'other_domain',
                                  'form': [1, 0], 'status': 'active'}}}}
        return w, g

    def test_adopt_is_neutral(self):
        w, g = self._world_with_other_domain_belief()
        value = dict(action='adopt', type='hypothesis',
                     content={'hypothesis': 'h', 'form': [1, -1],
                              'domain_key': 'target_domain'})
        # Neutral adopt 0.55 plus solidarity (1.0 - 0.5) * 0.2.
        self.assertAlmostEqual(
            stances.vote_score(w, g, '01', {'solidarity': 1.0}, value),
            0.65)
        self.assertAlmostEqual(
            stances.vote_score(w, g, '01', {'solidarity': 0.5}, value),
            0.55)

    def test_repeal_is_neutral(self):
        w, g = self._world_with_other_domain_belief()
        stances.apply_stance(w, g, dict(
            action='adopt', type='hypothesis',
            content={'hypothesis': 'h', 'form': [1, -1],
                     'domain_key': 'target_domain'}), 0.5)
        # Neutral repeal 0.45 plus solidarity (1.0 - 0.5) * 0.2.
        self.assertAlmostEqual(
            stances.vote_score(w, g, '01', {'solidarity': 1.0}, REPEAL),
            0.55)
        self.assertAlmostEqual(
            stances.vote_score(w, g, '01', {'solidarity': 0.5}, REPEAL),
            0.45)

    def test_same_domain_belief_still_decides(self):
        w, g = self._world_with_other_domain_belief()
        w['beliefs']['01']['active']['target_domain'] = 'h2'
        w['beliefs']['01']['hypotheses']['h2'] = {
            'domain_key': 'target_domain', 'form': [1, -1],
            'status': 'active'}
        value = dict(action='adopt', type='hypothesis',
                     content={'hypothesis': 'h', 'form': [1, -1],
                              'domain_key': 'target_domain'})
        self.assertEqual(
            stances.vote_score(w, g, '01', {'solidarity': 1.0}, value),
            0.85)


if __name__ == '__main__':
    unittest.main()
