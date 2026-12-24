import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace

import event_schema
import event_archive
import event_journal
import event_codec
import event_subject_index as subjects
import life_timeline


class EventArchiveTests(unittest.TestCase):
    def populate(self,root,legacy=False):
        if legacy:
            with sqlite3.connect(root/'events.sqlite') as db:db.executescript(event_schema.LEGACY)
        api=SimpleNamespace(EVENT_SINK=None)
        w={'event_seq':0,'events':[],'period':0}
        for i in range(1,5):
            with event_journal.Capture(root,w,api) as j:
                for n in range(12):
                    event=dict(id=w['event_seq']+1,period=i,kind='activity' if n%2 else 'payment',
                               actor='青' if n%3 else 'B',peer='Z',parents=['P'],detail='日本語'*40,
                               activity='work',hours=2)
                    w['event_seq']+=1;j.add(event)
                j.publish('s'+str(i),w)
            (root/'LATEST').write_text('s'+str(i))
        return w

    def test_migration_archive_queries_fork_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'source';root.mkdir()
            w=self.populate(root,legacy=True)
            expected=event_journal.query(root,limit=100)
            queries={(k,p,l):event_journal.query(root,k,p,l) for k in (None,'activity','payment','missing') for p in (None,1,3,99) for l in (1,9,100)}
            lives={k:life_timeline.rows(root,k) for k in ('青','B','P','Z','absent')}
            with sqlite3.connect(root/'events.sqlite') as db:before=event_codec._logical_digest(db)
            self.assertEqual(event_schema.migrate(root)['events'],48)
            with sqlite3.connect(root/'events.sqlite') as db:
                self.assertTrue(event_schema.compact(db))
                self.assertEqual(event_codec._logical_digest(db),before)
            previous=event_archive.BLOCK_ROWS;event_archive.BLOCK_ROWS=5
            try:stats=event_archive.archive(root,2)
            finally:event_archive.BLOCK_ROWS=previous
            self.assertEqual(stats['events'],24)
            self.assertEqual(stats['blocks'],6)
            self.assertEqual(event_archive.verify(root)['events'],48)
            self.assertEqual(event_archive.logical_digest(root),before)
            self.assertEqual(event_archive.archive(root,2)['events'],0)
            for (k,p,l),v in queries.items():self.assertEqual(event_journal.query(root,k,p,l),v)
            for k,v in lives.items():
                self.assertEqual(life_timeline.rows(root,k),v)
                self.assertEqual(life_timeline.rows(root,k,2),[x for x in v if x['period']<=2])
            fork=Path(tmp)/'fork';fork.mkdir()
            shutil.copy2(root/'LATEST',fork/'LATEST');shutil.copy2(root/'events.sqlite',fork/'events.sqlite')
            event_archive.fork(root,fork)
            self.assertTrue(all(a.stat().st_ino==b.stat().st_ino for a,b in zip(event_archive.files(root),event_archive.files(fork))))
            self.assertEqual(event_journal.query(fork,limit=100),expected)
            output=Path(tmp)/'standalone.sqlite'
            self.assertEqual(event_archive.restore_sqlite(fork,output)['restored'],24)
            with sqlite3.connect(output) as db:self.assertEqual(event_codec._logical_digest(db),before)
            # Resume writes only hot rows; immutable shared history survives source deletion.
            shutil.rmtree(root)
            api=SimpleNamespace(EVENT_SINK=None)
            with event_journal.Capture(fork,w,api) as j:
                j.add(dict(id=49,period=5,kind='payment',actor='青'))
                w['event_seq']=49;j.publish('s5',w)
            (fork/'LATEST').write_text('s5')
            self.assertEqual(event_archive.verify(fork)['events'],49)
            self.assertEqual(event_journal.query(fork,limit=100)['events'][1:],expected['events'])
            # Subsequent legacy compact-events command can still handle WITHOUT ROWID.
            event_codec.migrate(fork)
            self.assertEqual(event_archive.verify(fork)['events'],49)
            f=event_archive.files(fork)[0];f.chmod(0o644);f.write_bytes(b'broken')
            with self.assertRaises((ValueError,OSError,EOFError)):event_archive.verify(fork)

    def test_missing_hot_row_detected_by_full_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.populate(root)
            with sqlite3.connect(root/'events.sqlite') as db:db.execute('DELETE FROM event_rows WHERE id=3')
            with self.assertRaisesRegex(ValueError,'coverage mismatch'):event_archive.verify(root)

    def test_missing_hot_row_detected_by_restore_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);w=self.populate(root)
            with sqlite3.connect(root/'events.sqlite') as db:db.execute('DELETE FROM event_rows WHERE id=3')
            w['event_archive']={'first_id':1}
            with self.assertRaisesRegex(ValueError,'event row coverage mismatch'):
                event_journal.verify_archive(root,'s4',w)

    def test_verify_fails_when_latest_names_missing_checkpoint(self):
        # Review 170: lineage() returns an empty lineage for an
        # unknown checkpoint; verify used to report verified=True.
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.populate(root)
            (root/'LATEST').write_text('no-such-checkpoint')
            with self.assertRaisesRegex(ValueError,'LATEST checkpoint'):
                event_archive.verify(root)

    def test_verify_without_latest_reports_lineage_unverified(self):
        # Review 171: without LATEST the finalized history cannot be
        # identified, so no segment may be counted as finalized.
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.populate(root)
            (root/'LATEST').unlink()
            result=event_archive.verify(root)
            self.assertFalse(result['verified'])
            self.assertFalse(result['lineage_verified'])
            self.assertEqual(result['events'],0)
            self.assertEqual(result['orphan_events'],48)

    def test_verify_detects_subject_index_damage(self):
        # Review 172: the payloads stay intact; only the derived
        # per-subject index loses a row.
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.populate(root)
            with sqlite3.connect(root/'events.sqlite') as db:
                db.execute("DELETE FROM event_subjects WHERE rowid IN "
                           "(SELECT rowid FROM event_subjects LIMIT 1)")
            with self.assertRaisesRegex(ValueError,'subject index'):
                event_archive.verify(root)

    def test_verify_counts_orphan_segments_separately(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);w=self.populate(root)
            # Publish a fifth segment but leave LATEST at s4: its events
            # are in the store but outside the finalized lineage.
            api=SimpleNamespace(EVENT_SINK=None)
            with event_journal.Capture(root,w,api) as j:
                for n in range(12):
                    event=dict(id=w['event_seq']+1,period=5,kind='activity',
                               actor='B',peer='Z',parents=['P'],detail='x',
                               activity='work',hours=2)
                    w['event_seq']+=1;j.add(event)
                j.publish('s5',w)
            result=event_archive.verify(root)
            self.assertEqual(result['events'],48)
            self.assertEqual(result['orphan_events'],12)


if __name__=='__main__':unittest.main()
