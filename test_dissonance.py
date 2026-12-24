"""P6c (dissonance detection and recording) tests.

Acceptance (plan section 1.6, unit P6c): the detection definition
(stance -> prediction mapping, error difference over the member's
own calibration statistics, both thresholds) is implemented as
specified; the record carries every field of design B-2; resolution
paths (belief change / review / exit, plus the evidence-side
gap_closed) are observed and the breakdown and half-life readouts
work. Detection is read-only. Flag-off equality is checked via
tools/flag_baseline (new 'dissonance' configuration).
"""
import random
import unittest

import dissonance as dis
import engine as e
import governance as gov
import institutions as inst
import learning
import learning_mining as lm
import stances
import structural_evolution as se

DOMAIN = lm.DOMAIN_KEY
FULL = dict(action='adopt', type='hypothesis',
            content={'hypothesis': 'yield-follows-observed',
                     'form': [1, -1], 'domain_key': DOMAIN,
                     'evidence_refs': ['ev-1']})
REPEAL = dict(action='repeal', type='hypothesis')


def fake_rng(w, key):
    return random.Random(f"{w['seed']}:{key}")


class FakeLog:
    def __init__(self):
        self.events = []

    def __call__(self, w, kind, **kw):
        ev = {'id': len(self.events) + 1, 'period': w['period'] + 1,
              'kind': kind}
        ev.update(kw)
        self.events.append(ev)
        return ev


class FixedRng:
    def random(self):
        return 0.0


class FixedApi:
    def live(self, actor):
        return True

    def amount(self, w, k):
        return 10 ** 9

    def rng(self, w, key):
        return FixedRng()

    def log(self, *args, **kwargs):
        pass


class LiveApi(FixedApi):
    """live() with engine.live semantics: reads the actor record."""

    def live(self, actor):
        if isinstance(actor, dict):
            return actor.get('alive', actor.get('active', True))
        return True


def make_world():
    w = e.init(42, 44)
    w['social_dynamics_version'] = 1
    se.configure(w)
    stances.configure(w, True)
    learning.configure(w, True)
    dis.configure(w, True)
    e.begin(w)
    inst.found(w, '01', 'a', dict(op='organize', kind='mutual_aid',
                                  dues_cents=10), e.log)
    g = w['institutions']['a']
    g['members'] = ['01', '02', '03']
    g['history'] = [dict(period=1, contributors=3, transfers=0,
                         distributed=0, balance=0)]
    w['period'] = 50
    return w, g


def adopt(w, g, api, value=FULL):
    assert gov.propose(w, api, '01', 'a', 'stance', value, 'ordinary:test')
    w['period'] += 1
    gov.vote(w, api, 'a', g)
    assert g['motions'][-1]['status'] == 'passed'


def member_store(w, actor='02', form=(0, 1), outcomes=6):
    """A member whose own form predicts perfectly (r == o) while the
    stance form [1, -1] does not."""
    store = learning.get_store(w, actor, 'person', fake_rng)
    key = learning.dkey(DOMAIN)
    store['hypotheses']['h1'] = {
        'form': list(form), 'domain_key': key, 'status': 'active',
        'prospective_trials': 0, 'prospective_hits': 0}
    store['active'][key] = 'h1'
    stats = learning.new_stats(w['period'])
    for i in range(outcomes):
        learning.stats_add(stats, 2.0, 2.0, 1.0, w['period'], 8,
                           event_id=f'ev-{i}')
    store['calib'][key] = stats
    return store


class Detection(unittest.TestCase):
    def test_detects_with_full_record(self):
        w, g = make_world()
        api = FixedApi()
        adopt(w, g, api)
        store = member_store(w)
        d = dis.detect(w, g, 'a', store, '02')
        self.assertIsNotNone(d)
        self.assertEqual(d['actor'], '02')
        self.assertEqual(d['institution'], 'a')
        self.assertEqual(d['stance_ref'], 'stance:a:1')
        self.assertEqual(d['belief_ref']['hyp_id'], 'h1')
        self.assertEqual(d['belief_ref']['evidence_refs'],
                         ['ev-0', 'ev-1', 'ev-2', 'ev-3', 'ev-4', 'ev-5'])
        self.assertEqual(d['err_member'], 0.0)
        self.assertGreater(d['err_stance'], 0.0)
        self.assertGreater(d['err_diff'], 0.0)
        self.assertEqual(d['stake_weight'], 6.0)
        self.assertTrue(d['stake_member'])

    def test_detects_for_member_without_active_hypothesis(self):
        # A member with no active hypothesis predicts with the real
        # adapter's baseline form ('direct', [0, 1] for future_mining),
        # not with the stance's form. When the member's calibration
        # statistics support the baseline form and the stance form
        # ([1, -1], the lattice's 'complement') predicts worse on
        # that same evidence, detection stands.
        w, g = make_world()
        adopt(w, g, FixedApi())
        store = learning.get_store(w, '02', 'person', fake_rng)
        key = learning.dkey(DOMAIN)
        self.assertNotIn(key, store['active'])
        stats = learning.new_stats(w['period'])
        for i in range(6):
            learning.stats_add(stats, 2.0, 2.0, 1.0, w['period'], 8,
                               event_id=f'ev-{i}')
        store['calib'][key] = stats
        d = dis.detect(w, g, 'a', store, '02')
        self.assertIsNotNone(d)
        self.assertIsNone(d['belief_ref']['hyp_id'])
        self.assertEqual(d['err_member'], 0.0)
        self.assertGreater(d['err_stance'], 0.0)

    def test_no_dissonance_when_forms_agree(self):
        w, g = make_world()
        adopt(w, g, FixedApi())
        store = member_store(w, form=(1, -1))
        self.assertIsNone(dis.detect(w, g, 'a', store, '02'))

    def test_no_dissonance_below_min_weight(self):
        w, g = make_world()
        adopt(w, g, FixedApi())
        store = member_store(w, outcomes=2)
        self.assertIsNone(dis.detect(w, g, 'a', store, '02'))

    def test_no_dissonance_when_stance_is_better(self):
        w, g = make_world()
        adopt(w, g, FixedApi())
        store = member_store(w, form=(5, 5))
        self.assertIsNone(dis.detect(w, g, 'a', store, '02'))

    def test_detection_creates_no_store(self):
        w, g = make_world()
        adopt(w, g, FixedApi())
        before = dict(w.get('beliefs', {}))
        dis.sweep(w, fake_rng, FakeLog(), FixedApi())
        self.assertEqual(dict(w.get('beliefs', {})), before)


class Lifecycle(unittest.TestCase):
    def test_open_update_and_belief_change_close(self):
        w, g = make_world()
        api = FixedApi()
        adopt(w, g, api)
        store = member_store(w)
        opened, closed = dis.sweep(w, fake_rng, FakeLog(), api)
        self.assertEqual(len(opened), 1)
        opened2, _ = dis.sweep(w, fake_rng, FakeLog(), api)
        self.assertEqual(opened2, [])
        record = w['dissonance']['events'][0]
        self.assertEqual(record['count'], 2)
        store['hypotheses']['h1']['form'] = [1, -1]
        _, closed = dis.sweep(w, fake_rng, FakeLog(), api)
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]['resolution'], 'belief_change')
        self.assertEqual(dis.resolution_breakdown(w)['belief_change'], 1)
        self.assertIsNotNone(dis.half_life(w))

    def test_review_close(self):
        w, g = make_world()
        api = FixedApi()
        adopt(w, g, api)
        member_store(w)
        dis.sweep(w, fake_rng, FakeLog(), api)
        adopt(w, g, api, REPEAL)
        _, closed = dis.sweep(w, fake_rng, FakeLog(), api)
        self.assertEqual([c['resolution'] for c in closed], ['review'])

    def test_exit_close(self):
        w, g = make_world()
        api = FixedApi()
        adopt(w, g, api)
        member_store(w)
        dis.sweep(w, fake_rng, FakeLog(), api)
        g['members'] = ['01', '03']
        _, closed = dis.sweep(w, fake_rng, FakeLog(), api)
        self.assertEqual([c['resolution'] for c in closed], ['exit'])

    def test_dissolved_institution_close(self):
        # governance.close leaves a dissolved institution and its
        # members in the world; its open dissonances must still
        # close (as 'review', like a vanished institution's).
        w, g = make_world()
        api = FixedApi()
        adopt(w, g, api)
        member_store(w)
        dis.sweep(w, fake_rng, FakeLog(), api)
        g['status'] = 'dissolved'
        _, closed = dis.sweep(w, fake_rng, FakeLog(), api)
        self.assertEqual([c['resolution'] for c in closed], ['review'])
        self.assertEqual(dis.open_dissonances(w), [])
        self.assertEqual(dis.resolution_breakdown(w)['review'], 1)

    def test_death_close_is_not_exit(self):
        w, g = make_world()
        api = LiveApi()
        adopt(w, g, api)
        member_store(w)
        dis.sweep(w, fake_rng, FakeLog(), api)
        g['members'] = ['01', '03']
        w['actors']['02']['alive'] = False
        _, closed = dis.sweep(w, fake_rng, FakeLog(), api)
        self.assertEqual([c['resolution'] for c in closed], ['death'])
        self.assertEqual(dis.resolution_breakdown(w)['death'], 1)
        self.assertEqual(dis.resolution_breakdown(w)['exit'], 0)

    def test_half_life_counts_only_detected_periods(self):
        # Detected in one period, closed in the next: the lifetime
        # is 1 period, not 2 -- the closing period is one where
        # detection was already absent.
        w, g = make_world()
        api = FixedApi()
        adopt(w, g, api)
        store = member_store(w)
        dis.sweep(w, fake_rng, FakeLog(), api)
        w['period'] += 1
        store['hypotheses']['h1']['form'] = [1, -1]
        _, closed = dis.sweep(w, fake_rng, FakeLog(), api)
        self.assertEqual(len(closed), 1)
        self.assertEqual(dis.half_life(w), 1)

    def test_connections_recorded(self):
        w, _g = make_world()
        connections = w['dissonance']['connections']
        self.assertIn('voice', connections)
        self.assertIn('comply_deviate', connections)
        self.assertIn('exit', connections)


class FlagOff(unittest.TestCase):
    def test_season_end_inert(self):
        w = e.init(42, 44)
        self.assertEqual(dis.season_end(w, fake_rng, FakeLog(), FixedApi()),
                         {})
        self.assertNotIn('dissonance', w)


if __name__ == '__main__':
    unittest.main()
