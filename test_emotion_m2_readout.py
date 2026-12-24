"""M2 readout connection tests (2026-12-20, plan section 4 unit
"M2 readout connection").

Acceptance (start declaration, completion conditions 2 and 3):
  - readout on + trait row present: ingest's base coefficient is
    the row's M2 vector (the resulting affect_state matches the
    value computed from the row), and changing one label's vector
    in the row changes that bearer's affect_state (the category-A
    lever control, on side);
  - the affective_culture concept correction still applies on top
    of the readout base, in the same position as on the species
    vector (composition order);
  - readout on + no trait row / missing label / malformed vector:
    the update matches the conventional species-vector behaviour
    (fallback), and ingest creates no row;
  - readout off (evolution on or off): output matches the
    pre-connection behaviour, and the same M2 rewrite produces no
    difference (the lever control, off side);
  - m2_vector() is a pure readout: no RNG, no world writes, no
    row creation, and its result is a copy.
"""
import copy
import random
import unittest

import affect_dynamics as d
import emotion_evolution as ee
import emotions
import engine as e


def fake_rng(w, key):
    return random.Random(f"{w['seed']}:{key}")


def make_world(readout=False, evolution=True):
    w = e.init(42, 44)
    w['emotion_version'] = 1
    emotions.initialize(w)
    w['affect_dynamics_version'] = 1
    w.setdefault('affect_state', {})
    if evolution:
        ee.configure(w, True, m2_readout=readout)
    return w


def person(w):
    return next(k for k, a in w['actors'].items()
                if a['type'] == 'person')


def make_row(k, emotion='怒り', intensity=1.0, **extra):
    row = dict(actor=k, id='test-row', emotion=emotion,
               intensity=intensity, context={}, interpretation=None)
    row.update(extra)
    return row


def ingest_snapshot(w, k, **kw):
    d.ingest(w, make_row(k, **kw))
    return d.snapshot(w, k)


def expected(vector, intensity=1.0):
    gain = .60 * intensity
    return {dim: d.limit(gain * c, 1.) for dim, c in zip(d.DIMS, vector)}


def set_row(w, k, **vectors):
    row = ee.ensure_row(w, k, fake_rng)
    for label, vector in vectors.items():
        row['m2'][label] = list(vector)
    return row


class ConfigureSwitch(unittest.TestCase):
    def test_switch_stored_and_cleared(self):
        w = e.init(42, 44)
        ee.configure(w, True, m2_readout=True)
        self.assertIs(w['emotion_m2_readout'], True)
        self.assertTrue(ee.m2_readout_enabled(w))
        ee.configure(w, True)
        self.assertNotIn('emotion_m2_readout', w)
        self.assertFalse(ee.m2_readout_enabled(w))
        ee.configure(w, True, m2_readout=True)
        ee.configure(w, False)
        self.assertNotIn('emotion_m2_readout', w)
        self.assertNotIn('emotion_evolution_version', w)

    def test_m1_switch_untouched_by_m2(self):
        w = e.init(42, 44)
        ee.configure(w, True, m1_readout=True, m2_readout=True)
        self.assertIs(w['emotion_m1_readout'], True)
        self.assertIs(w['emotion_m2_readout'], True)
        ee.configure(w, True, m1_readout=True)
        self.assertIs(w['emotion_m1_readout'], True)
        self.assertNotIn('emotion_m2_readout', w)


class PureReadout(unittest.TestCase):
    def test_readout_matches_row_and_is_a_copy(self):
        w = make_world(readout=True)
        k = person(w)
        row = set_row(w, k, **{'怒り': [0.11] * 7})
        before = copy.deepcopy(w['emotion_evolution'])
        got = ee.m2_vector(w, k, '怒り')
        self.assertEqual(got, tuple([0.11] * 7))
        row['m2']['怒り'][0] = 0.99
        self.assertEqual(got[0], 0.11)
        row['m2']['怒り'][0] = 0.11
        self.assertEqual(w['emotion_evolution'], before)

    def test_no_row_missing_label_and_module_off_return_none(self):
        w = make_world(readout=True)
        k = person(w)
        self.assertIsNone(ee.m2_vector(w, k, '怒り'))
        self.assertNotIn(k, w['emotion_evolution']['traits'])
        row = set_row(w, k)
        del row['m2']['怒り']
        self.assertIsNone(ee.m2_vector(w, k, '怒り'))
        w_off = make_world(evolution=False)
        self.assertIsNone(ee.m2_vector(w_off, person(w_off), '怒り'))

    def test_malformed_vector_returns_none(self):
        w = make_world(readout=True)
        k = person(w)
        set_row(w, k, **{'怒り': [0.5, 0.5]})
        self.assertIsNone(ee.m2_vector(w, k, '怒り'))

    def test_malformed_contents_return_none(self):
        # Finding 94: right length is not enough -- string, NaN,
        # infinite, boolean and out-of-range elements are all
        # malformed, so ingest keeps the species vector.
        for bad in ('x', float('nan'), float('inf'), True, 1.5, -1.5, None):
            w = make_world(readout=True)
            k = person(w)
            set_row(w, k, **{'怒り': [0.1] * 6 + [bad]})
            self.assertIsNone(ee.m2_vector(w, k, '怒り'), repr(bad))
        w = make_world(readout=True)
        k = person(w)
        set_row(w, k, **{'怒り': 'abcdefg'})
        self.assertIsNone(ee.m2_vector(w, k, '怒り'))

    def test_child_label_carried_by_row_is_read(self):
        w = make_world(readout=True)
        k = person(w)
        row = set_row(w, k, **{'不安×恥': [0.2] * 7})
        row['extra_labels'].append('不安×恥')
        self.assertEqual(ee.m2_vector(w, k, '不安×恥'), tuple([0.2] * 7))


class ReadoutOn(unittest.TestCase):
    def test_ingest_uses_the_row_vector(self):
        w = make_world(readout=True)
        k = person(w)
        vector = [0.5, -0.5, 0.25, 0.0, 1.0, -1.0, 0.75]
        set_row(w, k, **{'怒り': vector})
        self.assertEqual(ingest_snapshot(w, k), expected(vector))

    def test_no_row_falls_back_and_creates_nothing(self):
        w_on = make_world(readout=True)
        w_off = make_world(readout=False)
        k = person(w_on)
        self.assertEqual(person(w_off), k)
        got_on = ingest_snapshot(w_on, k)
        self.assertEqual(got_on, ingest_snapshot(w_off, k))
        self.assertEqual(got_on, expected(d.VECTORS['怒り']))
        self.assertNotIn(k, w_on['emotion_evolution']['traits'])

    def test_missing_label_and_malformed_fall_back(self):
        for mutate in ('missing', 'malformed'):
            w = make_world(readout=True)
            k = person(w)
            row = set_row(w, k, **{'喜び': [0.9] * 7})
            if mutate == 'missing':
                del row['m2']['怒り']
            else:
                row['m2']['怒り'] = [0.9, 0.9]
            self.assertEqual(ingest_snapshot(w, k),
                             expected(d.VECTORS['怒り']), mutate)

    def test_row_equal_to_species_matches_off(self):
        w_on = make_world(readout=True)
        w_off = make_world(readout=False)
        k = person(w_on)
        ee.ensure_row(w_on, k, fake_rng)
        ee.ensure_row(w_off, k, fake_rng)
        self.assertEqual(ingest_snapshot(w_on, k),
                         ingest_snapshot(w_off, k))

    def test_concept_correction_applies_on_top(self):
        # A concept definition replaces the base, readout or not:
        # with a concept_id the result is computed from the concept
        # vector in both worlds, so the M2 rewrite below the
        # correction does not leak through (composition order).
        def concept_world(readout):
            w = make_world(readout=readout)
            w['affective_culture'] = dict(
                version=1, rates={'emotion': .0001, 'norm': .00001},
                definitions={'C1': dict(kind='emotion', vector=[0.1] * 7)},
                people={}, memory={})
            return w

        w_on = concept_world(True)
        w_off = concept_world(False)
        k = person(w_on)
        set_row(w_on, k, **{'怒り': [-1.0] * 7})
        got_on = ingest_snapshot(w_on, k, concept_id='C1')
        got_off = ingest_snapshot(w_off, k, concept_id='C1')
        self.assertEqual(got_on, got_off)
        self.assertEqual(got_on, expected([0.1] * 7))


class LeverControl(unittest.TestCase):
    """Category-A lever control: one label's M2 vector rewritten
    in a replicated world. On: affect_state moves. Off: it does
    not."""

    def _pair(self, readout):
        w = make_world(readout=readout)
        k = person(w)
        set_row(w, k)
        low = copy.deepcopy(w)
        high = copy.deepcopy(w)
        low['emotion_evolution']['traits'][k]['m2']['怒り'] = [-1.0] * 7
        high['emotion_evolution']['traits'][k]['m2']['怒り'] = [1.0] * 7
        return k, low, high

    def test_lever_on_moves_affect_state(self):
        k, low, high = self._pair(readout=True)
        snap_low = ingest_snapshot(low, k)
        snap_high = ingest_snapshot(high, k)
        self.assertNotEqual(snap_low, snap_high)
        self.assertEqual(snap_low, expected([-1.0] * 7))
        self.assertEqual(snap_high, expected([1.0] * 7))

    def test_lever_off_is_inert(self):
        k, low, high = self._pair(readout=False)
        got_low = ingest_snapshot(low, k)
        self.assertEqual(got_low, ingest_snapshot(high, k))
        self.assertEqual(got_low, expected(d.VECTORS['怒り']))

    def test_evolution_off_is_inert(self):
        w = make_world(readout=False)
        k = person(w)
        set_row(w, k, **{'怒り': [1.0] * 7})
        got = ingest_snapshot(w, k)
        w_bare = make_world(evolution=False)
        self.assertEqual(got, ingest_snapshot(w_bare, person(w_bare)))
        self.assertEqual(got, expected(d.VECTORS['怒り']))


if __name__ == '__main__':
    unittest.main()
