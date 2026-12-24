"""N14 (cognitive interface) tests.

Acceptance (plan section 1.7, unit N14): the bias bound is
guaranteed by the type of the effect function; "being official"
carries no direct weight -- with no learned trust the bias is
exactly zero even while an official stance stands, and the bias
survives the stance's repeal because it runs through the trust
record; review triggers are settable per type. Flag-off equality is
checked via tools/flag_baseline (new 'cognitive_interface'
configuration).
"""
import random
import unittest

import cognitive_interface as ci
import emotion_evolution  # noqa: F401  (registers 'emotion_profile')
import engine as e
import institutions as inst
import learning
import stances
import structural_evolution as se


def fake_rng(w, key):
    return random.Random(f"{w['seed']}:{key}")


class FakeLog:
    def __call__(self, w, kind, **kw):
        return {'id': 1, 'period': w['period'] + 1, 'kind': kind}


class Api:
    def live(self, actor):
        return actor.get('alive', True)

    def log(self, *args, **kwargs):
        pass


def make_world():
    w = e.init(42, 44)
    w['social_dynamics_version'] = 1
    se.configure(w)
    stances.configure(w, True)
    learning.configure(w, True)
    ci.configure(w, True)
    e.begin(w)
    inst.found(w, '01', 'a', dict(op='organize', kind='mutual_aid',
                                  dues_cents=10), e.log)
    g = w['institutions']['a']
    g['members'] = ['01', '02']
    return w, g


def taught_hyp(w, member='02', status='held', hyp_id='hyp:x:1:1'):
    store = learning.get_store(w, member, 'person', fake_rng)
    source = learning.get_store(w, 'a', 'institution', fake_rng)
    store['hypotheses'][hyp_id] = {
        'hyp_id': hyp_id, 'holder_id': member, 'domain_key': 'd',
        'form': [0, 1], 'status': status, 'origin': 'taught',
        'taught_from': 'a', 'source_hyp_id': 'hyp:a:1',
        'evidence_refs': [], 'created_season': 1}
    return store


class TrustAndBias(unittest.TestCase):
    def test_official_alone_gives_zero_bias(self):
        w, g = make_world()
        stances.apply_stance(w, g, {
            'action': 'adopt', 'type': 'hypothesis',
            'content': {'hypothesis': 'h'}}, 0.5)
        self.assertIsNotNone(stances.current_stance(w, g, 'hypothesis'))
        self.assertEqual(ci.learning_effect(w, g, '02'), 0.0)

    def test_trust_builds_bounded_bias(self):
        w, g = make_world()
        taught_hyp(w, status='held')
        out = ci.trust_sweep(w, fake_rng, FakeLog(), Api())
        self.assertEqual(out['trust_outcomes'], 1)
        self.assertEqual(ci.trust_mean(w, '02', 'a'), 1.0)
        self.assertEqual(ci.learning_effect(w, g, '02'), ci.MAX_BIAS)

    def test_failure_reverses_sign(self):
        w, g = make_world()
        taught_hyp(w, status='dormant')
        ci.trust_sweep(w, fake_rng, FakeLog(), Api())
        self.assertEqual(ci.learning_effect(w, g, '02'), -ci.MAX_BIAS)

    def test_bias_survives_repeal_because_it_runs_through_trust(self):
        w, g = make_world()
        stances.apply_stance(w, g, {
            'action': 'adopt', 'type': 'hypothesis',
            'content': {'hypothesis': 'h'}}, 0.5)
        taught_hyp(w, status='held')
        ci.trust_sweep(w, fake_rng, FakeLog(), Api())
        stances.apply_stance(w, g, {
            'action': 'repeal', 'type': 'hypothesis'}, 0.5)
        self.assertIsNone(stances.current_stance(w, g, 'hypothesis'))
        self.assertEqual(ci.learning_effect(w, g, '02'), ci.MAX_BIAS)

    def test_bound_holds_under_mixed_history(self):
        w, g = make_world()
        for i in range(5):
            ci.note_outcome(w, '02', 'a', True, w['period'] + 1)
        for i in range(2):
            ci.note_outcome(w, '02', 'a', False, w['period'] + 1)
        bias = ci.learning_effect(w, g, '02')
        self.assertLessEqual(abs(bias), ci.MAX_BIAS)
        self.assertGreater(bias, 0.0)

    def test_effect_installed_in_the_a5_slot(self):
        make_world()
        entry = stances.CONTENT_TYPES['hypothesis']
        self.assertIs(entry['learning_effect'], ci.learning_effect)

    def test_review_triggers_are_per_type(self):
        stances.register_type('n14_probe', review_trigger='probe_trigger')
        self.assertEqual(
            stances.CONTENT_TYPES['n14_probe']['review_trigger'],
            'probe_trigger')
        self.assertEqual(
            stances.CONTENT_TYPES['hypothesis']['review_trigger'],
            'prediction_error')
        self.assertEqual(
            stances.CONTENT_TYPES['emotion_profile']['review_trigger'],
            'profile_distance')


class StanceBiasReachesLearning(unittest.TestCase):
    def test_learning_reads_slot_bias_for_matching_candidate(self):
        # C-10: the bias installed in the stance registry's
        # learning_effect slot is read by learning's adoption review
        # for a candidate matching the institution's stance.
        import learning
        w, g = make_world()
        stances.apply_stance(w, g, {
            'action': 'adopt', 'type': 'hypothesis',
            'content': {'hypothesis': 'h', 'form': [0, 1],
                        'domain_key': 'd'}}, 0.5)
        store = taught_hyp(w, status='held')
        ci.trust_sweep(w, fake_rng, FakeLog(), Api())
        member_store = learning.get_store(w, '02', 'person', fake_rng)
        hyp = {'form': [0, 1], 'domain_key': 'd'}
        bias = learning._stance_learning_bias(w, member_store, hyp, 'd')
        self.assertGreater(bias, 0.0)
        other = {'form': [1, 0], 'domain_key': 'd'}
        self.assertEqual(
            learning._stance_learning_bias(w, member_store, other, 'd'),
            0.0)


class FlagOff(unittest.TestCase):
    def test_inert(self):
        w = e.init(42, 44)
        self.assertEqual(ci.season_end(w, fake_rng, FakeLog(), Api()), {})
        self.assertNotIn('cognitive_interface', w)


if __name__ == '__main__':
    unittest.main()
