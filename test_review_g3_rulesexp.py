"""Regression tests for the large-review group-3 row
"rules experience / causation / attribution / structure"
(pack 6: A1-A3, A6, B1, B3, C1, C2, D2, G4, H10, H13).

Each test pins the behaviour a review item found diverging from
its declaration; declaration-only items (A7, B2, B6, B7, D1, D3,
E5, G1, G8-G10, H5, H6, H11, H12) are covered by the
docstrings/comments in the respective modules and have no
behaviour to pin.
"""
import copy
import random
import unittest

import attribution
import causal_opportunities as co
import engine as e
import institutions as inst
import rule_experience as rx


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


def rx_world():
    import history_base
    import learning
    import structural_evolution as se
    w = e.init(42, 44)
    w['social_dynamics_version'] = 1
    se.configure(w)
    learning.configure(w, True)
    history_base.configure(w, True)
    rx.configure(w, True)
    e.begin(w)
    inst.found(w, '01', 'a', dict(op='organize', kind='mutual_aid',
                                  dues_cents=10), e.log)
    w['institutions']['a']['members'] = ['01', '02', '03']
    w['period'] = 30
    return w


def teach(w, holder, hyp_id, status, teacher='09'):
    import learning
    store = learning.get_store(w, holder, 'person', fake_rng)
    store['hypotheses'][hyp_id] = {
        'hyp_id': hyp_id, 'holder_id': holder, 'domain_key': 'd',
        'form': [0, 1], 'status': status, 'origin': 'taught',
        'taught_from': teacher, 'evidence_refs': []}


class LossExperience(unittest.TestCase):
    def test_occurrence_period_refs_and_filters(self):
        w = rx_world()
        teach(w, '02', 'h-held', 'held')
        teach(w, '02', 'h-abandoned', 'abandoned')
        teach(w, '02', 'h-dormant', 'dormant')
        teach(w, '03', 'h-dead', 'held')
        w['actors']['03']['alive'] = False
        w['history_loss_log'] = [
            {'kind': 'archive_lost', 'holder_kind': 'institution',
             'holder': 'a', 'period': 12},
            {'kind': 'belief_lost', 'holder_kind': 'person',
             'holder': '09', 'period': 12, 'hypotheses': []}]
        out = rx.formation_sweep(w, fake_rng, FakeLog(), Api())
        # 3 archive members; only the living holder of a held
        # hypothesis gains teacher_lost (A1/A2/A6).
        self.assertEqual(out['losses'], 4)
        entries = rx.experience_of(w, '02')
        archive = [x for x in entries if x['kind'] == 'archive_lost']
        teacher = [x for x in entries if x['kind'] == 'teacher_lost']
        # A1: the experience is dated by the loss row's own period,
        # not by the ingestion period (31).
        self.assertEqual(archive[0]['period'], 12)
        self.assertEqual(teacher[0]['period'], 12)
        # A3: refs name the source instead of being empty.
        self.assertEqual(archive[0]['refs'], ['a'])
        self.assertEqual(teacher[0]['refs'], ['09'])
        # A6: only the still-held hypothesis is listed.
        self.assertEqual(teacher[0]['detail']['hypotheses'], ['h-held'])
        # A2: the dead holder gained nothing.
        self.assertEqual(rx.experience_of(w, '03'), [
            x for x in rx.experience_of(w, '03')
            if x['kind'] == 'archive_lost'])

    def test_lifecycle_refs(self):
        w = rx_world()
        g = w['institutions']['a']
        g['status'] = 'dissolved'
        g['closed'] = w['period'] + 1
        g['close_reason'] = 'no_contributors'
        rx.formation_sweep(w, fake_rng, FakeLog(), Api())
        entry = rx.experience_of(w, '02')[0]
        self.assertEqual(entry['kind'], 'dissolved')
        self.assertEqual(entry['refs'], ['a'])


class CausalGet(unittest.TestCase):
    def test_get_returns_a_copy(self):
        w = {'seed': 1, co.FIELD: {'records': {
            'k': {'id': 'k', 'delta': 5, 'nested': {'x': 1}}}}}
        rec = co.get(w, 'k')
        rec['delta'] = -99
        rec['nested']['x'] = 2
        stored = w[co.FIELD]['records']['k']
        self.assertEqual(stored['delta'], 5)
        self.assertEqual(stored['nested']['x'], 1)

    def test_effective_ids_excludes_zero_delta(self):
        w = {'seed': 1, co.FIELD: {'records': {
            'a': {'delta': 3}, 'b': {'delta': 0}, 'c': {'delta': -2}}}}
        self.assertEqual(co.effective_ids(w, ['a', 'b', 'c']),
                         ['a', 'c'])


def attribution_row(actor, draw_key, intensity=1.0):
    return {'actor': actor, 'context': {'activity': 'work'},
            'id': 'row:' + draw_key, 'draw_key': draw_key,
            'intensity': intensity, 'emotion': '喜び'}


class AttributionSeed(unittest.TestCase):
    def test_seed_changes_attribution_draws(self):
        coeff = [0.1] * 7
        targets = {}
        for seed in (1, 2):
            w = {'seed': seed, 'period': 0,
                 'actors': {'a': {'location': 'here'}}}
            seen = []
            for i in range(24):
                row = attribution_row('a', f'key-{i}')
                attribution.ingest(w, row, coeff)
                seen.append(row['attributed_to'])
            targets[seed] = seen
        self.assertNotEqual(targets[1], targets[2])

    def test_fully_decayed_entries_are_pruned_on_ingest(self):
        w = {'seed': 1, 'period': 0,
             'actors': {'a': {'location': 'here'}}}
        coeff = [0.1] * 7
        attribution.ingest(w, attribution_row('a', 'old'), coeff)
        self.assertTrue(w['attributions']['a'])
        w['period'] = 400  # decay .94**400 << 1e-6 in every component
        attribution.ingest(w, attribution_row('a', 'new'), coeff)
        # Only the freshly updated target can remain.
        self.assertEqual(len(w['attributions']['a']), 1)


class PracticeNetworkTransfers(unittest.TestCase):
    def world(self):
        w = e.init(42, 44)
        e.begin(w)
        a, b = '01', '02'
        inst.found(w, a, 'g', dict(op='organize',
                                   kind='practice_network',
                                   practice='rest', dues_cents=0),
                   e.log)
        g = w['institutions']['g']
        g['members'] = [a, b]
        for k in (a, b):
            actor = w['actors'][k]
            actor['hours'] = 100
            actor['finances']['annual_expenses'] = 0
            actor['observed_contacts'] = [
                {'period': w['period'], 'activity': 'rest',
                 'peer': b if k == a else a}]
        return w, g, a, b

    def test_capped_preference_is_not_a_transfer(self):
        w, g, a, b = self.world()
        for k in (a, b):
            w['actors'][k]['preferences']['rest'] = 1.0
        inst.run(w, e.pay, e.log, e.rng, e.live)
        row = g['history'][-1]
        # D2: no preference moved, so no realized transfer is
        # recorded (before the fix this row read transfers == 2
        # and masked the institution in dissatisfied()).
        self.assertEqual(row['transfers'], 0)
        self.assertEqual(row['distributed'], 0)

    def test_real_preference_gain_is_a_transfer(self):
        w, g, a, b = self.world()
        for k in (a, b):
            w['actors'][k]['preferences']['rest'] = 0.5
        inst.run(w, e.pay, e.log, e.rng, e.live)
        row = g['history'][-1]
        self.assertEqual(row['transfers'], 2)
        self.assertAlmostEqual(
            w['actors'][a]['preferences']['rest'], 0.525)


class OriginActorCheck(unittest.TestCase):
    def test_verify_origins_rejects_rewritten_actor(self):
        import adaptive
        import tempfile
        from pathlib import Path
        w = e.init(42, 44)
        e.begin(w)
        q = {'id': '1:01', 'actor': '01', 'period': w['period'],
             'status': 'pending', 'view': {'profile': 'x'}}
        w['requests'] = [q]
        with tempfile.TemporaryDirectory() as root:
            adaptive.capture(root, w, None, [q])
            self.assertEqual(adaptive.origin(root, q)['period'],
                             w['period'])
            forged = dict(q, actor='02')
            with self.assertRaises(ValueError):
                adaptive.origin(root, forged)


class HybridInheritanceAndMembership(unittest.TestCase):
    def world(self):
        import emotion_evolution as ee
        import structural_evolution as se
        w = e.init(42, 44)
        w['social_dynamics_version'] = 1
        se.configure(w)
        ee.configure(w, True)
        e.begin(w)
        return w, ee

    def person(self, w, actor_id, parents=None):
        w['actors'][actor_id] = {
            'id': actor_id, 'type': 'person', 'alive': True,
            'age': 30, 'location': 'site-a', 'preferences': {},
            'origin': 'descendant', 'finances': {'cash': 0.0}}
        if parents:
            w['actors'][actor_id]['parents'] = list(parents)

    def test_child_inherits_hybrid_labels_from_both_parents(self):
        # H10: extra_labels must not depend on which parent is
        # listed first.
        rows = []
        for parents in (['p1', 'p2'], ['p2', 'p1']):
            w, ee = self.world()
            self.person(w, 'p1')
            self.person(w, 'p2')
            self.person(w, 'kid', parents=parents)
            state = w['emotion_evolution']
            import affect_dynamics as dynamics
            vector = [0.25] * len(dynamics.DIMS)
            for label, bearer in (('不安×恥', 'p1'), ('喜び×怒り', 'p2')):
                state['children'][label] = {
                    'parents': label.split('×'), 'bearer': bearer,
                    'vector': list(vector),
                    'born_period': w['period'] + 1}
                row = ee.ensure_row(w, bearer, fake_rng)
                row['m2'][label] = list(vector)
                row['extra_labels'].append(label)
            rows.append(ee.inherit_row(w, 'kid', fake_rng))
        self.assertEqual(set(rows[0]['extra_labels']),
                         {'不安×恥', '喜び×怒り'})
        self.assertEqual(set(rows[0]['extra_labels']),
                         set(rows[1]['extra_labels']))

    def test_closed_institution_membership_not_counted(self):
        # H13: sender_weight commitment counts current (active)
        # memberships only.
        w, ee = self.world()
        self.person(w, 'a')
        w['institutions'] = {
            'open': {'status': 'active', 'members': ['a']},
            'gone': {'status': 'dissolved', 'members': ['a']}}
        self.assertEqual(ee._membership_count(w, 'a'), 1)


if __name__ == '__main__':
    unittest.main()
