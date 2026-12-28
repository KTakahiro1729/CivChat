"""Warm-up graft tests: what an institution carries into year 0.

Regression (2026-12-25, Actions 51683557028): a medium stance adopted
in the warm-up world and the medium_stock settled into it were grafted
into the real year-0 world, where the designated object does not
exist, and econ_base.audit_objects failed on the unknown object. The
graft now drops the medium stance, any pending medium motion and the
medium_stock, and keeps the institution's other stances.
"""
import unittest

import econ_base
import warmup


def worlds():
    warm = {
        'actors': {'01': {'type': 'organization', 'alive': True,
                          'location': 'site-a'}},
        'institutions': {'a': {
            'account': 'institution:a', 'site': 'site-a',
            'status': 'active', 'members': ['01'], 'founder': '01',
            'formed': 12, 'history': [{'period': 20}],
            'contributions': {'01': 5}, 'inactive_seasons': {},
            'medium_stock': {'O0001800': 2},
            'stances': {
                'medium': {'versions': [{
                    'version': 1, 'action': 'adopt', 'period': 21,
                    'content': {'designations': [{
                        'object': 'O0001800',
                        'functions': ['receive', 'unit', 'settle'],
                        'dues_units': 1}]},
                    'scope': {'kind': 'members'}}]},
                'hypothesis': {'versions': [{
                    'version': 1, 'action': 'adopt', 'period': 22,
                    'content': {'hypothesis': 'endogenous:x:1.0,-1.0'},
                    'scope': {'kind': 'members'}}]},
            },
            'motions': [
                {'field': 'stance', 'status': 'pending', 'period': 23,
                 'value': {'action': 'adopt', 'type': 'medium',
                           'content': {'designations': [{
                               'object': 'O0001800',
                               'functions': ['settle'],
                               'dues_units': 1}]}}},
                {'field': 'dues', 'status': 'pending', 'period': 23,
                 'value': 7},
                {'field': 'stance', 'status': 'passed', 'period': 21,
                 'value': {'action': 'adopt', 'type': 'medium',
                           'content': {'designations': [{
                               'object': 'O0001800',
                               'functions': ['settle'],
                               'dues_units': 1}]}}},
            ],
        }},
        'ordinary_norms': {},
        'marriage': {},
        'ordinary_coordination': {'sequence': 3},
    }
    real = {
        # An organization member keeps the graft's person-belief
        # carry-over out of this fixture; graft filters members by
        # liveness and site only.
        'actors': {'01': {'type': 'organization', 'alive': True,
                          'location': 'site-a'}},
        'money': {},
        'objects': {},
        'institutions': {},
    }
    return real, warm


class GraftMediumTests(unittest.TestCase):
    def test_medium_stance_and_stock_are_not_grafted(self):
        real, warm = worlds()
        # engine.live reads the actor row; a live person at the site.
        info = warmup.graft(real, warm)
        self.assertEqual(info['institutions'], 1)
        g = real['institutions']['a']
        self.assertNotIn('medium_stock', g)
        self.assertNotIn('medium', g['stances'])
        # The hypothesis stance, whose content names no warm-up
        # object, is carried as before.
        self.assertIn('hypothesis', g['stances'])
        # A pending medium motion would re-adopt the warm-up object;
        # other motions are carried as before.
        pending = [m for m in g['motions'] if m['status'] == 'pending']
        self.assertEqual([m['field'] for m in pending], ['dues'])
        # The grafted world passes the object audit that failed in
        # the run: no home names an object the world does not hold.
        econ_base.audit_objects(real)

    def test_institution_without_medium_is_unchanged(self):
        real, warm = worlds()
        g0 = warm['institutions']['a']
        del g0['medium_stock']
        del g0['stances']['medium']
        g0['motions'] = [m for m in g0['motions']
                         if m['field'] == 'dues']
        warmup.graft(real, warm)
        g = real['institutions']['a']
        self.assertNotIn('medium_stock', g)
        self.assertEqual(sorted(g['stances']), ['hypothesis'])
        self.assertEqual(len(g['motions']), 1)


if __name__ == '__main__':
    unittest.main()
