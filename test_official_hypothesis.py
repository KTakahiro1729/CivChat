"""P6b (official hypothesis content) tests.

Acceptance (plan section 1.6, unit P6b): a forced harness runs one
full cycle -- adoption -> transmission -> review; retention of a
hypothesis after holder turnover is measured against a no-official
control (the gate is operation and attribution only; the retention
value itself is observation). Flag-off equality is checked via
tools/flag_baseline (new 'stances_official' configuration).
"""
import random
import unittest

import engine as e
import governance as gov
import institutions as inst
import learning
import learning_mining as lm
import official_hypothesis as oh
import stances
import structural_evolution as se

DOMAIN = lm.DOMAIN_KEY
FULL = dict(action='adopt', type='hypothesis',
            content={'hypothesis': 'yield-follows-observed',
                     'form': [1, -1], 'domain_key': DOMAIN,
                     'evidence_refs': ['ev-1', 'ev-2']})
MINIMAL = dict(action='adopt', type='hypothesis',
               content={'hypothesis': 'rain-follows-river-rise'})
REPEAL = dict(action='repeal', type='hypothesis')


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


class FixedRng:
    def __init__(self, value):
        self.value = value

    def random(self):
        return self.value


class FixedApi:
    """Every vote draw is the same fixed value."""

    def __init__(self, value=0.0):
        self.value = value

    def live(self, actor):
        return True

    def amount(self, w, k):
        return 10 ** 9

    def rng(self, w, key):
        return FixedRng(self.value)

    def log(self, *args, **kwargs):
        pass


def make_world(learning_on=True):
    w = e.init(42, 44)
    w['social_dynamics_version'] = 1
    se.configure(w)
    stances.configure(w, True)
    if learning_on:
        learning.configure(w, True)
    e.begin(w)
    inst.found(w, '01', 'a', dict(op='organize', kind='mutual_aid',
                                  dues_cents=10), e.log)
    g = w['institutions']['a']
    g['members'] = ['01', '02', '03', '04']
    g['history'] = [dict(period=1, contributors=4, transfers=0,
                         distributed=0, balance=0)]
    w['period'] = 50
    return w, g


def adopt(w, g, api, value=FULL):
    assert gov.propose(w, api, '01', 'a', 'stance', value, 'ordinary:test')
    w['period'] += 1
    gov.vote(w, api, 'a', g)
    assert g['motions'][-1]['status'] == 'passed'


def add_row(w, actor, season, o, r, original):
    row = {'period': season + 1, 'actor': actor, 'device': 'D001',
           'protocol': 'calibration', 'family': 'calibration',
           'target': 't', 'chars': 1, 'status': 'observed',
           'observed': str(int(round(o))), 'realized': str(int(round(r))),
           'original': original, 'cost': 0.0}
    w.setdefault('mining_lab', {'trials': []})['trials'].append(row)
    return row


def held_form(store, domain=DOMAIN):
    hyp_id = store['active'].get(domain)
    if hyp_id is None:
        return None
    return list(store['hypotheses'][hyp_id]['form'])


class InstitutionStore(unittest.TestCase):
    def test_full_adoption_creates_institution_store(self):
        w, g = make_world()
        api = FixedApi()
        adopt(w, g, api)
        log = FakeLog()
        oh.season_end(w, fake_rng, log, api)
        store = w['beliefs'].get('a')
        self.assertIsNotNone(store)
        self.assertEqual(store['holder_kind'], 'institution')
        self.assertEqual(held_form(store), [1, -1])
        hyp = store['hypotheses'][store['active'][DOMAIN]]
        self.assertEqual(hyp['origin'], 'official_stance')
        self.assertEqual(hyp['evidence_refs'], ['ev-1', 'ev-2'])

    def test_minimal_adoption_creates_no_store(self):
        w, g = make_world()
        api = FixedApi()
        adopt(w, g, api, MINIMAL)
        oh.season_end(w, fake_rng, FakeLog(), api)
        self.assertNotIn('a', w.get('beliefs', {}))

    def test_repeal_retires_official(self):
        w, g = make_world()
        api = FixedApi()
        adopt(w, g, api)
        oh.season_end(w, fake_rng, FakeLog(), api)
        assert gov.propose(w, api, '02', 'a', 'stance', REPEAL,
                           'ordinary:test')
        w['period'] += 1
        gov.vote(w, api, 'a', g)
        oh.season_end(w, fake_rng, FakeLog(), api)
        store = w['beliefs']['a']
        self.assertEqual(store['active'], {})
        self.assertTrue(all(h['status'] == 'abandoned'
                            for h in store['hypotheses'].values()))


class Transmission(unittest.TestCase):
    def test_members_receive_candidate_once(self):
        w, g = make_world()
        api = FixedApi()
        adopt(w, g, api)
        log = FakeLog()
        oh.season_end(w, fake_rng, log, api)
        for k in g['members']:
            store = w['beliefs'][k]
            cands = [h for h in store['hypotheses'].values()
                     if h['status'] == 'candidate']
            self.assertEqual(len(cands), 1, k)
            self.assertEqual(cands[0]['origin'], 'taught')
            self.assertEqual(list(cands[0]['form']), [1, -1])
            self.assertEqual(cands[0]['evidence_refs'], ['ev-1', 'ev-2'])
        # A second sweep transmits nothing new for the same version.
        oh.season_end(w, fake_rng, log, api)
        for k in g['members']:
            self.assertEqual(len(w['beliefs'][k]['hypotheses']), 1, k)

    def test_taught_candidate_adopts_on_own_prospective_hit(self):
        w, g = make_world()
        api = FixedApi()
        adopt(w, g, api)
        oh.season_end(w, fake_rng, FakeLog(), api)
        store = w['beliefs']['01']
        self.assertIsNone(held_form(store))
        # The member's own record comes to favour the taught form
        # (r = 1 - o throughout): enough weight, enough surprise
        # against the baseline, and prospective hits for the
        # candidate -- adoption is then the review's own decision.
        for i in range(4):
            learning.note_outcome(w, store, lm.ADAPTER, 0.0, 1.0,
                                  w['period'], event_id=f'x{i}a')
            learning.note_outcome(w, store, lm.ADAPTER, 1.0, 0.0,
                                  w['period'], event_id=f'x{i}b')
        learning.review_domain(w, store, lm.ADAPTER, w['period'],
                               FakeLog())
        self.assertEqual(held_form(store), [1, -1])


class ReviewTrigger(unittest.TestCase):
    def test_contradicting_reports_propose_repeal(self):
        w, g = make_world()
        api = FixedApi()
        adopt(w, g, api)
        season = w['period']
        for i, k in enumerate(g['members']):
            add_row(w, k, season, 1.0, 1.0, f'rep-{i}')
        oh.season_end(w, fake_rng, FakeLog(), api)
        store = w['beliefs']['a']
        self.assertGreater(store['surprise'][DOMAIN],
                           learning.DEFAULTS['theta_review'])
        reviews = [m for m in g['motions']
                   if m.get('origin') == 'review:prediction_error']
        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0]['value'],
                         {'action': 'repeal', 'type': 'hypothesis'})
        # Cooldown: more contradicting reports next season do not
        # re-propose for the same version.
        w['period'] += 1
        for i, k in enumerate(g['members']):
            add_row(w, k, w['period'], 1.0, 1.0, f'rep2-{i}')
        oh.season_end(w, fake_rng, FakeLog(), api)
        reviews = [m for m in g['motions']
                   if m.get('origin') == 'review:prediction_error']
        self.assertEqual(len(reviews), 1)


class BeliefVoting(unittest.TestCase):
    def _give_belief(self, w, k, form):
        store = learning.get_store(w, k, 'person', fake_rng)
        hyp_id = f'{k}:own'
        store['hypotheses'][hyp_id] = {
            'hyp_id': hyp_id, 'holder_id': k, 'domain_key': DOMAIN,
            'form': list(form), 'status': 'held', 'log_evidence': 0.0,
            'prospective_hits': 0, 'prospective_trials': 0,
            'origin': 'own_review', 'evidence_refs': [],
            'created_season': 1, 'adopted_season': 1,
            'abandoned_season': None, 'last_hit_season': None}
        store['active'][DOMAIN] = hyp_id
        return store

    def test_beliefs_decide_adoption_and_repeal(self):
        w, g = make_world()
        g['members'] = ['01', '02', '03']
        for k in g['members']:
            w['actors'][k]['solidarity'] = 0.5
        self._give_belief(w, '01', [1, -1])  # matches the proposal
        self._give_belief(w, '02', [1, 0])   # holds a different form
        # '03' has no belief store: neutral P6a score.
        api = FixedApi(0.5)
        assert gov.propose(w, api, '01', 'a', 'stance', FULL,
                           'ordinary:test')
        w['period'] += 1
        gov.vote(w, api, 'a', g)
        motion = g['motions'][-1]
        # 01 supports (0.85), 02 opposes (0.30), 03 supports (0.55).
        self.assertEqual((motion['yes'], motion['no']), (2, 1))
        self.assertEqual(motion['status'], 'passed')
        # Repeal: 01 opposes (0.30), 02 supports (0.60), 03 opposes
        # (0.45) -- the same beliefs now vote the other way.
        assert gov.propose(w, api, '02', 'a', 'stance', REPEAL,
                           'ordinary:test')
        w['period'] += 1
        gov.vote(w, api, 'a', g)
        motion = g['motions'][-1]
        self.assertEqual((motion['yes'], motion['no']), (1, 2))
        self.assertEqual(motion['status'], 'rejected')


class RetentionAfterTurnover(unittest.TestCase):
    """Acceptance (2): with an official hypothesis, a hypothesis
    survives the departure of its original holder because new members
    receive it by transmission; without one (control), it does not.
    The measured values are observation; the gate is that the
    official path retains strictly more than the control."""

    def _run(self, official):
        w, g = make_world()
        api = FixedApi()
        if official:
            adopt(w, g, api)
            oh.season_end(w, fake_rng, FakeLog(), api)
        # Turnover: the original members leave, new members join.
        g['members'] = ['05', '06']
        for k in g['members']:
            w['actors'].setdefault(k, dict(w['actors']['01']))
        if official:
            oh.season_end(w, fake_rng, FakeLog(), api)
            for k in g['members']:
                store = w['beliefs'].get(k)
                if store is not None:
                    for i in range(4):
                        learning.note_outcome(
                            w, store, lm.ADAPTER, 0.0, 1.0, w['period'],
                            event_id=f'keep-{k}-{i}a')
                        learning.note_outcome(
                            w, store, lm.ADAPTER, 1.0, 0.0, w['period'],
                            event_id=f'keep-{k}-{i}b')
                    learning.review_domain(w, store, lm.ADAPTER,
                                           w['period'], FakeLog())
        beliefs = w.get('beliefs', {})
        retained = sum(
            1 for k in g['members']
            if k in beliefs and held_form(beliefs[k]) == [1, -1])
        return retained / len(g['members'])

    def test_official_transmission_retains(self):
        with_official = self._run(official=True)
        without = self._run(official=False)
        self.assertEqual(without, 0.0)
        self.assertEqual(with_official, 1.0)
        self.assertGreater(with_official, without)


class RegistrationAndReviewRecords(unittest.TestCase):
    def test_official_record_matches_learning_base_shape(self):
        # U-31: the official record is built through the one
        # registration procedure and carries exactly the learning
        # base's record fields (the field set review_domain and
        # teach_candidate write).
        w, g = make_world()
        api = FixedApi()
        adopt(w, g, api)
        oh.season_end(w, fake_rng, FakeLog(), api)
        record = w['beliefs']['a']['hypotheses']['stance:a:1']
        self.assertEqual(set(record), {
            'hyp_id', 'holder_id', 'domain_key', 'form', 'status',
            'log_evidence', 'prospective_hits', 'prospective_trials',
            'origin', 'evidence_refs', 'created_season',
            'adopted_season', 'abandoned_season', 'last_hit_season'})
        self.assertEqual(record['origin'], 'official_stance')
        self.assertEqual(record['status'], 'held')

    def test_review_cooldown_is_per_version(self):
        # U-32: v1's review does not suppress v2's first review.
        w, g = make_world()
        api = FixedApi()
        adopt(w, g, api)
        season = w['period']
        for i, k in enumerate(g['members']):
            add_row(w, k, season, 1.0, 1.0, f'rep-{i}')
        oh.season_end(w, fake_rng, FakeLog(), api)
        chain = g['stances']['hypothesis']
        self.assertEqual(chain['last_review_by_version'], {'1': season})
        # The first review motion is voted down (a pending stance
        # motion would block any new proposal).
        g['motions'][-1]['status'] = 'rejected'
        # A new version is adopted (registration entry directly;
        # the vote path is covered elsewhere).
        stances.apply_stance(w, g, dict(
            action='adopt', type='hypothesis',
            content={'hypothesis': 'yield-follows-observed-2',
                     'form': [1, -1], 'domain_key': DOMAIN,
                     'evidence_refs': ['ev-1']}), 0.5)
        w['period'] += 1
        for i, k in enumerate(g['members']):
            add_row(w, k, w['period'], 1.0, 1.0, f'rep2-{i}')
        oh.season_end(w, fake_rng, FakeLog(), api)
        reviews = [m for m in g['motions']
                   if m.get('origin') == 'review:prediction_error']
        self.assertEqual(len(reviews), 2)
        self.assertEqual(chain['last_review_by_version']['2'],
                         w['period'])

    def test_transmission_records_distinguish_outcomes(self):
        # U-33: 'taught' and 'already_held' are recorded separately.
        w, g = make_world()
        api = FixedApi()
        adopt(w, g, api)
        store = learning.get_store(w, '02', 'person', fake_rng)
        store['hypotheses']['02:own'] = {
            'hyp_id': '02:own', 'holder_id': '02', 'domain_key': DOMAIN,
            'form': [1, -1], 'status': 'held', 'log_evidence': 0.0,
            'prospective_hits': 0, 'prospective_trials': 0,
            'origin': 'own_review', 'evidence_refs': [],
            'created_season': 1, 'adopted_season': 1,
            'abandoned_season': None, 'last_hit_season': None}
        store['active'][DOMAIN] = '02:own'
        oh.season_end(w, fake_rng, FakeLog(), api)
        served = g['stances']['hypothesis']['transmitted']['1']
        self.assertEqual(served['02'], 'already_held')
        self.assertEqual(served['01'], 'taught')
        self.assertEqual(served['03'], 'taught')


class FlagOff(unittest.TestCase):
    def test_no_learning_no_machinery(self):
        w, g = make_world(learning_on=False)
        api = FixedApi()
        adopt(w, g, api)
        self.assertEqual(oh.season_end(w, fake_rng, FakeLog(), api), [])
        self.assertNotIn('beliefs', w)


if __name__ == '__main__':
    unittest.main()
