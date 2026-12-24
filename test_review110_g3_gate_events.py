"""New review 110, group 3: E-06, E-15, E-20.

E-06: gate log writes are fsynced and no caller ignores a failed
record (the plan entry included). E-15: full event verification
decodes and checks hot rows, not only archived blocks. E-20: the
fork / replay / save paths that the older tests did not cover --
a forked world loads and equals its source, a small run recorded
under two plans replays to an equal result, and failure paths
leave no partial destination or published marker behind.
"""
import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import chunk_storage
import event_archive
import event_journal
import gate_log
import gate_replay
import play
import run
import run_compare


class GateLogDurabilityTests(unittest.TestCase):
    def test_append_fsyncs_file_and_directory_on_create(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real_fsync = gate_log.os.fsync
            with mock.patch.object(gate_log.os, 'fsync',
                                   wraps=real_fsync) as fsync:
                self.assertTrue(gate_log.append(
                    root, 'review', 4, {}, {'period': 4}))
                # File contents and the new directory entry.
                self.assertGreaterEqual(fsync.call_count, 2)
                fsync.reset_mock()
                self.assertTrue(gate_log.append(
                    root, 'review', 8, {}, {'period': 8}))
                self.assertGreaterEqual(fsync.call_count, 1)
            self.assertEqual(len(gate_log.load(root)), 2)

    def test_fsync_failure_is_a_failed_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(gate_log.os, 'fsync',
                                   side_effect=OSError('disk error')):
                self.assertFalse(gate_log.append(
                    root, 'review', 4, {}, {'period': 4}))
                with self.assertRaisesRegex(RuntimeError,
                                            'not replayable'):
                    gate_log.require(root, 'review', 4, {},
                                     {'period': 4})

    def test_record_plan_raises_when_it_cannot_be_recorded(self):
        # E-06: the plan entry used to be the one record whose
        # failure every caller ignored.
        plan = {'start': 0, 'target': 2,
                'segments': [{'end': 2, 'phase': 'keep'}]}
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(gate_log, 'append',
                                   return_value=False):
                with self.assertRaisesRegex(RuntimeError,
                                            'not replayable'):
                    gate_log.record_plan(Path(tmp), plan)

    def test_advance_stops_before_any_season_when_plan_record_fails(self):
        plan = {'start': 0, 'target': 2,
                'segments': [{'end': 2, 'phase': 'keep'}]}
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(gate_log, 'append',
                                   return_value=False):
                with self.assertRaisesRegex(RuntimeError,
                                            'not replayable'):
                    run.advance(Path(tmp), {'period': 0}, None, plan)


class HotRowVerificationTests(unittest.TestCase):
    def populate(self, root):
        api = SimpleNamespace(EVENT_SINK=None)
        w = {'event_seq': 0, 'events': [], 'period': 0}
        for i in (1, 2):
            with event_journal.Capture(root, w, api) as journal:
                for n in range(4):
                    w['event_seq'] += 1
                    journal.add(dict(
                        id=w['event_seq'], period=i, kind='payment',
                        actor='A', peer='Z', parents=['P'], cents=n))
                journal.publish('s' + str(i), w)
            (root / 'LATEST').write_text('s' + str(i))

    def test_verify_accepts_intact_hot_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.populate(root)
            result = event_archive.verify(root)
            self.assertTrue(result['verified'])
            self.assertEqual(result['events'], 8)

    def test_verify_rejects_hot_payload_disagreeing_with_columns(self):
        # The payload stays valid JSON with the same subjects, so
        # the subject-index rebuild cannot see this; only checking
        # the payload against its id/period/kind columns can.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.populate(root)
            with sqlite3.connect(root / 'events.sqlite') as db:
                payload = json.dumps(dict(
                    id=1, period=1, kind='sale', actor='A', peer='Z',
                    parents=['P'], cents=0))
                db.execute('UPDATE event_rows SET payload=? WHERE id=1',
                           (payload,))
            with self.assertRaisesRegex(ValueError,
                                        'payload identity mismatch'):
                event_archive.verify(root)

    def test_verify_rejects_undecodable_hot_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.populate(root)
            with sqlite3.connect(root / 'events.sqlite') as db:
                db.execute('UPDATE event_rows SET payload=? WHERE id=1',
                           (b'CZE1not-a-valid-stream',))
            with self.assertRaisesRegex(ValueError,
                                        'payload is corrupt'):
                event_archive.verify(root)


class ForkReplaySaveTests(unittest.TestCase):
    def test_forked_world_loads_and_equals_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / 'branch'
            run.fork(run.save_dir('year0'), dest)
            source_world, _ = run.load(run.save_dir('year0'))
            forked_world, _ = run.load(dest)
            self.assertEqual(forked_world['period'],
                             source_world['period'])
            comparison = run_compare.compare_worlds(source_world,
                                                    forked_world)
            self.assertTrue(comparison['equal'],
                            comparison['first_diff'])

    def test_small_run_under_two_plans_replays_equal(self):
        # E-20: the recorded run changed its plan mid-way (two plan
        # entries); replay must apply each plan to its own stretch
        # and still land on the same world and events.
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source'
            run.fork(run.save_dir('year0'), source)
            first = dict(start=0, target=1,
                         segments=[dict(end=1, phase='keep')])
            second = dict(start=1, target=2,
                          segments=[dict(end=2, phase='keep')])
            plans = [first, second]
            with contextlib.redirect_stdout(io.StringIO()):
                for plan in plans:
                    world, physics = run.load(source)
                    (source / 'plan.json').write_text(json.dumps(plan))
                    run.advance(source, world, physics, plan)
                dest = Path(tmp) / 'replay'
                result = gate_replay.replay_run(source, dest)
            recorded = [entry['payload']['target']
                        for entry in gate_log.load(source)
                        if entry['gate'] == 'plan']
            self.assertEqual(recorded, [1, 2])
            self.assertEqual(result['period'], 2)
            self.assertTrue(result['complete'])
            self.assertTrue(result['equal'], result)
            self.assertTrue(dest.is_dir())

    def test_failed_fork_from_start_leaves_no_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source'
            season = source / 'season-000000-x'
            season.mkdir(parents=True)
            (season / 'world.json').write_text('{}')
            (source / 'LATEST').write_text('season-000000-x')
            dest = Path(tmp) / 'branch'
            with mock.patch.object(chunk_storage, 'fork_chunks',
                                   side_effect=RuntimeError('disk full')):
                with self.assertRaises(RuntimeError):
                    gate_replay.fork_from_start(source, dest)
            self.assertFalse(dest.exists())

    def test_failed_replay_leaves_no_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source'
            season = source / 'season-000000-x'
            season.mkdir(parents=True)
            (season / 'world.json').write_text('{}')
            (source / 'LATEST').write_text('season-000000-x')
            gate_log.record_plan(
                source, {'start': 0, 'target': 2,
                         'segments': [{'end': 2, 'phase': 'keep'}]})
            dest = Path(tmp) / 'replay'
            # The forked checkpoint is not a loadable world, so the
            # replay fails after creating dest; dest must not remain
            # as a partial result blocking a retry.
            with self.assertRaises(Exception):
                gate_replay.replay_run(source, dest)
            self.assertFalse(dest.exists())
            self.assertTrue((source / 'LATEST').exists())

    def test_failed_replay_never_touches_preexisting_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source'
            season = source / 'season-000000-x'
            season.mkdir(parents=True)
            (season / 'world.json').write_text('{}')
            (source / 'LATEST').write_text('season-000000-x')
            gate_log.record_plan(
                source, {'start': 0, 'target': 2,
                         'segments': [{'end': 2, 'phase': 'keep'}]})
            dest = Path(tmp) / 'replay'
            dest.mkdir()
            (dest / 'keep.txt').write_text('mine')
            with self.assertRaises(ValueError):
                gate_replay.replay_run(source, dest)
            self.assertEqual((dest / 'keep.txt').read_text(), 'mine')

    def test_failed_save_keeps_latest_and_world_loadable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'run'
            run.fork(run.save_dir('year0'), root)
            world, physics = run.load(root)
            marker = (root / 'LATEST').read_text()
            with mock.patch.object(chunk_storage, 'write_parts',
                                   side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    play.commit(root, world, physics)
            # The marker is published last: a failed save publishes
            # nothing, and the previous checkpoint still loads as
            # the same world.
            self.assertEqual((root / 'LATEST').read_text(), marker)
            reloaded, _ = run.load(root)
            comparison = run_compare.compare_worlds(world, reloaded)
            self.assertTrue(comparison['equal'],
                            comparison['first_diff'])


if __name__ == '__main__':
    unittest.main()
