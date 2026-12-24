"""N10 (institution slot expression) tests.

Acceptance (plan section 1.7, unit N10): the five presets
reproduce the existing kinds (the representation-level trajectory
gate: dues requirement and preference key derived from each preset
match the rules the execution paths actually apply); an irregular
configuration from section 8.7 can be composed; Scope and
membership are set independently. Trajectory equality of the flag
itself is checked via tools/flag_baseline ('institution_slots').
"""
import unittest

import governance as gov
import institution_slots as slots
import institutions as inst


class PresetsReproduceKinds(unittest.TestCase):
    def test_all_five_kinds_present(self):
        self.assertEqual(slots.preset_names(),
                         sorted(inst.KINDS))

    def test_dues_requirement_matches_founding_rule(self):
        # institutions.found rejects zero dues exactly for the pool
        # kinds (mutual_aid, research_pool).
        for kind in inst.KINDS:
            view = slots.legacy_view(slots.preset(kind))
            self.assertEqual(view['dues_required'],
                             kind in ('mutual_aid', 'research_pool'),
                             kind)

    def test_preference_key_matches_governance(self):
        actor = {'preferences': {'aid': 0.11, 'research': 0.22,
                                 'learn': 0.33, 'care': 0.44},
                 'solidarity': 0.5}
        for kind in inst.KINDS:
            expected = gov.preference(actor, kind,
                                      'care' if kind == 'practice_network'
                                      else None)
            view = slots.legacy_view(slots.preset(kind))
            key = view['preference_key']
            value = actor['preferences'][
                'care' if key == 'practice' else key]
            self.assertEqual(value, expected, kind)

    def test_describe_fills_practice(self):
        g = {'kind': 'practice_network', 'practice': 'care'}
        expression = slots.describe({}, g)
        self.assertTrue(slots.validate(expression))
        self.assertEqual(
            expression['resources']['params']['practice'], 'care')


class IrregularConfiguration(unittest.TestCase):
    def test_section_87_style_composition(self):
        # Section 8.7's irregular example, in slot terms: an
        # institution that levies only time, archives only failure
        # records, and binds nobody outside its site.
        expression = {
            'membership': {'choice': 'residents', 'params': {}},
            'procedure': {'choice': 'lottery_rotation', 'params': {}},
            'resources': {'choice': 'levy_time_only',
                          'params': {'dues_required': False}},
            'records': {'choice': 'failures_only', 'params': {}},
            'enforcement': {'choice': 'none', 'params': {}},
            'scope': {'kind': 'site'},
        }
        self.assertTrue(slots.validate(expression))

    def test_scope_and_membership_are_independent(self):
        base = slots.preset('mutual_aid')
        variant = slots.preset('mutual_aid')
        variant['scope'] = {'kind': 'all'}
        variant['membership'] = {'choice': 'descendants_only',
                                 'params': {}}
        self.assertTrue(slots.validate(base))
        self.assertTrue(slots.validate(variant))
        self.assertNotEqual(base['scope'], variant['scope'])
        self.assertNotEqual(base['membership'], variant['membership'])
        # Changing one leaves the other untouched.
        self.assertEqual(variant['resources'], base['resources'])

    def test_invalid_expressions_rejected(self):
        good = slots.preset('mutual_aid')
        missing = {k: v for k, v in good.items() if k != 'scope'}
        self.assertFalse(slots.validate(missing))
        bad_scope = slots.preset('mutual_aid')
        bad_scope['scope'] = {'kind': 'everyone'}
        self.assertFalse(slots.validate(bad_scope))
        bad_choice = slots.preset('mutual_aid')
        bad_choice['resources'] = {'choice': '', 'params': {}}
        self.assertFalse(slots.validate(bad_choice))


class Relations(unittest.TestCase):
    def test_record_and_read_back(self):
        w = {'period': 0, 'institutions': {'a': {}, 'b': {}}}
        slots.configure(w, True)
        self.assertTrue(slots.record_relation(w, 'a', 'b',
                                              'recognizes'))
        self.assertTrue(slots.record_relation(w, 'b', 'a', 'priority',
                                              note='dues first'))
        self.assertEqual(len(slots.relations(w)), 2)
        self.assertEqual(len(slots.relations(w, 'a')), 2)
        self.assertFalse(slots.record_relation(w, 'a', 'zzz',
                                               'recognizes'))

    def test_relations_returns_copies(self):
        # U-44: mutating a returned row must not rewrite the stored
        # relation record.
        w = {'period': 0, 'institutions': {'a': {}, 'b': {}}}
        slots.configure(w, True)
        self.assertTrue(slots.record_relation(w, 'a', 'b', 'recognizes'))
        rows = slots.relations(w)
        rows[0]['kind'] = 'priority'
        rows.append({'a': 'x', 'b': 'y', 'kind': 'priority',
                     'note': '', 'period': 1})
        stored = slots.relations(w)
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]['kind'], 'recognizes')

    def test_flag_off_records_nothing(self):
        w = {'period': 0, 'institutions': {'a': {}, 'b': {}}}
        self.assertFalse(slots.record_relation(w, 'a', 'b',
                                               'recognizes'))
        self.assertNotIn('institution_relations', w)


if __name__ == '__main__':
    unittest.main()
