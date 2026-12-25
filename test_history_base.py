import unittest

import history_base as hb


def world():
    return {
        'period': 5,
        'event_seq': 10,
        'events': [{'id': 3, 'period': 2, 'kind': 'x'},
                   {'id': 9, 'period': 5, 'kind': 'y'}],
        'institutions': {
            'a': {'motions': [
                {'field': 'dues', 'value': 5, 'actor': '01',
                 'origin': 'ordinary', 'period': 3, 'status': 'passed'},
                {'field': 'dues', 'value': 7, 'actor': '02',
                 'origin': 'ordinary', 'period': 5, 'status': 'pending'}],
                'history': [{'period': 4, 'contributors': 2}]},
        },
        'beliefs': {'01': {'hypotheses': {
            'hyp:01:2:1': {'created_season': 2}}}},
    }


class FlagTests(unittest.TestCase):
    def test_default_off_and_configure(self):
        w = {}
        self.assertFalse(hb.enabled(w))
        hb.configure(w, True)
        self.assertTrue(hb.enabled(w))
        self.assertEqual(w['history_record_version'], hb.VERSION)
        hb.configure(w, False)
        self.assertFalse(hb.enabled(w))
        self.assertNotIn('history_record_version', w)

    def test_configure_rejects_non_bool(self):
        for bad in (1, 0, 'yes', None):
            with self.assertRaises(ValueError):
                hb.configure({}, bad)


class RefShapeTests(unittest.TestCase):
    def test_make_ref_and_lineage(self):
        ref = hb.event_ref(3, 'evidence')
        self.assertEqual(ref, {'target_kind': 'event', 'target': 3,
                               'type': 'evidence', 'lineage': 'epistemic'})
        ref = hb.motion_ref('a:M1')
        self.assertEqual(ref['type'], 'precedent')
        self.assertEqual(ref['lineage'], 'normative')
        ref = hb.make_ref('event', 3, 'cause', weight=0.5, path='own')
        self.assertIsNone(ref['lineage'])
        self.assertEqual(ref['weight'], 0.5)

    def test_make_ref_rejects_unknown(self):
        with self.assertRaises(ValueError):
            hb.make_ref('event', 1, 'nonsense')
        with self.assertRaises(ValueError):
            hb.make_ref('nonsense', 1, 'evidence')

    def test_evidence_ref_keeps_id_forms_apart(self):
        # An int evidence id is an event id; a string id is a learning
        # experience (a mining trial's original), not an event. The
        # string form used to be recorded as an event ref and failed
        # shape validation in a --history-records world (2026-12-25).
        self.assertEqual(hb.evidence_ref(7),
                         {'target_kind': 'event', 'target': 7,
                          'type': 'evidence', 'lineage': 'epistemic'})
        ref = hb.evidence_ref('orig-1')
        self.assertEqual(ref, {'target_kind': 'experience',
                               'target': 'orig-1', 'type': 'evidence',
                               'lineage': 'epistemic'})
        hb.validate_ref_shape(ref)
        for bad in ('', None, 1.5, True):
            with self.assertRaises(ValueError):
                hb.evidence_ref(bad)
        with self.assertRaises(ValueError):
            hb.validate_ref_shape({'target_kind': 'experience',
                                   'target': 7, 'type': 'evidence',
                                   'lineage': 'epistemic'})

    def test_from_learning_ref_string_id_is_experience(self):
        ref = hb.from_learning_ref({'id': 'orig-1', 'kind': 'evidence'})
        self.assertEqual(ref['target_kind'], 'experience')
        self.assertEqual(ref['target'], 'orig-1')
        hb.validate_ref_shape(ref)

    def test_experience_ref_soundness_and_unverifiable(self):
        w = world()
        w['mining_lab'] = {'trials': [
            {'original': 'orig-1', 'period': 3},
            {'original': 'orig-2', 'period': 9}]}
        self.assertEqual(
            hb.check_refs(w, [hb.evidence_ref('orig-1')], 5), [])
        self.assertEqual(hb.ref_unverifiable(w, hb.evidence_ref('orig-1')),
                         [])
        # A trial dated after the ref is a future ref.
        self.assertTrue(hb.check_refs(w, [hb.evidence_ref('orig-2')], 5))
        # A target in no registry is unverifiable, not an error.
        ref = hb.evidence_ref('orig-unknown')
        self.assertEqual(hb.check_refs(w, [ref], 5), [])
        self.assertTrue(hb.ref_unverifiable(w, ref))

    def test_from_learning_ref(self):
        self.assertEqual(
            hb.from_learning_ref({'id': 7, 'kind': 'caused_by'}),
            {'target_kind': 'event', 'target': 7, 'type': 'cause',
             'lineage': None, 'path': 'own'})
        ref = hb.from_learning_ref({'id': 'hyp:1', 'kind': 'belief'})
        self.assertEqual(ref['target_kind'], 'hypothesis')
        self.assertEqual(ref['type'], 'belief')
        with self.assertRaises(ValueError):
            hb.from_learning_ref({'id': 1, 'kind': 'mystery'})

    def test_validate_ref_shape(self):
        hb.validate_ref_shape(hb.event_ref(1, 'evidence'))
        with self.assertRaises(ValueError):
            hb.validate_ref_shape({'target_kind': 'event', 'target': 1,
                                   'type': 'evidence', 'lineage': 'normative'})
        with self.assertRaises(ValueError):
            hb.validate_ref_shape({'target_kind': 'event', 'target': 1,
                                   'type': 'evidence',
                                   'lineage': 'epistemic', 'extra': 1})

    def test_validate_ref_shape_target(self):
        base = {'type': 'evidence', 'lineage': 'epistemic'}
        with self.assertRaises(ValueError):
            hb.validate_ref_shape({'target_kind': 'event', **base})
        with self.assertRaises(ValueError):
            hb.validate_ref_shape({'target_kind': 'event', 'target': '3',
                                   **base})
        with self.assertRaises(ValueError):
            hb.validate_ref_shape({'target_kind': 'event', 'target': True,
                                   **base})
        with self.assertRaises(ValueError):
            hb.validate_ref_shape({'target_kind': 'motion', 'target': None,
                                   'type': 'precedent',
                                   'lineage': 'normative'})
        with self.assertRaises(ValueError):
            hb.validate_ref_shape({'target_kind': 'history', 'target': 42,
                                   **base})
        with self.assertRaises(ValueError):
            hb.validate_ref_shape({'target_kind': 'obligation',
                                   'target': 7, **base})
        with self.assertRaises(ValueError):
            hb.validate_ref_shape({'target_kind': 'hypothesis',
                                   'target': None, 'type': 'belief',
                                   'lineage': 'epistemic'})
        hb.validate_ref_shape({'target_kind': 'hypothesis', 'target': 12,
                               'type': 'belief', 'lineage': 'epistemic'})


class MotionIdTests(unittest.TestCase):
    def test_ids_and_find(self):
        w = world()
        self.assertEqual(hb.motion_id('a', 0), 'a:M1')
        self.assertEqual(hb.motion_id('a', 1), 'a:M2')
        rid, index, row = hb.find_motion(w, 'a:M2')
        self.assertEqual((rid, index), ('a', 1))
        self.assertEqual(row['value'], 7)
        self.assertIsNone(hb.find_motion(w, 'a:M3'))
        self.assertIsNone(hb.find_motion(w, 'zzz:M1'))
        self.assertIsNone(hb.find_motion(w, 'a:Mx'))

    def test_record_and_read_motion_refs(self):
        w = world()
        refs = [hb.history_ref('a', 4)]
        hb.record_motion_refs(w, 'a:M2', refs)
        self.assertEqual(hb.motion_refs(w, 'a:M2'), refs)
        self.assertEqual(hb.motion_refs(w, 'a:M1'), [])
        self.assertEqual(hb.all_recorded_refs(w), refs)


class SoundnessTests(unittest.TestCase):
    def test_sound_refs(self):
        w = world()
        self.assertEqual(hb.check_refs(w, [hb.event_ref(3, 'evidence')], 5), [])
        self.assertEqual(hb.check_refs(w, [hb.motion_ref('a:M1')], 5), [])
        self.assertEqual(hb.check_refs(w, [hb.history_ref('a', 4)], 5), [])
        self.assertEqual(
            hb.check_refs(w, [hb.make_ref('hypothesis', 'hyp:01:2:1',
                                          'belief')], 5), [])

    def test_future_and_dangling_refs(self):
        w = world()
        self.assertTrue(hb.check_refs(w, [hb.event_ref(11, 'evidence')], 5))
        self.assertTrue(hb.check_refs(w, [hb.event_ref(9, 'evidence')], 4))
        self.assertTrue(hb.check_refs(w, [hb.motion_ref('a:M9')], 5))
        self.assertTrue(hb.check_refs(w, [hb.motion_ref('a:M2')], 4))
        self.assertTrue(hb.check_refs(w, [hb.history_ref('a', 3)], 5))
        self.assertTrue(hb.check_refs(w, [hb.history_ref('nope', 1)], 5))
        self.assertTrue(hb.check_refs(
            w, [hb.make_ref('hypothesis', 'hyp:zzz', 'belief')], 5))

    def test_malformed_refs_report_instead_of_raising(self):
        w = world()
        bad_refs = [
            {'target_kind': 'motion', 'target': None,
             'type': 'precedent', 'lineage': 'normative'},
            {'target_kind': 'history', 'target': 42,
             'type': 'evidence', 'lineage': 'epistemic'},
            {'target_kind': 'event',
             'type': 'evidence', 'lineage': 'epistemic'},
            {'target_kind': 'obligation', 'target': 7,
             'type': 'evidence', 'lineage': 'epistemic'},
        ]
        for ref in bad_refs:
            errors = hb.check_refs(w, [ref], 5)
            self.assertTrue(errors)
            self.assertIn('malformed ref', errors[0])
        self.assertIsNone(hb.find_motion(w, None))
        self.assertIsNone(hb.find_motion(w, 42))

    def test_rotated_out_event_ref_is_unverifiable_not_sound(self):
        w = world()
        # Event 5 is within event_seq (10) but no longer in memory.
        ref = hb.event_ref(5, 'evidence')
        self.assertEqual(hb.check_refs(w, [ref], 5), [])
        self.assertTrue(hb.ref_unverifiable(w, ref))
        self.assertEqual(hb.unverifiable_refs(w, [ref]),
                         hb.ref_unverifiable(w, ref))
        # An in-memory event is fully verifiable; a dangling one is an
        # error, not an unverifiable.
        self.assertEqual(hb.ref_unverifiable(w, hb.event_ref(3, 'evidence')),
                         [])
        self.assertEqual(hb.ref_unverifiable(w, hb.event_ref(11, 'evidence')),
                         [])

    def test_contract_ref_time_bound_from_due(self):
        w = world()
        w['contracts'] = {'C1': {'id': 'C1', 'due': 100},
                          'C2': {'id': 'C2', 'due': 40},
                          'C3': {'id': 'C3', 'status': 'open'}}
        # Refs are dated in event dating, and the establishing event
        # is dated due - term with term <= 40, so due=100 means the
        # contract was established at period 60..99: it cannot have
        # existed yet at period 5, nor at period 59 (review3 G1 #55;
        # the old bound used the row-creation dating and was one
        # period too lax).
        self.assertTrue(hb.check_refs(
            w, [hb.obligation_ref('C1', 'evidence')], 5))
        self.assertTrue(hb.check_refs(
            w, [hb.obligation_ref('C1', 'evidence')], 59))
        self.assertEqual(hb.check_refs(
            w, [hb.obligation_ref('C1', 'evidence')], 60), [])
        # due=40 may already have existed at period 5 (term up to 40).
        self.assertEqual(hb.check_refs(
            w, [hb.obligation_ref('C2', 'evidence')], 5), [])
        # No due recorded: nothing can be proven, accepted as before.
        self.assertEqual(hb.check_refs(
            w, [hb.obligation_ref('C3', 'evidence')], 5), [])


if __name__ == '__main__':
    unittest.main()
