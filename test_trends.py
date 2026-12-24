"""Regression checks for trends contact recording (B8/B9)."""

import unittest

import trends


def world_with(actors):
    return {'period': 5, 'actors': actors, 'ties': {}}


def actor(occupation=None, name='A'):
    return {'location': 'x', 'occupation': occupation, 'name': name,
            'type': 'person'}


class TrendsTests(unittest.TestCase):
    def test_past_contact_keeps_occupation_from_contact_time(self):
        # B8: after the peer changes jobs, the recorded contact still
        # shows the occupation held when the contact happened.
        w = world_with({'a': actor(name='A'),
                        'b': actor(occupation='farmer', name='B'),
                        'c': actor(occupation='farmer', name='C')})
        trends.record(w, 'a', 'b', 'work')
        trends.record(w, 'a', 'c', 'work')
        w['actors']['b']['occupation'] = 'merchant'
        w['actors']['c']['occupation'] = 'merchant'
        patterns = trends.signals(w, 'a')
        self.assertEqual(len(patterns), 1)
        occupations = {peer['id']: peer['occupation']
                       for peer in patterns[0]['peers']}
        self.assertEqual(occupations, {'b': 'farmer', 'c': 'farmer'})

    def test_legacy_rows_without_snapshot_fall_back_to_current(self):
        # Rows written before occupation snapshots existed have no
        # 'occupation' key; display falls back to the current value.
        a = actor(name='A')
        a['observed_contacts'] = [
            {'period': 5, 'peer': 'b', 'activity': 'work'},
            {'period': 5, 'peer': 'c', 'activity': 'work'},
        ]
        w = world_with({'a': a,
                        'b': actor(occupation='merchant', name='B'),
                        'c': actor(occupation='merchant', name='C')})
        patterns = trends.signals(w, 'a')
        occupations = {peer['id']: peer['occupation']
                       for peer in patterns[0]['peers']}
        self.assertEqual(occupations, {'b': 'merchant', 'c': 'merchant'})

    def test_history_is_capped_at_the_documented_limit(self):
        # B9: the finite-memory cap is a named, documented constant.
        actors = {'a': actor(name='A')}
        for i in range(trends.HISTORY_LIMIT + 8):
            actors[f'p{i}'] = actor(name=f'P{i}')
        w = world_with(actors)
        for i in range(trends.HISTORY_LIMIT + 8):
            trends.record(w, 'a', f'p{i}', 'work')
        rows = w['actors']['a']['observed_contacts']
        self.assertEqual(len(rows), trends.HISTORY_LIMIT)
        self.assertEqual(rows[0]['peer'], 'p8')
        self.assertEqual(rows[-1]['peer'], f'p{trends.HISTORY_LIMIT + 7}')


if __name__ == '__main__':
    unittest.main()
