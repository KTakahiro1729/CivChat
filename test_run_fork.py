import tempfile
import unittest
from pathlib import Path
from unittest import mock

import chunk_storage
import residuals
import run


def make_source(root):
    source = root / 'source'
    season = source / 'season-000001-x'
    season.mkdir(parents=True)
    (season / 'world.json').write_text('{}')
    (source / 'LATEST').write_text('season-000001-x')
    return source


class ForkFailureTests(unittest.TestCase):
    def test_failed_fork_leaves_no_partial_destination(self):
        with tempfile.TemporaryDirectory() as temp:
            source = make_source(Path(temp))
            dest = Path(temp) / 'branch'
            with mock.patch.object(chunk_storage, 'fork_chunks',
                                   side_effect=RuntimeError('disk full')):
                with self.assertRaises(RuntimeError):
                    run.fork(source, dest)
            # No partial branch with a LATEST marker is left behind,
            # and the same destination can be created again.
            self.assertFalse(dest.exists())
            run.fork(source, dest)
            self.assertEqual((dest / 'LATEST').read_text(),
                             'season-000001-x')
            self.assertTrue((dest / 'season-000001-x').is_dir())


class ForkJournalTests(unittest.TestCase):
    def test_fork_refuses_open_event_journal(self):
        # E-09: copying only events.sqlite while a -journal sidecar
        # remains would silently drop un-checkpointed rows.
        with tempfile.TemporaryDirectory() as temp:
            source = make_source(Path(temp))
            (source / 'events.sqlite').write_bytes(b'x')
            (source / 'events.sqlite-journal').write_bytes(b'y')
            dest = Path(temp) / 'branch'
            with self.assertRaises(ValueError):
                run.fork(source, dest)
            self.assertFalse(dest.exists())


class ForkCarryAndVisibilityTests(unittest.TestCase):
    def test_fork_carries_unabsorbed_residual_sidecar(self):
        # #106: the residual sidecar is a run-root file, not part of
        # the checkpoint tree; the branch must carry it or the branch
        # and its source observe different residuals after the next
        # read absorbs the file.
        with tempfile.TemporaryDirectory() as temp:
            source = make_source(Path(temp))
            (source / residuals.FAILED_BATCH_FILE).write_text(
                '{"x":1}\n')
            dest = Path(temp) / 'branch'
            run.fork(source, dest)
            self.assertEqual(
                (dest / residuals.FAILED_BATCH_FILE).read_text(),
                '{"x":1}\n')

    def test_latest_is_not_visible_during_the_build(self):
        # #108: while the fork is still being built, the destination
        # must not carry LATEST, or a reader can mistake a partial
        # branch for a valid checkpoint.
        with tempfile.TemporaryDirectory() as temp:
            source = make_source(Path(temp))
            dest = Path(temp) / 'branch'
            seen = {}
            real = chunk_storage.fork_chunks

            def spy(src, dst, marker):
                seen['latest'] = (dst / 'LATEST').exists()
                return real(src, dst, marker)

            with mock.patch.object(chunk_storage, 'fork_chunks',
                                   side_effect=spy):
                run.fork(source, dest)
            self.assertFalse(seen['latest'])
            self.assertTrue((dest / 'LATEST').exists())

    def test_cleanup_failure_is_reported_not_hidden(self):
        # #107: when the post-failure cleanup itself fails, that fact
        # surfaces instead of being swallowed by ignore_errors.
        with tempfile.TemporaryDirectory() as temp:
            source = make_source(Path(temp))
            dest = Path(temp) / 'branch'
            with mock.patch.object(chunk_storage, 'fork_chunks',
                                   side_effect=RuntimeError('disk full')):
                with mock.patch.object(
                        run.shutil, 'rmtree',
                        side_effect=OSError('device busy')):
                    with self.assertRaisesRegex(
                            RuntimeError, 'could not be removed'):
                        run.fork(source, dest)


if __name__ == '__main__':
    unittest.main()
