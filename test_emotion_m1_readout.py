"""M1 readout connection tests (2026-12-20, plan section 4 unit
"M1 readout connection").

Acceptance (start declaration, completion conditions 2 and 3):
  - readout on + trait row present: observe's tendencies are the
    row's M1 (the emotion row's disposition_weight is the row value
    for the drawn emotion), and changing one label of the row
    changes that bearer's selection distribution (the category-A
    lever control, on side);
  - readout on + no trait row: output matches the conventional
    seed/preference derivation (fallback), and observe creates no
    row;
  - readout off (evolution on or off): output and RNG consumption
    match the pre-connection behaviour, and the same M1 rewrite
    produces no difference (the lever control, off side);
  - m1_tendencies() is a pure readout: no RNG, no world writes,
    no row creation, and its result is a copy.
"""
import copy
import math
import random
import unittest

import emotion_evolution as ee
import emotions
import engine as e


def fake_rng(w, key):
    return random.Random(f"{w['seed']}:{key}")


def make_world(readout=False, evolution=True):
    w = e.init(42, 44)
    w['emotion_version'] = 1
    emotions.initialize(w)
    if evolution:
        ee.configure(w, True, m1_readout=readout)
    return w


def person(w):
    return next(k for k, a in w['actors'].items()
                if a['type'] == 'person')


def observe_rows(w, k, n=400):
    for _ in range(n):
        e.log(w, 'birth', actor=k)
    return list(w['emotion_records'].get(k, []))


def share(rows, label):
    return sum(1 for r in rows if r['emotion'] == label) / len(rows)


def derived_tendencies(w, k):
    prefs = w['actors'][k].get('preferences', {})
    return emotions._disposition(
        w['seed'], k, e.rng,
        tuple(prefs.get(p, .5) for p in emotions.GROUPS))


def row_signature(rows):
    return [(r['emotion'], r['disposition_weight'], r['intensity'],
             r['sampling_slot']) for r in rows]


def set_row(w, k, value, **overrides):
    row = ee.ensure_row(w, k, fake_rng)
    for label in emotions.ALL:
        row['m1'][label] = value
    row['m1'].update(overrides)
    return row


class ConfigureSwitch(unittest.TestCase):
    def test_switch_stored_and_cleared(self):
        w = e.init(42, 44)
        ee.configure(w, True, m1_readout=True)
        self.assertIs(w['emotion_m1_readout'], True)
        self.assertTrue(ee.m1_readout_enabled(w))
        ee.configure(w, True)
        self.assertNotIn('emotion_m1_readout', w)
        self.assertFalse(ee.m1_readout_enabled(w))
        ee.configure(w, True, m1_readout=True)
        ee.configure(w, False)
        self.assertNotIn('emotion_m1_readout', w)
        self.assertNotIn('emotion_evolution_version', w)


class PureReadout(unittest.TestCase):
    def test_readout_matches_row_and_is_a_copy(self):
        w = make_world(readout=True)
        k = person(w)
        row = set_row(w, k, 0.5, **{'喜び': 0.99})
        before = copy.deepcopy(w['emotion_evolution'])
        got = ee.m1_tendencies(w, k)
        self.assertEqual(got, {label: row['m1'][label]
                               for label in emotions.ALL})
        got['喜び'] = 0.01
        self.assertEqual(row['m1']['喜び'], 0.99)
        self.assertEqual(w['emotion_evolution'], before)

    def test_no_row_and_module_off_return_none(self):
        w = make_world(readout=True)
        k = person(w)
        self.assertIsNone(ee.m1_tendencies(w, k))
        self.assertNotIn(k, w['emotion_evolution']['traits'])
        w_off = make_world(evolution=False)
        self.assertIsNone(ee.m1_tendencies(w_off, person(w_off)))


class ReadoutOn(unittest.TestCase):
    def test_tendencies_are_the_row(self):
        w = make_world(readout=True)
        k = person(w)
        row = set_row(w, k, 0.5, **{'喜び': 0.99, '不安': 0.21})
        rows = observe_rows(w, k, 300)
        self.assertTrue(rows)
        for r in rows:
            self.assertEqual(r['disposition_weight'],
                             round(row['m1'][r['emotion']], 3))

    def test_missing_label_falls_back_to_derivation(self):
        w = make_world(readout=True)
        k = person(w)
        row = set_row(w, k, 0.9)
        del row['m1']['喜び']
        derived = derived_tendencies(w, k)
        rows = observe_rows(w, k)
        joy = [r for r in rows if r['emotion'] == '喜び']
        other = [r for r in rows if r['emotion'] != '喜び']
        self.assertTrue(joy)
        self.assertTrue(other)
        for r in joy:
            self.assertEqual(r['disposition_weight'],
                             round(derived['喜び'], 3))
        for r in other:
            self.assertEqual(r['disposition_weight'], 0.9)

    def test_no_row_falls_back_and_creates_nothing(self):
        w_on = make_world(readout=True)
        w_off = make_world(readout=False)
        k = person(w_on)
        self.assertEqual(person(w_off), k)
        n = 300
        rows_on = observe_rows(w_on, k, n)
        rows_off = observe_rows(w_off, k, n)
        self.assertTrue(rows_on)
        self.assertEqual(row_signature(rows_on), row_signature(rows_off))
        self.assertNotIn(k, w_on['emotion_evolution']['traits'])

    def test_row_equal_to_derivation_matches_off(self):
        # A row still holding its starting values (base_row derives
        # them with the engine RNG) reads back as exactly the
        # conventional tendencies, so on/off trajectories coincide.
        w = make_world(readout=False)
        k = person(w)
        ee.ensure_row(w, k, e.rng)
        w_on = copy.deepcopy(w)
        w_on['emotion_m1_readout'] = True
        n = 300
        rows_on = observe_rows(w_on, k, n)
        rows_off = observe_rows(w, k, n)
        self.assertEqual(row_signature(rows_on), row_signature(rows_off))


class InvalidRowValues(unittest.TestCase):
    """Review item 93: a corrupt stored M1 row must not stop the draw.

    Values that are not finite non-negative numbers keep the derived
    tendency for their label, as a missing label does, and a row whose
    palette weights would all be zero (or not finite in total) falls
    back to the derived tendencies for the palette.
    """

    def test_invalid_value_for_a_label_falls_back_to_derivation(self):
        for bad in (float('nan'), float('inf'), -1.0, 'bad', None, True):
            with self.subTest(bad=repr(bad)):
                w = make_world(readout=True)
                k = person(w)
                set_row(w, k, 0.5, **{'喜び': bad})
                derived = derived_tendencies(w, k)
                rows = observe_rows(w, k, 300)
                joy = [r for r in rows if r['emotion'] == '喜び']
                self.assertTrue(joy)
                for r in joy:
                    self.assertEqual(r['disposition_weight'],
                                     round(derived['喜び'], 3))

    def test_all_zero_row_does_not_stop_the_draw(self):
        w = make_world(readout=True)
        k = person(w)
        set_row(w, k, 0.0)
        derived = derived_tendencies(w, k)
        rows = observe_rows(w, k, 300)
        self.assertTrue(rows)
        ordinary = [r for r in rows if r['sampling_slot'] == 'ordinary']
        self.assertTrue(ordinary)
        for r in ordinary:
            self.assertEqual(r['disposition_weight'],
                             round(derived[r['emotion']], 3))

    def test_palette_total_not_finite_falls_back_to_derivation(self):
        w = make_world(readout=True)
        k = person(w)
        set_row(w, k, 1e308)
        derived = derived_tendencies(w, k)
        rows = observe_rows(w, k, 300)
        self.assertTrue(rows)
        ordinary = [r for r in rows if r['sampling_slot'] == 'ordinary']
        self.assertTrue(ordinary)
        for r in ordinary:
            self.assertEqual(r['disposition_weight'],
                             round(derived[r['emotion']], 3))
            self.assertTrue(math.isfinite(r['disposition_weight']))


class LeverControl(unittest.TestCase):
    """Category-A lever control: one label of M1 rewritten in a
    replicated world. On: the selection moves. Off: it does not."""

    def _pair(self, readout):
        w = make_world(readout=readout)
        k = person(w)
        set_row(w, k, 0.5)
        low = copy.deepcopy(w)
        high = copy.deepcopy(w)
        low['emotion_evolution']['traits'][k]['m1']['喜び'] = 0.01
        high['emotion_evolution']['traits'][k]['m1']['喜び'] = 0.99
        return k, low, high

    def test_lever_on_moves_selection(self):
        k, low, high = self._pair(readout=True)
        rows_low = observe_rows(low, k)
        rows_high = observe_rows(high, k)
        self.assertGreater(share(rows_high, '喜び'),
                           share(rows_low, '喜び') + 0.1)
        for r in rows_high:
            if r['emotion'] == '喜び':
                self.assertEqual(r['disposition_weight'], 0.99)
        for r in rows_low:
            if r['emotion'] == '喜び':
                self.assertEqual(r['disposition_weight'], 0.01)

    def test_lever_off_is_inert(self):
        k, low, high = self._pair(readout=False)
        rows_low = observe_rows(low, k)
        rows_high = observe_rows(high, k)
        self.assertEqual(row_signature(rows_low),
                         row_signature(rows_high))

    def test_evolution_off_is_inert(self):
        w = make_world(readout=False)
        k = person(w)
        set_row(w, k, 0.5, **{'喜び': 0.99})
        n = 300
        rows_with_row = observe_rows(w, k, n)
        w_bare = make_world(evolution=False)
        rows_bare = observe_rows(w_bare, person(w_bare), n)
        self.assertEqual(row_signature(rows_with_row),
                         row_signature(rows_bare))


if __name__ == '__main__':
    unittest.main()
