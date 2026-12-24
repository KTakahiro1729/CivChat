import hashlib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import run_compare as rc


class RunCompareTests(unittest.TestCase):
    def test_canonical_and_digest(self):
        expected = '{"a":1,"b":"世界"}'.encode('utf-8')
        for obj in ({'b': '世界', 'a': 1}, {'a': 1, 'b': '世界'}):
            self.assertEqual(rc.canonical(obj), expected)
            self.assertEqual(rc.digest(obj), hashlib.sha256(expected).hexdigest())
        # A set is not a list (review 168); it encodes distinctly
        # instead of raising or colliding with [].
        self.assertNotEqual(rc.canonical({'a': set()}),
                            rc.canonical({'a': []}))

    def test_world_paths(self):
        a = {'z': 1, 'actors': {'7': {'mood': 0}}}
        self.assertIsNone(rc.first_world_diff(a, a.copy()))
        self.assertEqual(rc.first_world_diff(a, {'actors': {'7': {'mood': 1}}}),
                         'actors.7.mood')
        self.assertEqual(rc.first_world_diff({}, {'x': None}), 'x')
        self.assertEqual(rc.first_world_diff(1, True), '')
        self.assertEqual(rc.first_world_diff({'x': [1, 2]}, {'x': [1, 2.0]}), 'x[1]')
        self.assertEqual(rc.first_world_diff([1], [1, None]), '[1]')

    def test_exclude(self):
        a, b = {'x': 1}, {'x': 2}
        result = rc.compare_worlds(a, b, exclude={'x'})
        self.assertEqual(result, dict(equal=True, digest_a=rc.digest({}),
                                      digest_b=rc.digest({}), first_diff=None))
        self.assertEqual((a, b), ({'x': 1}, {'x': 2}))
        self.assertFalse(rc.compare_worlds({'a': a}, {'a': b}, {'x'})['equal'])

    def test_world_with_lazy_emotion_store_compares(self):
        # E-23: a loaded world carries an EmotionStore (a Mapping,
        # not a dict) for emotion_records; digest and diff must
        # materialize it instead of dying with TypeError.
        from emotion_storage import EmotionStore
        store_a = EmotionStore(Path('.'), [], [])
        store_b = EmotionStore(Path('.'), [], [])
        a = {'period': 4, 'emotion_records': store_a}
        b = {'period': 4, 'emotion_records': store_b}
        result = rc.compare_worlds(a, b)
        self.assertTrue(result['equal'])
        self.assertEqual(result['digest_a'], result['digest_b'])

    def test_events(self):
        a = [{'id': 3}, {'id': 5, 'kind': 'a'}]
        b = [{'id': 3}, {'kind': 'a', 'id': 5}]
        self.assertIsNone(rc.first_event_diff(a, b))
        self.assertEqual(rc.compare_events(a, b),
                         dict(equal=True, count_a=2, count_b=2, first_diff=None))
        b[1]['kind'] = 'b'
        self.assertEqual(rc.first_event_diff(a, b), dict(index=1, id_a=5, id_b=5))
        b[1]['id'] = 6
        self.assertEqual(rc.first_event_diff(a, b), dict(index=1, id_a=5, id_b=6))
        self.assertEqual(rc.compare_events(a, b[:1]),
                         dict(equal=False, count_a=2, count_b=1,
                              first_diff=dict(index=1, id_a=5, id_b=None)))
        self.assertEqual(rc.first_event_diff([], b), dict(index=0, id_a=None, id_b=3))

    def test_missing_journal(self):
        with TemporaryDirectory() as root:
            self.assertEqual(rc.event_stream(root), [])
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_event_order(self):
        with patch.object(rc.event_journal, 'query') as query:
            query.return_value = {'events': [{'id': 9}, {'id': 2}]}
            self.assertEqual(rc.event_stream('root'), [{'id': 2}, {'id': 9}])
            query.assert_called_once_with('root', limit=10**9)

    def test_streaming_equal_reads_to_end(self):
        a = [{'id': i, 'kind': 'x'} for i in range(1, 6)]
        b = [dict(event) for event in a]
        result = rc.compare_event_iters(iter(a), iter(b), count_a=5, count_b=5)
        self.assertEqual(result, dict(equal=True, count_a=5, count_b=5,
                                      consumed_a=5, consumed_b=5,
                                      count_mismatch=False,
                                      first_diff=None))

    def test_streaming_early_diff_stops(self):
        def guarded(events):
            for event in events:
                yield event
            raise AssertionError('read past the first difference')

        a = [{'id': 1}, {'id': 2, 'kind': 'a'}, {'id': 3}]
        b = [{'id': 1}, {'id': 2, 'kind': 'b'}, {'id': 3}]
        result = rc.compare_event_iters(guarded(a), guarded(b),
                                        count_a=100, count_b=100)
        self.assertEqual(result, dict(equal=False, count_a=100, count_b=100,
                                      consumed_a=2, consumed_b=2,
                                      count_mismatch=False,
                                      first_diff=dict(index=1, id_a=2, id_b=2)))
        self.assertLess(result['consumed_a'], result['count_a'])

    def test_streaming_late_diff(self):
        a = [{'id': i} for i in range(1, 51)]
        b = [dict(event) for event in a]
        b[49]['kind'] = 'z'
        result = rc.compare_event_iters(iter(a), iter(b), count_a=50, count_b=50)
        self.assertFalse(result['equal'])
        self.assertEqual(result['first_diff'], dict(index=49, id_a=50, id_b=50))
        self.assertEqual((result['consumed_a'], result['consumed_b']), (50, 50))

    def test_streaming_one_side_longer(self):
        a = [{'id': 1}, {'id': 2}, {'id': 3}]
        b = [{'id': 1}, {'id': 2}]
        result = rc.compare_event_iters(iter(a), iter(b), count_a=3, count_b=2)
        self.assertEqual(result, dict(equal=False, count_a=3, count_b=2,
                                      consumed_a=3, consumed_b=2,
                                      count_mismatch=False,
                                      first_diff=dict(index=2, id_a=3, id_b=None)))

    def test_streaming_counts_not_obtained(self):
        result = rc.compare_event_iters(iter([{'id': 1}]), iter([{'id': 1}]))
        self.assertTrue(result['equal'])
        self.assertIsNone(result['count_a'])
        self.assertIsNone(result['count_b'])
        self.assertEqual((result['consumed_a'], result['consumed_b']), (1, 1))

    def test_streaming_compare_uses_journal_totals(self):
        events = {'a': [{'id': 1}, {'id': 2}], 'b': [{'id': 1}, {'id': 9}]}
        totals = {'a': 7, 'b': 7}
        with patch.object(rc, 'event_iter', side_effect=lambda root: iter(events[root])), \
                patch.object(rc, 'event_total', side_effect=totals.__getitem__):
            result = rc.compare_events_streaming('a', 'b')
        self.assertEqual(result['count_a'], 7)
        self.assertEqual(result['consumed_a'], 2)
        self.assertEqual(result['first_diff'], dict(index=1, id_a=2, id_b=9))

    def test_missing_journal_streaming(self):
        with TemporaryDirectory() as root:
            # The common reader raises on a missing journal
            # (review 78); event_iter's empty stream and the None
            # totals are this caller's explicit unobservable state,
            # which compare() reports as unverifiable (#27).
            self.assertEqual(list(rc.event_iter(root)), [])
            self.assertIsNone(rc.event_total(root))
            self.assertEqual(rc.compare_events_streaming(root, root),
                             dict(equal=True, count_a=None, count_b=None,
                                  consumed_a=0, consumed_b=0,
                                  count_mismatch=False,
                                  first_diff=None))
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_compare_default_loader_accepts_string_root(self):
        with TemporaryDirectory() as root:
            with self.assertRaises(ValueError):
                rc.compare(root, root)

    def test_missing_journal_on_both_sides_is_not_equal(self):
        # #27: coverage None on both sides means events are
        # unobservable, not "both empty, therefore matching".
        result = rc.compare(
            'a', 'b',
            load_world=lambda root: ({'x': 1}, None),
            load_events=lambda root: ([], None))
        self.assertFalse(result['events']['equal'])
        self.assertTrue(result['events']['unverifiable'])
        self.assertFalse(result['equal'])

    def test_coverage_present_and_streams_equal(self):
        coverage = {'first_id': 1, 'last_id': 2, 'segments': 1}
        result = rc.compare(
            'a', 'b',
            load_world=lambda root: ({'x': 1}, None),
            load_events=lambda root: ([{'id': 1}], coverage))
        self.assertTrue(result['events']['equal'])
        self.assertTrue(result['equal'])

    def test_physics_compared_from_checkpoint(self):
        # #26: physics state is part of the comparison.
        with TemporaryDirectory() as tmp:
            roots = []
            for name, content in (('a', b'state-1'), ('b', b'state-1'),
                                  ('c', b'state-2'), ('d', None)):
                root = Path(tmp) / name
                (root / 'season-000000-aaaa').mkdir(parents=True)
                (root / 'LATEST').write_text('season-000000-aaaa')
                if content is not None:
                    physics = root / 'season-000000-aaaa' / 'physics'
                    physics.mkdir()
                    (physics / 'physics_state.json').write_bytes(content)
                roots.append(root)
            a, b, c, d = roots
            self.assertTrue(rc.compare_physics(a, b)['equal'])
            self.assertFalse(rc.compare_physics(a, c)['equal'])
            one_side = rc.compare_physics(a, d)
            self.assertFalse(one_side['equal'])
            self.assertEqual(one_side['status'], 'present_one_side')
            self.assertEqual(rc.compare_physics(d, d)['status'],
                             'absent_both')
            self.assertEqual(rc.compare_physics('nope', 'nope')['status'],
                             'not_checked')

    def test_streaming_count_mismatch_is_not_equal(self):
        # Review 56: matching streams whose supplied totals say
        # more events exist (both sides truncated at the same
        # place) must not certify each other. Totals differing
        # from each other, and a side yielding more than its
        # total, are mismatches too.
        a = [{'id': 1}, {'id': 2}]
        for count_a, count_b in ((5, 5), (2, 3), (1, 2)):
            out = rc.compare_event_iters(iter(a), iter(a),
                                         count_a=count_a,
                                         count_b=count_b)
            self.assertFalse(out['equal'])
            self.assertTrue(out['count_mismatch'])
            self.assertIsNone(out['first_diff'])

    def test_digest_and_structural_diff_agree_on_identity(self):
        # Review 168: hash equality and structural equality must
        # be the same relation.
        for left, right in [
            ({'x': (1,)}, {'x': [1]}),
            ({'x': {1, 2}}, {'x': [1, 2]}),
            ({'x': {1, 2}}, {'x': frozenset((1, 2))}),
            ({1: 'a'}, {'1': 'a'}),
            ({1: 'a'}, {True: 'a'}),
            ({'x': (1,)}, {'x': (True,)}),
            ({'__tuple__': [1]}, {'x': (1,)}),
            ({'a': 1, 'b': 2}, {'b': 2, 'a': 1}),
            ({'x': [1, {'y': (2,)}]}, {'x': [1, {'y': (2,)}]}),
        ]:
            self.assertEqual(rc.digest(left) == rc.digest(right),
                             rc.first_world_diff(left, right) is None,
                             (left, right))
        # Plain JSON-shaped data keeps its previous encoding.
        self.assertEqual(rc.canonical({'a': [1, 'x']}),
                         b'{"a":[1,"x"]}')

    def test_compare(self):
        for world_equal, events_equal in [(True, True), (False, True), (True, False)]:
            worlds = {'a': ({'x': True}, 1), 'b': ({'x': world_equal}, 2)}
            events = {'a': [], 'b': [] if events_equal else [{'id': 1}]}
            result = rc.compare('a', 'b', load_world=worlds.__getitem__,
                                load_events=events.__getitem__)
            self.assertEqual(result['world']['equal'], world_equal)
            self.assertEqual(result['events']['equal'], events_equal)
            self.assertEqual(result['equal'], world_equal and events_equal)


if __name__ == '__main__':
    unittest.main()
