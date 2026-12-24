"""Q6 #4 connection tests (--rule-outcome-feedback, default off).

causal_outcome results reach three readers only behind the switch:
the actor's experience field and memories (season-end formation),
affect observation (innovation_attempt rate, GOOD/BAD palette by
achieved), and emergence evidence (rule_outcome field, vector
caution floor on a latest failure). Flag-off equality of whole
trajectories is checked via tools/flag_baseline (the new
'rule_outcome_feedback' configuration plus the unchanged existing
configurations).
"""
import random
import unittest

import emergence
import emotions as em
import engine as e
import learning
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


def make_world(feedback):
    w = e.init(42, 44)
    learning.configure(w, True)
    rx.configure(w, True)
    if feedback:
        rx.configure_feedback(w, True)
    w['emotion_version'] = 1
    e.begin(w)
    w['period'] = 30
    return w


def log_outcome(w, achieved, actor='01', peer='02'):
    return e.log(w, 'causal_outcome', actor=actor, innovation='inv1',
                 rule='rule1', peer=peer, magnitudes={'x': 1},
                 achieved=achieved)


class FlagOff(unittest.TestCase):
    def test_no_formation_no_affect_no_evidence_field(self):
        w = make_world(feedback=False)
        before = list(w['actors']['01'].get('memories', []))
        for _ in range(50):
            log_outcome(w, True)
        out = rx.formation_sweep(w, fake_rng, FakeLog(), Api())
        self.assertNotIn('causal_outcomes', out)
        self.assertEqual(rx.experience_of(w, '01'), [])
        self.assertEqual(w['actors']['01'].get('memories', []), before)
        self.assertFalse(w.get('emotion_records'))
        self.assertNotIn('pending_causal_outcomes',
                         w['rule_experience_state'])
        ev = emergence.evidence(w['actors']['01'], w['period'], w, '01')
        self.assertNotIn('rule_outcome', ev)
        d = rx.disposition(w, '01')
        self.assertEqual(d['causal_outcomes'], 0)
        self.assertIsNone(d['causal_achieved_share'])


class FormationAndMemory(unittest.TestCase):
    def test_actor_only_rewards_and_dedup(self):
        w = make_world(feedback=True)
        log_outcome(w, True)
        log_outcome(w, False)
        out = rx.formation_sweep(w, fake_rng, FakeLog(), Api())
        self.assertEqual(out['causal_outcomes'], 2)
        entries = rx.experience_of(w, '01')
        self.assertEqual([x['kind'] for x in entries],
                         ['causal_outcome', 'causal_outcome'])
        self.assertEqual([x['detail']['achieved'] for x in entries],
                         [True, False])
        self.assertEqual(rx.experience_of(w, '02'), [])
        memories = [m for m in w['actors']['01']['memories']
                    if m['activity'] == 'causal_rule']
        self.assertEqual([m['reward'] for m in memories], [0.75, 0.25])
        # A second sweep forms nothing twice.
        out2 = rx.formation_sweep(w, fake_rng, FakeLog(), Api())
        self.assertEqual(out2['causal_outcomes'], 0)
        self.assertEqual(len(rx.experience_of(w, '01')), 2)
        d = rx.disposition(w, '01')
        self.assertEqual(d['causal_outcomes'], 2)
        self.assertEqual(d['causal_achieved_share'], 0.5)

    def test_same_event_id_queued_once(self):
        w = make_world(feedback=True)
        event = log_outcome(w, True)
        self.assertFalse(rx.note_causal_outcome(w, event))
        out = rx.formation_sweep(w, fake_rng, FakeLog(), Api())
        self.assertEqual(out['causal_outcomes'], 1)


class Affect(unittest.TestCase):
    def test_palette_and_participants(self):
        self.assertEqual(
            em.palette({'kind': 'causal_outcome', 'achieved': True}),
            em.GOOD)
        self.assertEqual(
            em.palette({'kind': 'causal_outcome', 'achieved': False}),
            em.BAD)
        w = make_world(feedback=True)
        event = {'kind': 'causal_outcome', 'actor': '01', 'peer': '02'}
        self.assertEqual(em.participants(w, event), [('01', 'actor')])

    def test_rows_for_actor_only(self):
        w = make_world(feedback=True)
        for _ in range(300):
            log_outcome(w, True)
        rows = w['emotion_records'].get('01', [])
        self.assertGreater(len(rows), 0)
        self.assertTrue(all(r['context']['kind'] == 'causal_outcome'
                            for r in rows))
        self.assertFalse(w['emotion_records'].get('02'))


class EmergenceEvidence(unittest.TestCase):
    def test_rule_outcome_field_and_caution_floor(self):
        w = make_world(feedback=True)
        log_outcome(w, True)
        rx.formation_sweep(w, fake_rng, FakeLog(), Api())
        ev = emergence.evidence(w['actors']['01'], w['period'], w, '01')
        self.assertEqual(ev['rule_outcome']['achieved'], True)
        self.assertEqual(ev['rule_outcome']['count'], 1)
        self.assertNotIn('caution', emergence.vector(ev))
        log_outcome(w, False)
        rx.formation_sweep(w, fake_rng, FakeLog(), Api())
        ev = emergence.evidence(w['actors']['01'], w['period'], w, '01')
        self.assertEqual(ev['rule_outcome']['achieved'], False)
        self.assertEqual(ev['rule_outcome']['count'], 2)
        self.assertEqual(emergence.vector(ev)['caution'], 0.4)
        # a['evidence'] (the mining store) is never written here.
        self.assertEqual(w['actors']['01'].get('evidence', []), [])


if __name__ == '__main__':
    unittest.main()
