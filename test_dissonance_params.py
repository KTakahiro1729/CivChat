"""Dissonance detection conditions in world state (N-6 unit 4,
2026-12-25).

rel_theta and min_weight live in w['dissonance']['params'], seeded
with the DEFAULTS values, and their history is recorded through
quasi_parameters as 'dissonance_params'. These tests show: the
seeded values equal the former values, the history records the
values and their changes, a world where dissonance is not enabled
records nothing, a saved state missing param keys is filled in on
configure and detection still works, and values outside the
boundary ranges are rejected.
"""
import unittest

import dissonance as dis
import engine as e
import quasi_parameters as qp
from test_dissonance import FixedApi, adopt, make_world, member_store


class DissonanceParams(unittest.TestCase):
    def test_initial_values_match_defaults(self):
        w, _g = make_world()
        self.assertEqual(w['dissonance']['params'],
                         {'rel_theta': 0.10, 'min_weight': 3.0})
        self.assertEqual(w['dissonance']['params'], dis.DEFAULTS)

    def test_history_records_values_and_changes(self):
        w, _g = make_world()
        qp.record(w)
        self.assertEqual(
            qp.history(w, 'dissonance_params'),
            [(w['period'] + 1, {'rel_theta': 0.10, 'min_weight': 3.0})])
        w['dissonance']['params']['rel_theta'] = 0.25
        w.update(period=w['period'] + 1)
        qp.record(w)
        self.assertEqual(
            qp.changes(w, 'dissonance_params'),
            [(w['period'] + 1,
              {'rel_theta': 0.10, 'min_weight': 3.0},
              {'rel_theta': 0.25, 'min_weight': 3.0})])

    def test_not_recorded_when_disabled(self):
        w = e.init(42, 44)
        qp.record(w)
        self.assertEqual(qp.history(w, 'dissonance_params'), [])
        self.assertNotIn('quasi_parameter_history', w)
        dis.configure(w, True)
        dis.configure(w, False)
        qp.record(w)
        self.assertEqual(qp.history(w, 'dissonance_params'), [])

    def test_missing_keys_filled_in_and_detection_works(self):
        w, g = make_world()
        adopt(w, g, FixedApi())
        store = member_store(w)
        del w['dissonance']['params']['rel_theta']
        del w['dissonance']['params']['min_weight']
        dis.configure(w, True)
        self.assertEqual(w['dissonance']['params'], dis.DEFAULTS)
        self.assertIsNotNone(dis.detect(w, g, 'a', store, '02'))
        del w['dissonance']['params']
        dis.configure(w, True)
        self.assertEqual(w['dissonance']['params'], dis.DEFAULTS)
        self.assertIsNotNone(dis.detect(w, g, 'a', store, '02'))

    def test_existing_values_not_overwritten(self):
        w, _g = make_world()
        w['dissonance']['params']['rel_theta'] = 0.25
        dis.configure(w, True)
        self.assertEqual(w['dissonance']['params']['rel_theta'], 0.25)
        self.assertEqual(w['dissonance']['params']['min_weight'], 3.0)

    def test_out_of_range_values_rejected(self):
        w = e.init(42, 44)
        with self.assertRaises(ValueError):
            dis.configure(w, True, rel_theta=-0.1)
        with self.assertRaises(ValueError):
            dis.configure(w, True, min_weight=0)
        with self.assertRaises(ValueError):
            dis.configure(w, True, min_weight=-1.0)
        with self.assertRaises(ValueError):
            dis.configure(w, True, rel_theta='high')
        with self.assertRaises(ValueError):
            dis.configure(w, True, unknown_param=1.0)
        self.assertNotIn('dissonance_version', w)
        self.assertNotIn('dissonance', w)
        dis.configure(w, True, rel_theta=0, min_weight=0.5)
        self.assertEqual(w['dissonance']['params'],
                         {'rel_theta': 0, 'min_weight': 0.5})


if __name__ == '__main__':
    unittest.main()
