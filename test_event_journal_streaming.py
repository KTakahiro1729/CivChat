"""Streaming reads of the event journal (event_journal.iter_events).

Review 78 (common-reader side): a missing journal raises
FileNotFoundError instead of yielding nothing, and event_count
returns None instead of 0, so 'no journal' cannot be read as
'zero events' by a caller that forgot to check first.

Review findings 5 and 6: the streaming reader must not treat a
missing hot row as a normal end of stream -- a deleted row at the
start, in the middle or at the end of a segment raises instead --
and on a complete journal the streamed count agrees with
event_count(). The memory guarantee in the docstring is worded to
cover event payloads (batch / block sized) plus one lineage row
per segment; no test here asserts a stronger bound.
"""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import event_archive
import event_journal
import event_schema


def populate(root, segments=2, per_segment=3):
    api = SimpleNamespace(EVENT_SINK=None)
    w = {'event_seq': 0, 'events': [], 'period': 0}
    for s in range(1, segments + 1):
        with event_journal.Capture(root, w, api) as journal:
            for _ in range(per_segment):
                w['event_seq'] += 1
                journal.add({'id': w['event_seq'], 'period': s,
                             'kind': 'activity', 'actor': 'a'})
            journal.publish(f's{s}', w)
        (root / 'LATEST').write_text(f's{s}')
    return w


class IterEventsCompleteness(unittest.TestCase):
    def test_missing_journal_raises_instead_of_yielding_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                list(event_journal.iter_events(root))
            self.assertIsNone(event_journal.event_count(root))
            self.assertIsNone(event_journal.coverage(root))
            # The failed read must not create the journal file.
            self.assertEqual(list(root.iterdir()), [])

    def test_complete_journal_streams_every_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            populate(root)
            events = list(event_journal.iter_events(root))
            self.assertEqual([e['id'] for e in events],
                             [1, 2, 3, 4, 5, 6])
            self.assertEqual(len(events),
                             event_journal.event_count(root))

    def test_missing_row_raises_wherever_it_is(self):
        # First, middle and last row of a segment, and the final
        # row of the whole journal.
        for missing in (1, 2, 3, 6):
            with self.subTest(missing=missing):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    populate(root)
                    with sqlite3.connect(
                            root / 'events.sqlite') as db:
                        db.execute(
                            'DELETE FROM event_rows WHERE id=?',
                            (missing,))
                    with self.assertRaises(ValueError):
                        list(event_journal.iter_events(root))

    def test_mixed_hot_and_archived_store_streams_every_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            populate(root)
            event_schema.migrate(root)
            stats = event_archive.archive(root, keep_segments=1)
            self.assertEqual(stats['segments'], 1)
            events = list(event_journal.iter_events(root))
            self.assertEqual([e['id'] for e in events],
                             [1, 2, 3, 4, 5, 6])
            self.assertEqual(len(events),
                             event_journal.event_count(root))


if __name__ == '__main__':
    unittest.main()
