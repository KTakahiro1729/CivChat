"""U19-i I1: the emotion index sidecar written by the differential split.

The write side only: split must emit emotion_history.index.json whose
per-actor (offset, length) entries reproduce the reassembled stream
exactly, read_index must verify the index against the manifest, and the
equivalence conditions 1 (prefix) and 2 (restore digest) must hold on
fixtures across read->commit chains. The lazy store itself is I2.

U19-i I2 (EmotionLazyStoreTests below): restore_lazy must install an
EmotionStore that materializes actors one at a time, condition 2
(materialized digest equals the conventional restore) must hold for v2
and for v1 chunk-manifest checkpoints (whose ranges come from the
streaming entry scan), tampering must still fail verification, and the
raw-file v1 form must fall back to a full restore.

U19-i I3 (EmotionReadSwitchTests below): play.read must restore through
restore_lazy while the runtime flag is on (and through the conventional
restore while it is off) with identical materialized content, the two
whole-history readers (emotions.summary and affective_culture.configure)
must produce byte-identical output over a plain dict and over the lazy
store while releasing unchanged actors as they go, and the play-level
read -> advance -> commit -> read round trip and a fork must preserve
the records exactly (conditions 4 and 6).
"""
import gzip
import json
import tempfile
import unittest
from pathlib import Path

import chunk_storage
import emotion_storage
import fast_storage
import storage_profile


def row(actor, period):
    # Give each actor enough context to reach the minimum chunk size on its own.
    return dict(id=f'{actor}-{period}', period=period, name='joy', intensity=0.6,
                context=f'{actor} helped the village during season {period}. ' * 12)


def stream_bytes(folder):
    """Reassemble the logical emotion stream from the manifest's chunks."""
    info = json.loads(chunk_storage.reference(folder / emotion_storage.FILE).read_bytes())
    root = chunk_storage.root_for(folder / emotion_storage.FILE)
    out = bytearray()
    for key in info['chunks']:
        out.extend(gzip.decompress(chunk_storage.blob_bytes(root, key)))
    return bytes(out), info


class EmotionIndexTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.first = self.root / 'season-000001'
        self.first.mkdir()
        self.actors = [f'actor-{i}' for i in range(40)]
        self.records = {actor: [row(actor, i) for i in range(60)] for actor in self.actors}
        self.world = {'emotion_records': self.records, 'period': 1}

    def next_folder(self, n):
        folder = self.root / f'season-{n:06d}'
        folder.mkdir()
        return folder

    def test_index_written_and_matches_stream(self):
        state = emotion_storage.split(self.first, self.world, dedup=True)
        index_path = self.first / emotion_storage.INDEX_FILE
        self.assertTrue(index_path.is_file())
        index = json.loads(index_path.read_bytes())
        # The index binds itself to the manifest it describes.
        self.assertEqual(index['sha256'], state['emotion_records'][emotion_storage.KEY2])

        entries = emotion_storage.read_index(self.first)
        self.assertIsNotNone(entries)
        self.assertEqual([actor for actor, _, _ in entries], self.actors)

        stream, info = stream_bytes(self.first)
        self.assertEqual(len(stream), info['bytes'])
        self.assertEqual(index['bytes'], len(stream))
        # The segmented stream is byte-identical to the whole-document dumps.
        self.assertEqual(stream, fast_storage.dumps(self.records))
        for actor, offset, length in entries:
            segment = stream[offset:offset + length]
            key, sep, value = segment.partition(b':')
            self.assertEqual(sep, b':')
            self.assertEqual(fast_storage.loads(key), actor)
            self.assertEqual(fast_storage.loads(value), self.records[actor])

    def test_index_after_append_and_new_actor(self):
        state1 = emotion_storage.split(self.first, self.world, dedup=True)
        restored = emotion_storage.restore(self.first, state1)
        # Condition 2 (fixture): restore digest matches the original records.
        self.assertEqual(storage_profile.logical_digest(restored['emotion_records']),
                         storage_profile.logical_digest(self.records))

        records2 = restored['emotion_records']
        records2['actor-2'].append(row('actor-2', 60))
        records2['actor-17'].append(row('actor-17', 60))
        from emotions import HistoryRows
        records2['new'] = HistoryRows([row('new', 60)])
        second = self.next_folder(2)
        state2 = emotion_storage.split(second, restored, dedup=True, previous=self.first)

        entries = emotion_storage.read_index(second)
        self.assertIsNotNone(entries)
        self.assertEqual([actor for actor, _, _ in entries], self.actors + ['new'])
        stream, _ = stream_bytes(second)
        for actor, offset, length in entries:
            segment = stream[offset:offset + length]
            key, _, value = segment.partition(b':')
            self.assertEqual(fast_storage.loads(key), actor)
            self.assertEqual(fast_storage.loads(value), list(records2[actor]))

        restored2 = emotion_storage.restore(second, state2)
        self.assertEqual(storage_profile.logical_digest(restored2['emotion_records']),
                         storage_profile.logical_digest(records2))
        # Condition 1 (fixture): the append-only prefix property holds.
        self.assertEqual(storage_profile.emotion_prefix_violations(
            restored['emotion_records'], restored2['emotion_records']), [])

    def test_prefix_chain_two_commits(self):
        # Condition 1 across a read->commit chain linked twice.
        state = emotion_storage.split(self.first, self.world, dedup=True)
        previous_folder, previous_state = self.first, state
        for n in (2, 3):
            restored = emotion_storage.restore(previous_folder, previous_state)
            before = {k: list(v) for k, v in restored['emotion_records'].items()}
            restored['emotion_records']['actor-5'].append(row('actor-5', 60 + n))
            folder = self.next_folder(n)
            state = emotion_storage.split(folder, restored, dedup=True,
                                          previous=previous_folder)
            out = emotion_storage.restore(folder, state)
            self.assertEqual(storage_profile.emotion_prefix_violations(
                before, {k: list(v) for k, v in out['emotion_records'].items()}), [])
            self.assertEqual(storage_profile.logical_digest(out['emotion_records']),
                             storage_profile.logical_digest(restored['emotion_records']))
            self.assertIsNotNone(emotion_storage.read_index(folder))
            previous_folder, previous_state = folder, state

    def test_only_dirty_actor_is_serialized(self):
        # Acceptance measurement: a commit serializes only dirty actors.
        state1 = emotion_storage.split(self.first, self.world, dedup=True)
        restored = emotion_storage.restore(self.first, state1)
        restored['emotion_records']['actor-5'].append(row('actor-5', 60))
        second = self.next_folder(2)
        emotion_storage.split(second, restored, dedup=True, previous=self.first)
        stats = emotion_storage.last_split_stats
        self.assertEqual(stats['changed_actors'], 1)
        self.assertEqual(stats['reused_actors'], len(self.actors) - 1)
        entries = dict((actor, length) for actor, _, length
                       in emotion_storage.read_index(second))
        self.assertEqual(stats['serialized_bytes'], entries['actor-5'])
        self.assertLess(stats['serialized_bytes'], stats['total_bytes'] * 0.1)

    def test_no_change_commit_keeps_index(self):
        emotion_storage.split(self.first, self.world, dedup=True)
        first_index = (self.first / emotion_storage.INDEX_FILE).read_bytes()
        second = self.next_folder(2)
        emotion_storage.split(second, self.world, dedup=True, previous=self.first)
        self.assertEqual(emotion_storage.last_split_stats['serialized_bytes'], 0)
        self.assertEqual((second / emotion_storage.INDEX_FILE).read_bytes(), first_index)
        self.assertIsNotNone(emotion_storage.read_index(second))

    def test_read_index_rejects_stale_missing_and_tampered(self):
        emotion_storage.split(self.first, self.world, dedup=True)
        records2 = {actor: rows + [row(actor, 60)] for actor, rows in self.records.items()}
        second = self.next_folder(2)
        emotion_storage.split(second, dict(emotion_records=records2, period=2),
                              dedup=True, previous=self.first)
        # A stale index from the previous checkpoint must not verify here.
        (second / emotion_storage.INDEX_FILE).write_bytes(
            (self.first / emotion_storage.INDEX_FILE).read_bytes())
        self.assertIsNone(emotion_storage.read_index(second))
        # Missing index -> None (callers rebuild or fall back).
        (second / emotion_storage.INDEX_FILE).unlink()
        self.assertIsNone(emotion_storage.read_index(second))
        # Tampered offset -> None.
        emotion_storage.split(second, dict(emotion_records=records2, period=2),
                              dedup=True, previous=self.first)
        index = json.loads((second / emotion_storage.INDEX_FILE).read_bytes())
        index['entries'][3][1] += 1
        (second / emotion_storage.INDEX_FILE).write_text(json.dumps(index))
        self.assertIsNone(emotion_storage.read_index(second))

    def test_read_index_none_for_v1_and_non_dedup(self):
        # v1 checkpoint (pre-differential layout): no index, read_index None.
        import world_parts
        info = chunk_storage.write_parts(self.first / emotion_storage.FILE,
                                         list(world_parts.parts(self.records)))
        state = {'emotion_records': {emotion_storage.KEY: info['sha256']}}
        self.assertEqual(emotion_storage.restore(self.first, state)['emotion_records'],
                         self.records)
        self.assertIsNone(emotion_storage.read_index(self.first))
        # The non-dedup path writes no segments and no index.
        plain = self.next_folder(2)
        emotion_storage.split(plain, self.world, dedup=False)
        self.assertFalse((plain / emotion_storage.INDEX_FILE).exists())
        self.assertIsNone(emotion_storage.read_index(plain))

    def test_empty_records_index(self):
        folder = self.next_folder(2)
        state = emotion_storage.split(folder, {'emotion_records': {}, 'period': 1},
                                      dedup=True)
        self.assertEqual(emotion_storage.read_index(folder), [])
        self.assertEqual(emotion_storage.restore(folder, state)['emotion_records'], {})


def build_v1(folder, records):
    """A v1 (chunk-manifest) checkpoint for records; returns the world state."""
    import world_parts
    info = chunk_storage.write_parts(folder / emotion_storage.FILE,
                                     list(world_parts.parts(records)))
    return {'emotion_records': {emotion_storage.KEY: info['sha256']}}


def tamper_first_chunk(folder):
    """Replace one manifest chunk with a valid gzip of different content."""
    info = json.loads(chunk_storage.reference(
        folder / emotion_storage.FILE).read_bytes())
    root = chunk_storage.root_for(folder / emotion_storage.FILE)
    key = info['chunks'][len(info['chunks']) // 2]
    blob = chunk_storage.blob(root, key)
    # Blobs are stored read-only (0o444, chunk_storage's immutability
    # guard); a tamper has to lift that first, the same way
    # chunk_storage's own removal does. Without this the write fails
    # with PermissionError for a non-root user (the CI runner), which
    # a root-run local gate cannot see.
    blob.chmod(0o644)
    blob.write_bytes(gzip.compress(b'x' * 128))
    return key


class EmotionLazyStoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.first = self.root / 'season-000001'
        self.first.mkdir()
        self.actors = [f'actor-{i}' for i in range(12)]
        self.records = {actor: [row(actor, i) for i in range(30)]
                        for actor in self.actors}
        self.world = {'emotion_records': self.records, 'period': 1}

    def next_folder(self, n):
        folder = self.root / f'season-{n:06d}'
        folder.mkdir()
        return folder

    def assert_store_matches(self, store, records):
        self.assertIsInstance(store, emotion_storage.EmotionStore)
        self.assertEqual(list(store), list(records))
        self.assertEqual(len(store), len(records))
        for actor, rows in records.items():
            self.assertIn(actor, store)
            self.assertEqual(list(store[actor]), rows)
        # Condition 2 (fixture): materialized digest equals the original.
        self.assertEqual(storage_profile.logical_digest(store.materialize_all()),
                         storage_profile.logical_digest(records))

    def test_lazy_v2_materializes_on_demand(self):
        state = emotion_storage.split(self.first, self.world, dedup=True)
        lazy = emotion_storage.restore_lazy(self.first, state)
        store = lazy['emotion_records']
        self.assertIsInstance(store, emotion_storage.EmotionStore)
        # Load verified everything but materialized nothing.
        self.assertEqual(store._cache, {})
        self.assertEqual(store._added, {})
        rows = store['actor-3']
        self.assertEqual(list(rows), self.records['actor-3'])
        self.assertEqual(list(store._cache), ['actor-3'])
        self.assertTrue(rows._baseline)  # committed baseline, like restore
        self.assert_store_matches(store, self.records)
        # Read-compare against the conventional restore, actor by actor.
        full = emotion_storage.restore(self.first, state)['emotion_records']
        for actor in self.actors:
            self.assertEqual(list(store[actor]), list(full[actor]))

    def test_lazy_v2_without_index_sidecar(self):
        # The package route drops the sidecar; ranges rebuild from segments.
        state = emotion_storage.split(self.first, self.world, dedup=True)
        (self.first / emotion_storage.INDEX_FILE).unlink()
        self.assertIsNone(emotion_storage.read_index(self.first))
        lazy = emotion_storage.restore_lazy(self.first, state)
        self.assert_store_matches(lazy['emotion_records'], self.records)

    def test_lazy_v1_chunked_scan(self):
        state = build_v1(self.first, self.records)
        self.assertIsNone(emotion_storage.read_index(self.first))
        lazy = emotion_storage.restore_lazy(self.first, state)
        store = lazy['emotion_records']
        self.assertIsInstance(store, emotion_storage.EmotionStore)
        self.assertEqual(store._cache, {})
        self.assert_store_matches(store, self.records)
        full = emotion_storage.restore(self.first, state)['emotion_records']
        for actor in self.actors:
            self.assertEqual(list(store[actor]), list(full[actor]))

    def test_lazy_v1_raw_file_falls_back(self):
        state = emotion_storage.split(self.first, self.world, dedup=False)
        lazy = emotion_storage.restore_lazy(self.first, state)
        self.assertNotIsInstance(lazy['emotion_records'],
                                 emotion_storage.EmotionStore)
        self.assertEqual(lazy['emotion_records'], self.records)

    def test_lazy_inline_save_untouched(self):
        world = {'emotion_records': {'a': [row('a', 1)]}, 'period': 1}
        self.assertIs(emotion_storage.restore_lazy(self.first, world), world)
        self.assertEqual(world['emotion_records'], {'a': [row('a', 1)]})

    def test_lazy_verification_not_weakened(self):
        state = emotion_storage.split(self.first, self.world, dedup=True)
        tamper_first_chunk(self.first)
        with self.assertRaises(ValueError):
            emotion_storage.restore_lazy(self.first, state)
        second = self.next_folder(2)
        state1 = build_v1(second, self.records)
        tamper_first_chunk(second)
        with self.assertRaises(ValueError):
            emotion_storage.restore_lazy(second, state1)

    def test_lazy_marker_mismatch_rejected(self):
        state = emotion_storage.split(self.first, self.world, dedup=True)
        bad = {'emotion_records': {emotion_storage.KEY2: '0' * 64}}
        with self.assertRaises(ValueError):
            emotion_storage.restore_lazy(self.first, bad)

    def test_lazy_writes_setdefault_assign_append(self):
        from emotions import HistoryRows
        state = emotion_storage.split(self.first, self.world, dedup=True)
        store = emotion_storage.restore_lazy(self.first, state)['emotion_records']
        # setdefault on an archived actor returns (and materializes) its rows.
        rows = store.setdefault('actor-2', HistoryRows())
        self.assertEqual(list(rows), self.records['actor-2'])
        self.assertEqual(store.dirty_actors, frozenset())
        # Appends go through HistoryRows tracking, not the store dirty set.
        rows.append(row('actor-2', 30))
        self.assertEqual(rows._appended, 1)
        # setdefault creates a missing actor; assignment replaces and adds.
        created = store.setdefault('new-a', HistoryRows([row('new-a', 1)]))
        self.assertEqual(list(store['new-a']), [row('new-a', 1)])
        self.assertIs(created, store['new-a'])
        store['actor-4'] = [row('actor-4', 99)]
        store['new-b'] = HistoryRows([row('new-b', 1)])
        self.assertEqual(store.dirty_actors,
                         frozenset({'new-a', 'actor-4', 'new-b'}))
        self.assertEqual(list(store),
                         self.actors + ['new-a', 'new-b'])
        self.assertEqual(len(store), len(self.actors) + 2)
        self.assertEqual(list(store['actor-4']), [row('actor-4', 99)])
        with self.assertRaises(KeyError):
            store['missing']

    def test_lazy_store_feeds_differential_split(self):
        # A lazy world can be advanced and committed: unchanged actors are
        # reused verbatim, only the appended actor is re-serialized.
        state = emotion_storage.split(self.first, self.world, dedup=True)
        lazy = emotion_storage.restore_lazy(self.first, state)
        lazy['emotion_records']['actor-5'].append(row('actor-5', 30))
        second = self.next_folder(2)
        state2 = emotion_storage.split(second, lazy, dedup=True,
                                       previous=self.first)
        self.assertEqual(emotion_storage.last_split_stats['changed_actors'], 1)
        self.assertEqual(emotion_storage.last_split_stats['reused_actors'],
                         len(self.actors) - 1)
        out = emotion_storage.restore(second, state2)['emotion_records']
        expected = {actor: list(rows) for actor, rows in self.records.items()}
        expected['actor-5'] = expected['actor-5'] + [row('actor-5', 30)]
        self.assertEqual(storage_profile.logical_digest(out),
                         storage_profile.logical_digest(expected))
        self.assertEqual(storage_profile.emotion_prefix_violations(
            self.records, out), [])

    def test_split_summary_split_keeps_appended_rows(self):
        # C-06 regression (work ledger: read -> append -> split ->
        # summary -> split -> full restore, row counts must match).
        # summary() releases each actor after consuming it; before the
        # fix, the split's _note_committed made the appended actor look
        # unchanged since load, release dropped it, and the next split
        # permanently wrote the load-time rows.
        import emotions
        records = {actor: [srow(actor, p) for p in range(1, 6)]
                   for actor in self.actors}
        first = self.root / 'season-c06-1'
        first.mkdir()
        state = emotion_storage.split(first, {'emotion_records': records},
                                      dedup=True)
        lazy = emotion_storage.restore_lazy(first, state)
        store = lazy['emotion_records']
        store['actor-5'].append(srow('actor-5', 6))
        second = self.root / 'season-c06-2'
        second.mkdir()
        emotion_storage.split(second, lazy, dedup=True, previous=first)
        world = {'emotion_records': store, 'actors': {},
                 'affect_state': {}, 'affect_effects': {}}
        emotions.summary(world, 6, _API, span=6)
        # The appended actor survived the summary's release.
        self.assertEqual(len(store['actor-5']), 6)
        third = self.root / 'season-c06-3'
        third.mkdir()
        state3 = emotion_storage.split(third, lazy, dedup=True,
                                       previous=second)
        restored = emotion_storage.restore(third, state3)['emotion_records']
        for actor in self.actors:
            expected = 6 if actor == 'actor-5' else 5
            self.assertEqual(len(restored[actor]), expected, actor)
        self.assertEqual([r['id'] for r in restored['actor-5']],
                         [r['id'] for r in store['actor-5']])

    def test_split_does_not_materialize_untouched_actors(self):
        # C-07: a differential split over a lazy store must not load
        # every actor (defeating the lazy read), nor keep them resident.
        state = emotion_storage.split(self.first, self.world, dedup=True)
        lazy = emotion_storage.restore_lazy(self.first, state)
        store = lazy['emotion_records']
        self.assertEqual(store._cache, {})
        second = self.next_folder(2)
        emotion_storage.split(second, lazy, dedup=True, previous=self.first)
        self.assertEqual(store._cache, {})
        self.assertEqual(emotion_storage.last_split_stats['changed_actors'], 0)
        self.assertEqual(emotion_storage.last_split_stats['reused_actors'],
                         len(self.actors))
        # With one actor appended, only that actor is materialized.
        store['actor-5'].append(row('actor-5', 30))
        third = self.next_folder(3)
        emotion_storage.split(third, lazy, dedup=True, previous=second)
        self.assertEqual(set(store._cache), {'actor-5'})
        self.assertEqual(emotion_storage.last_split_stats['changed_actors'], 1)
        self.assertEqual(emotion_storage.last_split_stats['reused_actors'],
                         len(self.actors) - 1)

    def test_lazy_empty_records(self):
        folder = self.next_folder(2)
        state = emotion_storage.split(folder, {'emotion_records': {},
                                               'period': 1}, dedup=True)
        store = emotion_storage.restore_lazy(folder, state)['emotion_records']
        self.assertIsInstance(store, emotion_storage.EmotionStore)
        self.assertEqual(len(store), 0)
        self.assertEqual(store.materialize_all(), {})
        v1 = self.next_folder(3)
        state1 = build_v1(v1, {})
        store1 = emotion_storage.restore_lazy(v1, state1)['emotion_records']
        self.assertIsInstance(store1, emotion_storage.EmotionStore)
        self.assertEqual(store1.materialize_all(), {})

    def test_lazy_tricky_actor_names(self):
        actors = ['a:b', 'q"x', 'back\\slash', '日本語アクター', 'sp ace']
        records = {actor: [row(actor, i) for i in range(5)] for actor in actors}
        state = emotion_storage.split(self.first,
                                      {'emotion_records': records}, dedup=True)
        store = emotion_storage.restore_lazy(self.first, state)['emotion_records']
        self.assert_store_matches(store, records)
        second = self.next_folder(2)
        state1 = build_v1(second, records)
        store1 = emotion_storage.restore_lazy(second, state1)['emotion_records']
        self.assert_store_matches(store1, records)


def srow(actor, period, slot='ordinary', kind='activity', emotion='喜び'):
    """A row with the fields emotions.summary / affective_culture read."""
    return dict(id=f'{actor}-{period}', actor=actor, period=period,
                emotion=emotion, intensity=0.5 + (period % 5) * 0.1,
                sampling_slot=slot, context={'kind': kind})


class _API:
    import random as _random

    @staticmethod
    def rng(w, key):
        return _API._random.Random(key)


class EmotionReadSwitchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.addCleanup(emotion_storage.set_lazy_enabled, None)

    # -- the two streaming readers (condition 4, fixture) -------------------

    def summary_records(self):
        actors = [f'actor-{i}' for i in range(6)]
        records = {}
        for a, actor in enumerate(actors):
            rows = []
            for period in range(1, 21):
                slot = 'ordinary' if (period + a) % 4 else 'context_outlier'
                kind = 'activity' if period % 3 else 'sale'
                rows.append(srow(actor, period, slot=slot, kind=kind,
                                 emotion='喜び' if period % 2 else '不安'))
            records[actor] = rows
        return records

    def store_for(self, records, name='season-000001'):
        folder = self.root / name
        folder.mkdir()
        state = emotion_storage.split(folder, {'emotion_records': records},
                                      dedup=True)
        return emotion_storage.restore_lazy(folder, state)['emotion_records']

    def bare_world(self, records):
        return {'emotion_records': records, 'actors': {},
                'affect_state': {}, 'affect_effects': {}}

    def test_summary_streaming_matches_plain_and_releases(self):
        import emotions
        records = self.summary_records()
        plain = self.bare_world({k: [dict(r) for r in v]
                                 for k, v in records.items()})
        store = self.store_for(records)
        lazy = self.bare_world(store)
        expected = emotions.summary(plain, 10, _API, span=3)
        got = emotions.summary(lazy, 10, _API, span=3)
        self.assertEqual(fast_storage.dumps(got), fast_storage.dumps(expected))
        self.assertGreater(got['total'], 0)
        # Every actor was consumed and released: nothing stays resident.
        self.assertEqual(store._cache, {})
        # An appended actor is dirty for the split and must not release.
        store['actor-1'].append(srow('actor-1', 21))
        plain['emotion_records']['actor-1'].append(srow('actor-1', 21))
        got = emotions.summary(lazy, 21, _API, span=1)
        expected = emotions.summary(plain, 21, _API, span=1)
        self.assertEqual(fast_storage.dumps(got), fast_storage.dumps(expected))
        self.assertEqual(list(store._cache), ['actor-1'])

    def test_configure_streaming_matches_plain_and_releases(self):
        import affective_culture as ac
        records = self.summary_records()
        plain = {'emergence_version': 1,
                 'emotion_records': {k: [dict(r) for r in v]
                                     for k, v in records.items()}}
        store = self.store_for(records)
        lazy = {'emergence_version': 1, 'emotion_records': store}
        ac.configure(plain)
        ac.configure(lazy)
        self.assertEqual(fast_storage.dumps(lazy['affective_culture']['memory']),
                         fast_storage.dumps(plain['affective_culture']['memory']))
        self.assertTrue(plain['affective_culture']['memory'])
        self.assertEqual(store._cache, {})

    # -- play.read switch and round trips (conditions 4 and 6) ------------

    def build_live(self, name='run'):
        import engine as e
        import play
        root = self.root / name
        root.mkdir()
        w = e.init(40001, 1000)
        w.update(request=None, choices=[], reports=[], responses=[],
                 runner='CivChatLive1', emotion_version=1)
        p = play.advance(w, None, None, 'host')
        play.commit(root, w, p)
        return root

    def records_digest(self, world):
        records = world['emotion_records']
        if isinstance(records, emotion_storage.EmotionStore):
            records = records.materialize_all()
        return storage_profile.logical_digest(records)

    def test_play_read_switch_on_off(self):
        import emotions
        import play
        root = self.build_live()
        emotion_storage.set_lazy_enabled(False)
        off, _ = play.read(root)
        self.assertNotIsInstance(off['emotion_records'],
                                 emotion_storage.EmotionStore)
        expected = self.records_digest(off)
        emotion_storage.set_lazy_enabled(True)
        on, _ = play.read(root)
        self.assertIsInstance(on['emotion_records'],
                              emotion_storage.EmotionStore)
        self.assertGreater(len(on['emotion_records']), 0)
        self.assertEqual(self.records_digest(on), expected)
        # Condition 4 at the play level: per-actor history output is
        # byte-identical between the lazy and conventional reads.
        for actor in list(off['emotion_records'])[:5]:
            self.assertEqual(
                fast_storage.dumps(emotions.history(on, actor, 10)),
                fast_storage.dumps(emotions.history(off, actor, 10)))

    def test_play_roundtrip_lazy(self):
        import play
        root = self.build_live()
        w, p = play.read(root)
        self.assertIsInstance(w['emotion_records'],
                              emotion_storage.EmotionStore)
        first = self.records_digest(w)
        first_records = w['emotion_records'].materialize_all()
        # Commit without touching any actor: nothing is lost or gained.
        play.commit(root, w, p)
        w, p = play.read(root)
        self.assertEqual(self.records_digest(w), first)
        # Advance one season through the lazy world and commit again.
        play.resolve(w, dict(batch=w['request']['batch'], defer='見送り'))
        play.advance(w, p, None, 'host')
        advanced = self.records_digest(w)
        play.commit(root, w, p)
        w2, _ = play.read(root)
        self.assertEqual(self.records_digest(w2), advanced)
        # Condition 1/6: the append-only prefix property holds across the
        # lazy read -> advance -> commit chain.
        self.assertEqual(storage_profile.emotion_prefix_violations(
            first_records, w2['emotion_records'].materialize_all()), [])

    def test_fork_lazy_append_does_not_leak(self):
        import shutil
        import play
        root = self.build_live()
        before, _ = play.read(root)
        expected = self.records_digest(before)
        fork = self.root / 'fork'
        shutil.copytree(root, fork)
        w, p = play.read(fork)
        self.assertIsInstance(w['emotion_records'],
                              emotion_storage.EmotionStore)
        actor = next(iter(w['emotion_records']))
        rows = w['emotion_records'][actor]
        marker = dict(rows[-1])
        marker['id'] = marker['id'] + '-fork-only'
        marker['period'] = rows[-1]['period'] + 1
        rows.append(marker)
        play.commit(fork, w, p)
        # The original run is untouched; the fork carries the new row.
        original, _ = play.read(root)
        self.assertEqual(self.records_digest(original), expected)
        forked, _ = play.read(fork)
        ids = [r['id'] for r in forked['emotion_records'][actor]]
        self.assertIn(marker['id'], ids)


if __name__ == '__main__':
    unittest.main()


if __name__ == '__main__':
    unittest.main()
