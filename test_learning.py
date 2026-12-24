import math
import random
import unittest

import engine as e
import learning


LATTICE = [
    ('direct', 0.0, 1.0),
    ('complement', 1.0, -1.0),
    ('uninformative', 0.5, 0.0),
    ('half', 0.0, 0.5),
    ('mid_half', 0.5, 0.5),
    ('quarter_half', 0.25, 0.5),
    ('mid_neg_half', 0.5, -0.5),
    ('high_neg_half', 0.75, -0.5),
]


def toy_adapter():
    return {'domain': 'toy', 'domain_key': ('toy',),
            'lattice': LATTICE, 'baseline': 'direct'}


def fake_rng(w, key):
    return random.Random(f"{w['seed']}:{key}")


class FakeLog:
    def __init__(self):
        self.events = []

    def __call__(self, w, kind, **kw):
        event = {'kind': kind, **kw}
        self.events.append(event)
        return event


def make_world():
    w = {'seed': 7, 'period': 0}
    learning.configure(w, True)
    return w


class Scenario:
    """Feed (o, r) pairs per season, then run the review for that season."""

    def __init__(self):
        self.w = make_world()
        self.store = learning.get_store(self.w, 'H1', 'person', fake_rng)
        self.adapter = toy_adapter()
        self.log = FakeLog()
        self.counter = 0

    def season(self, season, pairs):
        self.w['period'] = season
        for o, r in pairs:
            self.counter += 1
            learning.note_outcome(self.w, self.store, self.adapter, o, r,
                                  season, event_id=f'ev{self.counter}')
        return learning.review_domain(self.w, self.store, self.adapter,
                                      season, self.log)

    def hyp_with_form(self, form):
        for hyp in self.store['hypotheses'].values():
            if hyp['form'] == form:
                return hyp
        return None


# Three trials per season: with the default half-life the decayed effective
# count of two trials a season would stay below n_min=4 after two seasons.
REVERSED = [(0.0, 1.0), (1.0, 0.0), (0.0, 1.0)]
DIRECT = [(0.0, 0.0), (1.0, 1.0), (0.0, 0.0)]


class FlagTest(unittest.TestCase):
    def test_default_off_and_configure(self):
        self.assertFalse(learning.enabled({}))
        w = {}
        learning.configure(w, True)
        self.assertTrue(learning.enabled(w))
        learning.configure(w, False)
        self.assertFalse(learning.enabled(w))

    def test_configure_rejects_non_bool(self):
        for bad in (1, 0, 'yes', None):
            with self.assertRaises(ValueError):
                learning.configure({}, bad)

    def test_get_store_requires_enabled_world(self):
        w = {}
        with self.assertRaises(ValueError):
            learning.get_store(w, 'H1', 'person', fake_rng)
        self.assertNotIn('beliefs', w)

    def test_get_store_shape_and_reuse(self):
        w = make_world()
        store = learning.get_store(w, 'H1', 'person', fake_rng)
        self.assertEqual(store['holder_kind'], 'person')
        self.assertTrue(0.0 <= store['conservatism'] < 2.0)
        for field in ('calib', 'hypotheses', 'active', 'surprise',
                      'surprise_season', 'teaching'):
            self.assertEqual(store[field], {})
        self.assertEqual(store['hyp_seq'], 0)
        self.assertIs(learning.get_store(w, 'H1', 'person', fake_rng), store)


class SubstreamTest(unittest.TestCase):
    def test_stream_key_format(self):
        self.assertEqual(learning.stream_key('H1', 3, 'explore'),
                         'learning:H1:3:explore')

    def test_same_key_same_series_different_key_differs(self):
        w = {'seed': 11}
        key = learning.stream_key('H1', 3, 'explore')
        first = [e.rng(w, key).random() for _ in range(1)]
        series_a = [x for x in _series(w, key)]
        series_b = [x for x in _series(w, key)]
        self.assertEqual(series_a, series_b)
        self.assertEqual(first, series_a[:1])
        self.assertNotEqual(series_a, _series(w, learning.stream_key('H2', 3, 'explore')))
        self.assertNotEqual(series_a, _series(w, learning.stream_key('H1', 3, 'review')))
        self.assertNotEqual(series_a, _series(w, learning.stream_key('H1', 4, 'explore')))

    def test_conservatism_deterministic_in_range(self):
        w = {'seed': 11}
        value = learning.conservatism(w, e.rng, 'H1')
        self.assertEqual(value, learning.conservatism(w, e.rng, 'H1'))
        self.assertTrue(0.0 <= value < 2.0)
        self.assertNotEqual(value, learning.conservatism(w, e.rng, 'H2'))


def _series(w, key):
    rng = e.rng(w, key)
    return [rng.random() for _ in range(3)]


class StatsTest(unittest.TestCase):
    SAMPLES = [  # (o, r, weight, season)
        (0.2, 0.9, 1.0, 0),
        (0.8, 0.1, 0.5, 0),
        (0.5, 0.5, 2.0, 1),
        (1.0, 0.0, 1.0, 3),
        (0.0, 1.0, 1.0, 3),
    ]

    def test_decay_and_sse_match_naive_recompute(self):
        half_life = 4.0
        stats = learning.new_stats(0)
        for i, (o, r, weight, season) in enumerate(self.SAMPLES):
            learning.stats_add(stats, o, r, weight, season, half_life,
                               event_id=f's{i}')
        final = self.SAMPLES[-1][3]
        sums = dict(w=0.0, s_o=0.0, s_r=0.0, s_oo=0.0, s_or=0.0, s_rr=0.0)
        for o, r, weight, season in self.SAMPLES:
            eff = weight * 2.0 ** (-(final - season) / half_life)
            sums['w'] += eff
            sums['s_o'] += eff * o
            sums['s_r'] += eff * r
            sums['s_oo'] += eff * o * o
            sums['s_or'] += eff * o * r
            sums['s_rr'] += eff * r * r
        for field, expected in sums.items():
            self.assertAlmostEqual(stats[field], expected, places=8)
        a, b = 0.3, -0.7
        naive_sse = (sums['s_rr'] - 2 * a * sums['s_r'] - 2 * b * sums['s_or']
                     + a * a * sums['w'] + 2 * a * b * sums['s_o']
                     + b * b * sums['s_oo'])
        self.assertAlmostEqual(learning.stats_sse(stats, a, b), naive_sse,
                               places=8)

    def test_recent_refs_capped_at_32(self):
        stats = learning.new_stats(0)
        for i in range(40):
            learning.stats_add(stats, 0.0, 1.0, 1.0, 0, 12.0,
                               event_id=f'e{i}')
        self.assertEqual(len(stats['recent_refs']), 32)
        self.assertEqual(stats['recent_refs'][0], 'e8')
        self.assertEqual(stats['recent_refs'][-1], 'e39')

    def test_stored_stats_rounded_to_12_places(self):
        stats = learning.new_stats(0)
        learning.stats_add(stats, 1.0, 1.0, 1.0 / 3.0, 0, 12.0)
        self.assertEqual(stats['w'], round(1.0 / 3.0, 12))
        self.assertEqual(stats['s_o'], round(1.0 / 3.0, 12))


class ExperienceRefTest(unittest.TestCase):
    def test_future_ref_rejected(self):
        ref = learning.make_experience_ref('ev9', 5, 'own', 1.0)
        self.assertEqual(ref['source_event_id'], 'ev9')
        self.assertIs(learning.check_experience_ref(ref, 5), ref)
        self.assertIs(learning.check_experience_ref(ref, 7), ref)
        with self.assertRaises(ValueError):
            learning.check_experience_ref(ref, 4)


class RefsTest(unittest.TestCase):
    def test_make_ref_validates_kind(self):
        self.assertEqual(learning.make_ref('ev1', 'evidence'),
                         {'id': 'ev1', 'kind': 'evidence'})
        for kind in learning.REF_KINDS:
            self.assertEqual(learning.make_ref('x', kind)['kind'], kind)
        with self.assertRaises(ValueError):
            learning.make_ref('ev1', 'rumour')

    def test_refs_pass_through_engine_log(self):
        w = e.init(1, 100, 'full')
        refs = [learning.make_ref('ev-1', 'evidence'),
                learning.make_ref('hyp:H1:1:1', 'belief')]
        event = e.log(w, 'belief.hypothesis_adopted', actor='H1', refs=refs)
        self.assertEqual(event['refs'], refs)
        self.assertIn(event, w['events'])


class ReviewTest(unittest.TestCase):
    def test_reversal_candidate_then_adoption(self):
        sc = Scenario()
        sc.season(1, REVERSED)
        transitions = sc.season(2, REVERSED)
        complement = sc.hyp_with_form([1.0, -1.0])
        self.assertIsNotNone(complement)
        self.assertEqual(complement['status'], 'candidate')
        self.assertIn({'kind': 'candidate_created',
                       'hyp_id': complement['hyp_id'], 'form': [1.0, -1.0]},
                      transitions)
        self.assertEqual(sc.log.events, [])
        learning.record_values(sc.w, 2)
        row = sc.w['belief_history']['2']['H1']['toy']
        self.assertIsNone(row['form'])
        self.assertGreater(row['w'], 0.0)
        self.assertIn('surprise', row)

        sc.season(3, REVERSED)
        self.assertEqual(complement['status'], 'held')
        self.assertEqual(complement['adopted_season'], 3)
        self.assertGreaterEqual(complement['prospective_hits'], 2)
        self.assertEqual(sc.store['active']['toy'], complement['hyp_id'])
        adopted = [ev for ev in sc.log.events
                   if ev['kind'] == 'belief.hypothesis_adopted']
        self.assertEqual(len(adopted), 1)
        self.assertEqual(adopted[0]['actor'], 'H1')
        self.assertEqual(adopted[0]['hyp'], complement['hyp_id'])
        self.assertEqual(adopted[0]['form'], [1.0, -1.0])
        self.assertTrue(adopted[0]['refs'])
        self.assertTrue(all(ref['kind'] == 'evidence'
                            for ref in adopted[0]['refs']))
        self.assertTrue(all(ref['id'].startswith('ev')
                            for ref in adopted[0]['refs']))
        learning.record_values(sc.w, 3)
        row = sc.w['belief_history']['3']['H1']['toy']
        self.assertEqual(row['form'], [1.0, -1.0])

    def test_direct_data_never_adopts_complement(self):
        sc = Scenario()
        for season in range(1, 5):
            sc.season(season, DIRECT)
        complement = sc.hyp_with_form([1.0, -1.0])
        if complement is not None:
            self.assertNotEqual(complement['status'], 'held')
        self.assertEqual(sc.store['active'], {})
        self.assertEqual(sc.log.events, [])

    def test_candidate_without_hits_goes_dormant(self):
        sc = Scenario()
        sc.season(1, REVERSED)
        sc.season(2, REVERSED)
        complement = sc.hyp_with_form([1.0, -1.0])
        self.assertEqual(complement['status'], 'candidate')
        for season in (3, 4, 5):
            sc.season(season, DIRECT)
        self.assertEqual(complement['status'], 'dormant')
        dormant = [entry for entry in sc.w.get('residual_log', [])
                   if entry['reason'] == 'dormant'
                   and entry['ref'] == complement['hyp_id']]
        self.assertEqual(len(dormant), 1)
        self.assertEqual(dormant[0]['site'], 'learning')
        self.assertEqual(dormant[0]['kind'], 'hypothesis')

    def test_second_law_change_supersedes_first_hypothesis(self):
        sc = Scenario()
        for season in (1, 2, 3):
            sc.season(season, REVERSED)
        complement = sc.hyp_with_form([1.0, -1.0])
        self.assertEqual(complement['status'], 'held')
        # The law flips to direct reading.  A form that predicts the new
        # outcomes better than the complement is adopted in its place; which
        # lattice form gets there first is the lattice's business, what this
        # test pins is the supersession mechanics.
        sc.season(4, DIRECT * 4)
        self.assertEqual(complement['status'], 'abandoned')
        self.assertIsNotNone(complement['abandoned_season'])
        active = sc.store['hypotheses'][sc.store['active']['toy']]
        self.assertEqual(active['status'], 'held')
        self.assertNotEqual(active['hyp_id'], complement['hyp_id'])
        superseded = [entry for entry in sc.w.get('residual_log', [])
                      if entry['reason'] == 'superseded'
                      and entry['ref'] == complement['hyp_id']]
        self.assertEqual(len(superseded), 1)
        self.assertEqual(superseded[0]['site'], 'learning')
        self.assertEqual(superseded[0]['payload']['superseded_by'],
                         active['hyp_id'])
        adopted = [ev for ev in sc.log.events
                   if ev['kind'] == 'belief.hypothesis_adopted']
        self.assertEqual(len(adopted), 2)
        self.assertEqual(adopted[1]['hyp'], active['hyp_id'])
        belief_refs = [ref for ref in adopted[1]['refs']
                       if ref['kind'] == 'belief']
        self.assertEqual(belief_refs,
                         [{'id': complement['hyp_id'], 'kind': 'belief'}])


class TeachingTest(unittest.TestCase):
    def test_updates_and_mean_sd(self):
        w = make_world()
        store = learning.get_store(w, 'H1', 'person', fake_rng)
        key = ('person', 'writing')
        stats = learning.teaching_add(store, key, True, 0, 12.0,
                                      event_id='t1')
        self.assertEqual((stats['alpha'], stats['beta']), (2.0, 1.0))
        learning.teaching_add(store, key, False, 0, 12.0, event_id='t2')
        self.assertEqual((stats['alpha'], stats['beta']), (2.0, 2.0))
        learning.teaching_add(store, key, True, 12, 12.0, bonus=0.5)
        # half-life 12 over 12 seasons: alpha/beta decay halfway to the
        # Beta(1, 1) prior before the new outcome (plus bonus) is added.
        self.assertEqual((stats['alpha'], stats['beta']), (3.0, 1.5))
        self.assertEqual(stats['recent_refs'], ['t1', 't2'])
        mean, sd = learning.teaching_mean_sd(stats)
        self.assertAlmostEqual(mean, 3.0 / 4.5, places=12)
        expected_sd = math.sqrt(3.0 * 1.5 / (4.5 ** 2 * 5.5))
        self.assertAlmostEqual(sd, expected_sd, places=12)


if __name__ == '__main__':
    unittest.main()


class TeachingTest(unittest.TestCase):
    """Stage 2+3a: transmission of held hypotheses and outcome feedback."""

    def _adopted_sender(self):
        s = Scenario()
        for season in range(3):
            s.season(season, REVERSED)
        active_id = s.store['active'][learning.dkey(('toy',))]
        self.assertIsNotNone(active_id)
        return s, active_id

    def test_teaching_flag(self):
        w = {}
        self.assertFalse(learning.teaching_enabled(w))
        learning.configure_teaching(w, True)
        self.assertTrue(learning.teaching_enabled(w))
        with self.assertRaises(ValueError):
            learning.configure_teaching(w, 'yes')
        with self.assertRaises(ValueError):
            learning.configure_teaching(w, True, trust_coef=-1.0)
        learning.configure_teaching(w, True, trust_coef=0.5)
        self.assertEqual(w['learning_teach_trust_coef'], 0.5)

    def test_teach_candidate_carries_sender_refs(self):
        s, active_id = self._adopted_sender()
        receiver = learning.get_store(s.w, 'H2', 'person', fake_rng)
        new_id = learning.teach_candidate(s.w, s.store, receiver,
                                          active_id, 3, s.log)
        self.assertIsNotNone(new_id)
        hyp = receiver['hypotheses'][new_id]
        source = s.store['hypotheses'][active_id]
        self.assertEqual(hyp['origin'], 'taught')
        self.assertEqual(hyp['taught_from'], 'H1')
        self.assertEqual(hyp['source_hyp_id'], active_id)
        self.assertEqual(hyp['form'], source['form'])
        self.assertEqual(hyp['evidence_refs'], source['evidence_refs'])
        self.assertEqual(hyp['status'], 'candidate')
        taught = [e for e in s.log.events
                  if e['kind'] == 'belief.hypothesis_taught']
        self.assertEqual(len(taught), 1)
        kinds = [r['kind'] for r in taught[0]['refs']]
        self.assertEqual(kinds[-1], 'belief')
        self.assertTrue(all(k == 'evidence' for k in kinds[:-1]))
        self.assertEqual([r['id'] for r in taught[0]['refs'][:-1]],
                         source['evidence_refs'])
        # A second transmission of the same form is a no-op.
        self.assertIsNone(learning.teach_candidate(
            s.w, s.store, receiver, active_id, 3, s.log))
        # A candidate (not held) source cannot be transmitted.
        self.assertIsNone(learning.teach_candidate(
            s.w, receiver, s.store, new_id, 3, s.log))

    def test_taught_adoption_needs_one_hit_and_feeds_back_success(self):
        s, active_id = self._adopted_sender()
        receiver = learning.get_store(s.w, 'H2', 'person', fake_rng)
        new_id = learning.teach_candidate(s.w, s.store, receiver,
                                          active_id, 3, s.log)
        # One exact hit for the complement form plus neutral trials:
        # prospective_hits reaches exactly 1 while the evidence margin
        # and the effective count clear their thresholds.
        pairs = [(0.0, 1.0), (0.5, 0.0), (0.5, 0.0), (0.5, 0.0)]
        for i, (o, r) in enumerate(pairs):
            learning.note_outcome(s.w, receiver, s.adapter, o, r, 3,
                                  event_id=f'rx{i}')
        hyp = receiver['hypotheses'][new_id]
        self.assertEqual(hyp['prospective_hits'], 1)
        learning.review_domain(s.w, receiver, s.adapter, 3, s.log)
        self.assertEqual(hyp['status'], 'held')
        self.assertEqual(receiver['active'][learning.dkey(('toy',))],
                         new_id)
        adopted = [e for e in s.log.events
                   if e['kind'] == 'belief.hypothesis_adopted'
                   and e.get('hyp') == new_id]
        self.assertEqual(len(adopted), 1)
        self.assertTrue(all(r['kind'] == 'evidence'
                            for r in adopted[0]['refs']))
        self.assertEqual([r['id'] for r in adopted[0]['refs']],
                         hyp['evidence_refs'])
        # F1: the receiver's own prospective hit (rx0) that earned the
        # adoption is part of the adoption event's evidence, alongside
        # the sender's refs the candidate was created with.
        self.assertIn('rx0', [r['id'] for r in adopted[0]['refs']])
        self.assertIn('rx0', hyp['prospective_refs'])
        stats = s.store['teaching'][learning.dkey(('toy',))]
        self.assertEqual(stats['alpha'], 2.0)
        self.assertEqual(stats['beta'], 1.0)

    def test_taught_dormancy_without_trials_feeds_back_nothing(self):
        # F7: a taught candidate that never had a prospective trial is
        # retired silently -- zero opportunities is not a teaching
        # failure and must not enter the sender's track record.
        s, active_id = self._adopted_sender()
        receiver = learning.get_store(s.w, 'H3', 'person', fake_rng)
        new_id = learning.teach_candidate(s.w, s.store, receiver,
                                          active_id, 3, s.log)
        for season in (4, 5, 6):
            learning.review_domain(s.w, receiver, s.adapter, season,
                                   s.log)
        self.assertEqual(receiver['hypotheses'][new_id]['status'],
                         'dormant')
        self.assertEqual(
            receiver['hypotheses'][new_id]['prospective_trials'], 0)
        self.assertNotIn(learning.dkey(('toy',)), s.store['teaching'])

    def test_taught_dormancy_after_trials_feeds_back_failure(self):
        # With prospective trials but no adoption, dormancy does count
        # as a teaching failure for the sender.
        s, active_id = self._adopted_sender()
        receiver = learning.get_store(s.w, 'H3', 'person', fake_rng)
        new_id = learning.teach_candidate(s.w, s.store, receiver,
                                          active_id, 3, s.log)
        for i, (o, r) in enumerate(DIRECT):
            learning.note_outcome(s.w, receiver, s.adapter, o, r, 3,
                                  event_id=f'h3-{i}')
        self.assertGreater(
            receiver['hypotheses'][new_id]['prospective_trials'], 0)
        for season in (4, 5, 6):
            learning.review_domain(s.w, receiver, s.adapter, season,
                                   s.log)
        self.assertEqual(receiver['hypotheses'][new_id]['status'],
                         'dormant')
        stats = s.store['teaching'][learning.dkey(('toy',))]
        self.assertEqual(stats['alpha'], 1.0)
        self.assertEqual(stats['beta'], 2.0)

    def test_trust_coef_enters_the_adoption_score(self):
        # With a large sigma the evidence margin alone stays below the
        # adoption threshold; a positive trust coefficient on a proven
        # sender closes the gap, coefficient 0 does not.
        def run(coef):
            s, active_id = self._adopted_sender()
            adapter = dict(s.adapter)
            adapter['sigma'] = 1.0
            adapter['teach_trust_coef'] = coef
            # Give the sender a teaching track record first.
            learning.teaching_add(s.store, ('toy',), True, 3, 12.0)
            receiver = learning.get_store(s.w, 'H2', 'person', fake_rng)
            new_id = learning.teach_candidate(s.w, s.store, receiver,
                                              active_id, 3, s.log)
            pairs = [(0.0, 1.0), (0.5, 0.0), (0.5, 0.0), (0.5, 0.0)]
            for i, (o, r) in enumerate(pairs):
                learning.note_outcome(s.w, receiver, adapter, o, r, 3,
                                      event_id=f'rx{i}')
            learning.review_domain(s.w, receiver, adapter, 3, s.log)
            return receiver['hypotheses'][new_id]['status']
        self.assertEqual(run(0.0), 'candidate')
        self.assertEqual(run(10.0), 'held')


class ReviewFixesTest(unittest.TestCase):
    """Regression tests for the package-6 review fixes F2-F4, F6, F8, F9."""

    def test_duplicate_event_id_counts_once(self):
        sc = Scenario()
        sc.season(1, REVERSED)
        sc.season(2, REVERSED)
        hyp = sc.hyp_with_form([1.0, -1.0])
        self.assertEqual(hyp['status'], 'candidate')
        hits = hyp['prospective_hits']
        trials = hyp['prospective_trials']
        w_before = sc.store['calib']['toy']['w']
        surprise_before = sc.store['surprise']['toy']
        # Re-feed the very first experience (ev1) in a later season.
        learning.note_outcome(sc.w, sc.store, sc.adapter, 0.0, 1.0, 3,
                              event_id='ev1')
        self.assertEqual(hyp['prospective_hits'], hits)
        self.assertEqual(hyp['prospective_trials'], trials)
        self.assertEqual(sc.store['calib']['toy']['w'], w_before)
        self.assertEqual(sc.store['surprise']['toy'], surprise_before)

    def test_zero_weight_experience_is_no_prospective_trial(self):
        sc = Scenario()
        sc.season(1, REVERSED)
        sc.season(2, REVERSED)
        hyp = sc.hyp_with_form([1.0, -1.0])
        hits = hyp['prospective_hits']
        trials = hyp['prospective_trials']
        learning.note_outcome(sc.w, sc.store, sc.adapter, 0.0, 1.0, 3,
                              event_id='zero-weight', weight=0.0)
        self.assertEqual(hyp['prospective_hits'], hits)
        self.assertEqual(hyp['prospective_trials'], trials)

    def test_review_decays_statistics_over_input_free_interval(self):
        sc = Scenario()
        for season in (1, 2):
            for o, r in REVERSED:
                sc.counter += 1
                learning.note_outcome(sc.w, sc.store, sc.adapter, o, r,
                                      season,
                                      event_id=f'ev{sc.counter}')
        self.assertGreaterEqual(sc.store['calib']['toy']['w'], 4.0)
        transitions = learning.review_domain(sc.w, sc.store, sc.adapter,
                                             40, sc.log)
        stats = sc.store['calib']['toy']
        self.assertEqual(stats['last_season'], 40)
        self.assertLess(stats['w'], 4.0)
        self.assertFalse(any(t['kind'] == 'candidate_created'
                             for t in transitions))
        self.assertEqual(sc.store['hypotheses'], {})

    def test_record_values_decays_over_input_free_interval(self):
        sc = Scenario()
        sc.season(1, REVERSED)
        w_at_1 = sc.store['calib']['toy']['w']
        learning.record_values(sc.w, 13)
        row = sc.w['belief_history']['13']['H1']['toy']
        self.assertAlmostEqual(row['w'], round(w_at_1 * 0.5, 12),
                               places=9)
        self.assertLess(row['w'], w_at_1)

    def test_penalty_charges_only_non_baseline_forms(self):
        stats = learning.new_stats(0)
        learning.stats_add(stats, 0.0, 1.0, 1.0, 0, 12.0, event_id='p1')
        learning.stats_add(stats, 1.0, 0.0, 1.0, 0, 12.0, event_id='p2')
        params = learning._params(toy_adapter())
        baseline_ll = learning._log_likelihood(stats, (0.0, 1.0),
                                               (0.0, 1.0), params)
        # For the baseline form itself the SSE difference is 0 and no
        # penalty is charged; the penalty survives in comparisons
        # against non-baseline forms instead of cancelling everywhere.
        self.assertEqual(baseline_ll, 0.0)
        other_ll = learning._log_likelihood(stats, (0.5, 0.0),
                                            (0.0, 1.0), params)
        sse_only = learning._round(
            (learning.stats_sse(stats, 0.0, 1.0)
             - learning.stats_sse(stats, 0.5, 0.0))
            / (2 * params['sigma'] ** 2))
        self.assertEqual(other_ll, round(sse_only - params['penalty'], 12))

    def test_evidence_window_records_covered_total(self):
        sc = Scenario()
        pairs = REVERSED * 14  # 42 experiences, one season
        sc.season(1, pairs)
        hyp = sc.hyp_with_form([1.0, -1.0])
        self.assertIsNotNone(hyp)
        self.assertEqual(len(hyp['evidence_refs']),
                         learning.RECENT_REFS_MAX)
        self.assertEqual(hyp['evidence_total'], 42)
        self.assertTrue(hyp['evidence_refs_truncated'])

    def test_teaching_mean_sd_decays_to_read_season(self):
        w = make_world()
        store = learning.get_store(w, 'H1', 'person', fake_rng)
        stats = learning.teaching_add(store, ('toy',), True, 0, 12.0)
        learning.teaching_add(store, ('toy',), True, 0, 12.0)
        learning.teaching_add(store, ('toy',), True, 0, 12.0)
        learning.teaching_add(store, ('toy',), True, 0, 12.0)
        self.assertEqual((stats['alpha'], stats['beta']), (5.0, 1.0))
        mean_now, _ = learning.teaching_mean_sd(stats)
        self.assertAlmostEqual(mean_now, 5.0 / 6.0, places=12)
        # One half-life later the record has decayed halfway to the
        # prior: alpha 5 -> 3, beta 1 -> 1, mean 0.75.
        mean_later, _ = learning.teaching_mean_sd(
            stats, season=12, half_life=12.0)
        self.assertAlmostEqual(mean_later, 0.75, places=12)
        # The read does not mutate the stored record.
        self.assertEqual((stats['alpha'], stats['beta']), (5.0, 1.0))
        self.assertEqual(stats['last_season'], 0)

    def test_adoption_picks_highest_margin_not_lexicographic_id(self):
        sc = Scenario()
        adapter = dict(sc.adapter)
        adapter['theta_adopt'] = 0.0
        for season in (1, 2):
            for o, r in REVERSED:
                sc.counter += 1
                learning.note_outcome(sc.w, sc.store, adapter, o, r,
                                      season,
                                      event_id=f'ev{sc.counter}')

        def insert(hyp_id, form, seq_created=0):
            sc.store['hypotheses'][hyp_id] = {
                'hyp_id': hyp_id, 'holder_id': 'H1', 'domain_key': 'toy',
                'form': form, 'status': 'candidate', 'log_evidence': 0.0,
                'prospective_hits': 5, 'prospective_trials': 5,
                'origin': 'own_review', 'evidence_refs': [],
                'evidence_total': 0, 'evidence_refs_truncated': False,
                'prospective_refs': [], 'created_season': seq_created,
                'adopted_season': None, 'abandoned_season': None,
                'last_hit_season': 2,
            }
        # 'hyp:H1:0:10' sorts before 'hyp:H1:0:2' as a string, and its
        # form is eligible but strictly worse on reversed data.
        insert('hyp:H1:0:10', [0.5, -0.5])
        insert('hyp:H1:0:2', [1.0, -1.0])
        learning.review_domain(sc.w, sc.store, adapter, 2, sc.log)
        self.assertEqual(sc.store['active']['toy'], 'hyp:H1:0:2')
        self.assertEqual(
            sc.store['hypotheses']['hyp:H1:0:2']['status'], 'held')
        self.assertEqual(
            sc.store['hypotheses']['hyp:H1:0:10']['status'], 'candidate')
