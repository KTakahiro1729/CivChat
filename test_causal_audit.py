import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'tools'))

import causal_audit
import history_base as hb


def world():
    """Small world exercising every audit branch.

    Institution 'a' has three motions (one bare fallback, two reasoned
    endogenous, one a follow-up on a seen field). The record layer is
    on: one sound motion ref, one dangling motion ref, one decision
    record, and one hypothesis carrying a convertible learning ref and
    an unconvertible one.
    """
    w = {
        'period': 5,
        'event_seq': 10,
        'events': [{'id': 3, 'period': 2, 'kind': 'x'}],
        'institutions': {
            'a': {'status': 'active', 'origin': 'founded',
                  'history': [{'period': 4, 'contributors': 2}],
                  'motions': [
                      {'field': 'dues', 'value': 5, 'actor': '01',
                       'origin': 'ordinary', 'period': 4,
                       'status': 'passed', 'yes': 3, 'no': 1},
                      {'field': 'dues', 'value': 2, 'actor': '02',
                       'origin': 'ordinary:low_participation', 'period': 4,
                       'status': 'rejected', 'yes': 1, 'no': 3},
                      {'field': 'vote_threshold', 'value': 0.6,
                       'actor': '01',
                       'origin': 'ordinary:contested_decisions',
                       'period': 5, 'status': 'pending'},
                  ]},
            'b': {'status': 'dissolved', 'origin': 'split',
                  'history': [],
                  'close_evidence': {'rule': 'inactive_members'},
                  'motions': []},
        },
        'actors': {
            '01': {'alive': True, 'parents': ['x', 'y']},
            '02': {'alive': False},
        },
        'affect_state': {'01': {}},
        'phenomena': {'items': {'p1': {}}, 'active': ['p1'],
                      'latent_causes': {}, 'derived': {},
                      'counterparts': {}},
        'quasi_parameter_history': {1: {}, 2: {}},
    }
    hb.configure(w, True)
    hb.record_motion_refs(w, 'a:M1', [hb.history_ref('a', 4)])
    hb.record_motion_refs(w, 'a:M2', [hb.motion_ref('a:M99')])
    w['decision_records'] = [
        {'institution': 'a', 'motion': 'a:M1', 'period': 4,
         'refs': [hb.history_ref('a', 4)]},
    ]
    w['beliefs'] = {'01': {'hypotheses': {
        'hyp:01:2:1': {'created_season': 2,
                       'refs': [{'id': 3, 'kind': 'evidence'},
                                {'id': 1, 'kind': 'nonsense'}]}}}}
    return w


class RecordLayerTests(unittest.TestCase):
    def test_active_layer_counts(self):
        layer = causal_audit.audit_record_layer(world())
        self.assertTrue(layer['active'])
        self.assertEqual(layer['decision_records'], 1)
        self.assertEqual(layer['motions_with_refs'], 2)
        self.assertEqual(layer['hypotheses'], 1)
        self.assertEqual(layer['learning_refs'], 2)
        self.assertEqual(layer['learning_refs_unconvertible'], 1)

    def test_dangling_ref_is_reported(self):
        layer = causal_audit.audit_record_layer(world())
        self.assertEqual(layer['ref_error_total'], 1)
        self.assertIn('motion ref target does not exist', layer['ref_errors'])

    def test_motion_refs_judged_at_motion_period_not_current_period(self):
        # Review 92: motion a:M1 was made at period 4 and references
        # an event dated period 10. At the world's current period
        # (30) that is no longer a future ref, but it was one when
        # the motion was made, so the audit must report it.
        w = world()
        w['period'] = 30
        w['events'] = [{'id': 3, 'period': 10, 'kind': 'x'}]
        w['motion_refs']['a:M1'] = [hb.event_ref(3, 'evidence')]
        layer = causal_audit.audit_record_layer(w)
        self.assertIn('event ref points to a later period',
                      layer['ref_errors'])

    def test_inactive_layer_is_reported_not_scored(self):
        w = world()
        hb.configure(w, False)
        w.pop('motion_refs')
        w.pop('decision_records')
        w.pop('beliefs')
        layer = causal_audit.audit_record_layer(w)
        self.assertFalse(layer['active'])
        self.assertEqual(layer['refs_checked'], 0)
        self.assertEqual(layer['ref_error_total'], 0)


class MotionTests(unittest.TestCase):
    def test_origin_split(self):
        motions = causal_audit.audit_motions(world())
        self.assertEqual(motions['total'], 3)
        self.assertEqual(motions['bare_ordinary'], 1)
        self.assertEqual(motions['reasoned_endogenous'], 2)
        self.assertEqual(motions['other_origin'], 0)

    def test_followups_and_margins(self):
        motions = causal_audit.audit_motions(world())
        self.assertEqual(motions['followup_motions_on_seen_field'], 1)
        self.assertEqual(motions['max_same_field_run'], 2)
        self.assertEqual(motions['vote_margins']['passed']['mean_yes_share'],
                         0.75)
        self.assertEqual(motions['vote_margins']['rejected']['mean_yes_share'],
                         0.25)


class InstitutionAndPopulationTests(unittest.TestCase):
    def test_institutions(self):
        inst = causal_audit.audit_institutions(world())
        self.assertEqual(inst['total'], 2)
        self.assertEqual(inst['statuses'], {'active': 1, 'dissolved': 1})
        self.assertEqual(inst['with_close_evidence'], 1)
        self.assertEqual(inst['history_entries'], 1)

    def test_population(self):
        pop = causal_audit.audit_population_and_phenomena(world())
        self.assertEqual(pop['actors'], 2)
        self.assertEqual(pop['actors_alive'], 1)
        self.assertEqual(pop['actors_with_parents_recorded'], 1)
        self.assertEqual(pop['phenomena_items'], 1)
        self.assertEqual(pop['quasi_parameter_history_periods'], 2)


if __name__ == '__main__':
    unittest.main()
