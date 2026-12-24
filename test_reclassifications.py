from copy import deepcopy
import unittest

import reclassifications
import residuals


class Reclassifications(unittest.TestCase):
    def setUp(self):
        self.w = {'period': 4, 'actors': {'a': {'cash': 2}}}
        self.change = {'category': '着想', 'action': '新設', 'labels': ['案']}

    def add_residual(self):
        return residuals.append(self.w, site='creation_gate', kind='deferred',
                                ref={}, reason='未確定', payload={'idea': '案'})

    def test_append_record_and_copies(self):
        self.add_residual()
        basis = {'residual_refs': [0]}
        before = deepcopy(self.w)
        expected = dict(period=4, change=deepcopy(self.change),
                        basis=deepcopy(basis), source='implementation')
        entry = reclassifications.append(
            self.w, change=self.change, basis=basis, source='implementation',
        )
        self.change['labels'].clear()
        basis['residual_refs'].clear()
        self.assertEqual(entry, expected)
        self.assertEqual(self.w, dict(before, reclassification_log=[expected]))

    def test_append_return_value_is_a_copy(self):
        # U-43: mutating the returned entry must not rewrite the
        # stored history.
        entry = reclassifications.append(
            self.w, change=self.change, basis={}, source='gate')
        entry['source'] = 'implementation'
        entry['change']['category'] = '書き換え'
        stored = reclassifications.entries(self.w)
        self.assertEqual(stored[0]['source'], 'gate')
        self.assertEqual(stored[0]['change']['category'], '着想')

    def test_invalid_input_leaves_world_unchanged(self):
        self.add_residual()
        before = deepcopy(self.w)
        for overrides in (
            {'source': 'other'}, {'change': []},
            {'change': {'action': '新設'}}, {'change': {'category': '着想'}},
            {'change': dict(self.change, action=1)}, {'basis': []},
            *({'basis': {'residual_refs': refs}}
              for refs in ([-1], [1], [0.0], [False], (0,), None)),
        ):
            with self.subTest(overrides=overrides):
                args = dict(change=self.change, source='gate')
                args.update(overrides)
                with self.assertRaises(ValueError):
                    reclassifications.append(self.w, **args)
                self.assertEqual(self.w, before)

    def test_readers_filter_and_copy(self):
        self.assertEqual(reclassifications.entries(self.w), [])
        self.add_residual()
        self.add_residual()
        for index in (0, 1):
            reclassifications.append(self.w, change=self.change, source='gate',
                                     basis={'residual_refs': [index]})
        entry = reclassifications.append(self.w, change=self.change, source='experiment')
        self.assertEqual(entry['basis'], {})
        saved = deepcopy(self.w['reclassification_log'])
        all_entries = reclassifications.entries(self.w)
        matches = reclassifications.for_residual(self.w, 1)
        self.assertEqual(all_entries, saved)
        self.assertEqual(matches, [saved[1]])
        all_entries[0]['change']['labels'].clear()
        matches[0]['basis']['residual_refs'].clear()
        self.assertEqual(self.w['reclassification_log'], saved)

    def test_classified_view_uses_latest_period_then_append_order(self):
        self.add_residual()
        self.add_residual()
        saved_residuals = deepcopy(self.w['residual_log'])
        for period, action in ((4, '新設'), (5, '分割'), (5, '改名'), (3, '廃止')):
            self.w['period'] = period
            reclassifications.append(
                self.w, change=dict(self.change, action=action),
                basis={'residual_refs': [0]}, source='gate',
            )

        before_view = deepcopy(self.w)
        first, second = reclassifications.classified_view(self.w)
        self.assertEqual(first['classification'], dict(
            change=dict(self.change, action='改名'), period=5, source='gate',
        ))
        self.assertIsNone(second['classification'])
        first['classification']['change']['labels'].clear()
        second['payload'].clear()
        self.assertEqual(self.w, before_view)
        self.assertEqual(self.w['residual_log'], saved_residuals)
        self.assertEqual([row['classified_as'] for row in saved_residuals], [None, None])
