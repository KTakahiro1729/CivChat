import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

import batch_creation
import gate_log
import gate_replay
import gate_session


@contextmanager
def fake_capture(*args, **kwargs):
    yield None


class GateLogTests(unittest.TestCase):
    def test_append_load_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(gate_log.load(root), [])
            self.assertTrue(gate_log.append(
                root, 'batch_answer', 4, {'requests': ['4:a']},
                {'4:a': {'defer': '理由'}}))
            entries = gate_log.load(root)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]['seq'], 0)
            self.assertEqual(entries[0]['gate'], 'batch_answer')
            self.assertEqual(entries[0]['payload'],
                             {'4:a': {'defer': '理由'}})
            self.assertEqual(gate_log.decisions(root), entries)
            self.assertIsNone(gate_log.target_period(root))

    def test_plan_dedup_and_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = {'start': 0, 'target': 8,
                    'segments': [{'end': 8, 'phase': 'keep'}]}
            gate_log.record_plan(root, plan)
            gate_log.record_plan(root, plan)
            self.assertEqual(len(gate_log.load(root)), 1)
            self.assertEqual(gate_log.target_period(root), 8)
            self.assertEqual(gate_log.decisions(root), [])
            gate_log.record_plan(root, dict(plan, target=12))
            self.assertEqual(gate_log.target_period(root), 12)

    def test_require_raises_when_append_fails(self):
        # #23: a decision that could not be recorded must surface,
        # not silently leave a non-replayable run.
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(gate_log, 'append', return_value=False):
                with self.assertRaisesRegex(RuntimeError, 'not replayable'):
                    gate_log.require(Path(tmp), 'review', 4, {}, {})

    def test_append_rejects_unknown_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                gate_log.append(Path(tmp), 'nonsense', 0, {}, {})


class CountingFile:
    """File proxy that counts the bytes read through it."""

    def __init__(self, raw, counter):
        self._raw = raw
        self._counter = counter

    def read(self, size=-1):
        data = self._raw.read(size)
        self._counter[0] += len(data)
        return data

    def __getattr__(self, name):
        return getattr(self._raw, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return self._raw.__exit__(*exc)


class GateLogTailTests(unittest.TestCase):
    """Append must stay incremental: it reads only the tail of the
    log, and the entries it produces are the ones a full read of the
    pre-change implementation would have produced."""

    def reference_append(self, root, gate, period, context, payload):
        # The pre-change algorithm: read every entry, then append.
        entries = gate_log.load(root)
        if gate == 'plan' and entries and entries[-1]['gate'] == 'plan' \
                and entries[-1]['payload'] == payload:
            return
        entry = {'seq': len(entries), 'period': period, 'gate': gate,
                 'context': context, 'payload': payload}
        with gate_log.path(root).open('a', encoding='utf-8') as f:
            f.write(gate_log._canonical(entry) + '\n')

    def sequence(self):
        plan = {'start': 0, 'target': 8,
                'segments': [{'end': 8, 'phase': 'keep'}]}
        return [
            ('plan', 0, {}, plan),
            ('plan', 0, {}, plan),  # duplicate plan: recorded once
            ('batch_propose', 4, {'requests': ['4:a']}, {'4:a': []}),
            ('batch_answer', 4, {'requests': ['4:a'], 'current': '4:a'},
             {'4:a': {'defer': '理由'}}),
            ('review', 8, {}, {'period': 8, 'ok': True}),
            ('plan', 8, {}, {'start': 8, 'target': 12, 'segments': []}),
        ]

    def test_append_matches_full_read_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            new_root = Path(tmp) / 'new'
            ref_root = Path(tmp) / 'ref'
            new_root.mkdir()
            ref_root.mkdir()
            for gate, period, context, payload in self.sequence():
                self.assertTrue(gate_log.append(
                    new_root, gate, period, context, payload))
                self.reference_append(ref_root, gate, period, context,
                                      payload)
                self.assertEqual(gate_log.load(new_root),
                                 gate_log.load(ref_root))
            self.assertEqual(gate_log.path(new_root).read_bytes(),
                             gate_log.path(ref_root).read_bytes())

    def test_append_does_not_use_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(5):
                gate_log.append(root, 'review', i, {}, {'i': i})
            with patch.object(gate_log, 'load',
                              side_effect=AssertionError('full read')):
                self.assertTrue(gate_log.append(
                    root, 'review', 5, {}, {'i': 5}))
            entries = gate_log.load(root)
            self.assertEqual([e['seq'] for e in entries],
                             list(range(6)))

    def test_append_reads_only_the_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            big = {'blob': 'x' * 2000}
            for i in range(200):
                gate_log.append(root, 'review', i, {}, big)
            size = gate_log.path(root).stat().st_size
            counter = [0]
            real_open = Path.open

            def counting_open(self, *args, **kwargs):
                raw = real_open(self, *args, **kwargs)
                if self == gate_log.path(root):
                    return CountingFile(raw, counter)
                return raw

            with patch.object(Path, 'open', counting_open):
                self.assertTrue(gate_log.append(
                    root, 'review', 200, {}, big))
            self.assertLess(counter[0], size // 4)
            entries = gate_log.load(root)
            self.assertEqual(len(entries), 201)
            self.assertEqual(entries[-1]['seq'], 200)

    def test_partially_written_tail_is_dropped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(3):
                gate_log.append(root, 'review', i, {}, {'i': i})
            with gate_log.path(root).open('ab') as f:
                f.write(b'{"seq":3,"period":3,"gate":"rev')
            self.assertTrue(gate_log.append(
                root, 'review', 3, {}, {'i': 3}))
            entries = gate_log.load(root)
            self.assertEqual([e['seq'] for e in entries], [0, 1, 2, 3])
            self.assertEqual(entries[-1]['payload'], {'i': 3})

    def test_unterminated_last_line_is_finished_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(2):
                gate_log.append(root, 'review', i, {}, {'i': i})
            file = gate_log.path(root)
            file.write_bytes(file.read_bytes().rstrip(b'\n'))
            self.assertTrue(gate_log.append(
                root, 'review', 2, {}, {'i': 2}))
            entries = gate_log.load(root)
            self.assertEqual([e['seq'] for e in entries], [0, 1, 2])

    def test_append_into_log_with_only_a_partial_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gate_log.path(root).write_bytes(b'{"seq":0,"per')
            self.assertTrue(gate_log.append(
                root, 'review', 0, {}, {'i': 0}))
            entries = gate_log.load(root)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]['seq'], 0)


class CursorTests(unittest.TestCase):
    def entries(self):
        return [
            {'seq': 0, 'period': 4, 'gate': 'batch_propose',
             'context': {'requests': ['4:a']}, 'payload': {'4:a': []}},
            {'seq': 1, 'period': 4, 'gate': 'batch_answer',
             'context': {'requests': ['4:a'], 'current': '4:a'},
             'payload': {'4:a': {'defer': 'x'}}},
        ]

    def test_take_in_order(self):
        cursor = gate_log.Cursor(self.entries())
        entry = cursor.take('batch_propose', 4, {'requests': ['4:a']})
        self.assertEqual(entry['seq'], 0)
        entry = cursor.take('batch_answer', 4,
                            {'requests': ['4:a'], 'current': '4:a'})
        self.assertEqual(entry['seq'], 1)
        self.assertTrue(cursor.exhausted())

    def test_mismatches_raise(self):
        with self.assertRaises(ValueError):  # wrong gate kind
            gate_log.Cursor(self.entries()).take('review', 4, {})
        with self.assertRaises(ValueError):  # wrong period
            gate_log.Cursor(self.entries()).take('batch_propose', 5,
                                                 {'requests': ['4:a']})
        with self.assertRaises(ValueError):  # wrong context
            gate_log.Cursor(self.entries()).take('batch_propose', 4,
                                                 {'requests': ['4:b']})
        with self.assertRaises(ValueError):  # exhausted
            gate_log.Cursor([]).take('batch_propose', 4, {})


class SessionRecordingTests(unittest.TestCase):
    def test_review_is_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'LATEST').write_text('one')
            (root / 'plan.json').write_text(json.dumps({'target': 4}))
            w = {'period': 4}
            row = {'period': 4, 'expert': 'x', 'findings': ['f'],
                   'changes': []}
            with patch('run.load', return_value=(w, None)), \
                    patch('run.gate', return_value=None), \
                    patch('gate_session.event_journal.Capture',
                          fake_capture), \
                    patch('gate_session.cycle.review'), \
                    patch('gate_session.play.commit'):
                session = gate_session.Session(root)
                session.execute({'command': 'review', 'data': row})
            entries = gate_log.load(root)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]['gate'], 'review')
            self.assertEqual(entries[0]['payload'], row)
            self.assertEqual(entries[0]['context'], {'period': 4})


class BatchRecordingTests(unittest.TestCase):
    def world(self):
        q = {'id': '4:a', 'status': 'pending', 'actor': 'a',
             'gate_reason': 'x'}
        w = {'period': 4, 'requests': [q], 'innovations': [],
             'reports': [{}], 'residual_log': [],
             'request': {'subject': {'id': '4:a'}, 'batch': 'B1'}}
        return w, q

    def patches(self, root):
        adaptive = Mock()
        adaptive.enabled.return_value = True
        adaptive.is_origin.return_value = True
        evolution = Mock()
        evolution.active.return_value = True
        evolution.outstanding.return_value = []
        evolution.ROOT = root / 'evolution_rules'
        selection = Mock()
        selection.active.return_value = True
        selection.choose.return_value = {
            'selected_index': 0, 'mode': 'm', 'sha256': 'ab'}
        selection.selected.return_value = {'name': 'n'}
        play = Mock()
        play.request.return_value = {}
        engine = Mock()
        journal = Mock()
        journal.Capture = fake_capture
        return {'adaptive': adaptive, 'evolution': evolution,
                'selection': selection, 'play': play, 'engine': engine,
                'event_journal': journal}

    def apply_patches(self, root):
        mocks = self.patches(root)
        stack = [patch.object(batch_creation, name, mock)
                 for name, mock in mocks.items()]
        for p in stack:
            p.start()
        return stack

    def test_propose_is_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'LATEST').write_text('one')
            w, q = self.world()
            stack = self.apply_patches(root)
            try:
                candidates = {'4:a': [{'name': 'n', 'idea': 'i',
                                       'circumstances': 'c'}]}
                batch_creation.propose(root, w, None, candidates)
            finally:
                for p in stack:
                    p.stop()
            entries = gate_log.decisions(root)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]['gate'], 'batch_propose')
            self.assertEqual(entries[0]['context'],
                             {'requests': ['4:a']})
            self.assertEqual(entries[0]['payload'], candidates)

    def test_answer_is_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'LATEST').write_text('one')
            w, q = self.world()
            stack = self.apply_patches(root)
            try:
                def fake_resolve(world, answer):
                    world['request'] = None
                batch_creation.play.resolve.side_effect = fake_resolve
                answers = {'4:a': {'defer': '理由'}}
                result = batch_creation.apply(root, w, None, answers)
            finally:
                for p in stack:
                    p.stop()
            self.assertEqual(result['processed'], 1)
            entries = gate_log.decisions(root)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]['gate'], 'batch_answer')
            self.assertEqual(entries[0]['context'],
                             {'requests': ['4:a'], 'current': '4:a'})
            self.assertEqual(entries[0]['payload'], answers)


class FakeSession:
    def __init__(self, root):
        self.root = root
        self.w = {'period': 4,
                  'requests': [{'id': '4:a', 'status': 'pending'}],
                  'request': {'subject': {'id': '4:a'}}}
        self.calls = []

    def execute(self, message):
        self.calls.append(message['command'])
        if message['command'] == 'resume':
            if 'batch-answer' in self.calls:
                self.w['period'] = 8
                return {'period': 8, 'gate': None}
            return {'period': 4, 'gate': 'creation'}
        return {'period': 4, 'gate': 'creation'}


class StartCheckpointTests(unittest.TestCase):
    def test_walks_ancestry_to_prepared_start(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            names = ['season-000000-aaaa', 'season-000000-bbbb',
                     'season-000004-cccc']
            for name in names:
                (root / name).mkdir()
            (root / 'LATEST').write_text('season-000004-cccc')
            db = sqlite3.connect(root / 'events.sqlite')
            db.execute('CREATE TABLE segments (checkpoint TEXT, '
                       'parent TEXT)')
            db.executemany('INSERT INTO segments VALUES (?, ?)', [
                ('season-000004-cccc', 'season-000000-bbbb'),
                ('season-000000-bbbb', 'season-000000-aaaa'),
            ])
            db.commit()
            db.close()
            # bbbb (the settings commit) is the last period-0 state in
            # the ancestry chain, not the raw fork copy aaaa.
            self.assertEqual(gate_replay.start_checkpoint(root),
                             'season-000000-bbbb')

    def test_falls_back_without_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'season-000004-cccc').mkdir()
            (root / 'season-000000-aaaa').mkdir()
            (root / 'LATEST').write_text('season-000004-cccc')
            self.assertEqual(gate_replay.start_checkpoint(root),
                             'season-000000-aaaa')


class DriverTests(unittest.TestCase):
    def entries(self):
        return [
            {'seq': 0, 'period': 0, 'gate': 'plan', 'context': {},
             'payload': {'start': 0, 'target': 8,
                         'segments': [{'end': 8, 'phase': 'keep'}]}},
            {'seq': 1, 'period': 4, 'gate': 'batch_propose',
             'context': {'requests': ['4:a']}, 'payload': {'4:a': []}},
            {'seq': 2, 'period': 4, 'gate': 'batch_answer',
             'context': {'requests': ['4:a'], 'current': '4:a'},
             'payload': {'4:a': {'defer': 'x'}}},
        ]

    def test_driver_consumes_and_compares(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'src'
            source.mkdir()
            for entry in self.entries():
                gate_log.append(source, entry['gate'], entry['period'],
                                entry['context'], entry['payload'])
            dest = Path(tmp) / 'dst'
            fake = FakeSession(dest)
            compared = {'world': {'equal': True}, 'events': {'equal': True},
                        'equal': True}
            with patch('gate_replay.fork_from_start',
                       side_effect=lambda s, d: Path(d).mkdir(parents=True)), \
                    patch('gate_replay.run.load',
                          return_value=({'period': 0}, None)), \
                    patch('gate_replay.gate_session.Session',
                          return_value=fake), \
                    patch('gate_replay.selection.active',
                          return_value=True), \
                    patch('gate_replay.run_compare.compare',
                          return_value=compared):
                result = gate_replay.replay_run(source, dest)
            self.assertTrue(result['equal'])
            self.assertEqual(result['decisions_consumed'], 2)
            self.assertEqual(result['period'], 8)
            self.assertEqual(fake.calls,
                             ['resume', 'batch-propose', 'batch-answer',
                              'resume'])
            plan = json.loads((dest / 'plan.json').read_text())
            self.assertEqual(plan['target'], 8)

    def test_driver_unconsumed_decisions_are_not_equal(self):
        # #28: reaching the target with recorded decisions left over
        # is a partial replay and must not pass as equal.
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'src'
            source.mkdir()
            extra = dict(self.entries().pop(), gate='review')
            entries = self.entries() + [extra]
            for entry in entries:
                gate_log.append(source, entry['gate'], entry['period'],
                                entry['context'], entry['payload'])
            dest = Path(tmp) / 'dst'
            fake = FakeSession(dest)
            compared = {'world': {'equal': True}, 'events': {'equal': True},
                        'equal': True}
            with patch('gate_replay.fork_from_start',
                       side_effect=lambda s, d: Path(d).mkdir(parents=True)), \
                    patch('gate_replay.run.load',
                          return_value=({'period': 0}, None)), \
                    patch('gate_replay.gate_session.Session',
                          return_value=fake), \
                    patch('gate_replay.selection.active',
                          return_value=True), \
                    patch('gate_replay.run_compare.compare',
                          return_value=compared):
                result = gate_replay.replay_run(source, dest)
            self.assertFalse(result['equal'])
            self.assertFalse(result['complete'])
            self.assertEqual(result['decisions_unconsumed'], 1)

    def test_driver_context_mismatch_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'src'
            source.mkdir()
            entries = self.entries()
            entries[1]['context'] = {'requests': ['4:zzz']}
            for entry in entries:
                gate_log.append(source, entry['gate'], entry['period'],
                                entry['context'], entry['payload'])
            dest = Path(tmp) / 'dst'
            fake = FakeSession(dest)
            with patch('gate_replay.fork_from_start',
                       side_effect=lambda s, d: Path(d).mkdir(parents=True)), \
                    patch('gate_replay.run.load',
                          return_value=({'period': 0}, None)), \
                    patch('gate_replay.gate_session.Session',
                          return_value=fake), \
                    patch('gate_replay.selection.active',
                          return_value=True):
                with self.assertRaisesRegex(ValueError, 'context mismatch'):
                    gate_replay.replay_run(source, dest)


if __name__ == '__main__':
    unittest.main()
