"""Checkpoint-local lossless emotion archive. Older inline saves still load.

Two dedup formats exist. v1 (marker ``$civchat_emotions_v1``) stores the
whole serialized history through chunk_storage.write_parts and its marker
is the SHA-256 of the stored byte stream. v2 (marker
``$civchat_emotions_v2``, U19-f differential writes) stores one segment per
actor (``dumps(actor) + b':' + dumps(rows)``); unchanged actors reuse the
previous checkpoint's segment chunks, digest and length without being
re-serialized or re-hashed. A plain SHA-256 over the whole stream cannot be
composed from per-actor pieces, so the v2 marker is a root digest over the
ordered per-segment SHA-256 digests. The logical content is unchanged:
restore() reassembles and verifies every segment (chunk hashes, segment
digests, root digest, total length) before parsing it. The v2 manifest
keeps the chunk-manifest shape (version/bytes/sha256/chunks) so
chunk_storage.referenced() and storage_profile keep working; its sha256
field carries the root digest, so chunk_storage.read() must not be used
for emotion_history.json of a v2 checkpoint. v1 checkpoints still restore
through the original path below.

U19-i I1 adds an index sidecar (``emotion_history.index.json``) written by
the differential split next to the manifest: for each actor, the byte
offset and length of its segment within the reassembled emotion stream.
The index is a pure derivative of the manifest's segment table (offsets
are cumulative), carries the manifest's root digest and total length so a
reader can verify it belongs to the current manifest, and is never part of
the logical content: read_index() returns None for a missing, stale or
non-v2 index, and the segments remain the source of truth.

U19-i I2 adds the lazy reader: restore_lazy() verifies the whole archive
at load time in a streaming pass that retains nothing (chunk hashes and
the marker digest; per-segment digests and the root digest for v2) and
installs an EmotionStore, a Mapping proxy that materializes one actor's
HistoryRows on first access, re-verifying that actor's chunks at read
time. For v2 the per-actor ranges come from the I1 index (or are rebuilt
from the manifest's segment table when the sidecar is absent, e.g. after
play.package dropped it); for v1 (chunk-manifest form) they are built by
a streaming scan of the stream's top-level entries. v1 archives stored as
a raw or gzip file, and inline legacy saves, fall back to restore().
play.read still calls restore(); the switch is I3.
"""
import gzip
import hashlib
import json
import os
from pathlib import Path

from fast_storage import dumps, loads
import checkpoint_storage as storage
KEY = '$civchat_emotions_v1'
KEY2 = '$civchat_emotions_v2'
FILE = 'emotion_history.json'
INDEX_FILE = 'emotion_history.index.json'
INDEX_VERSION = 1

# Bytes processed by the most recent differential split, for measurement.
last_split_stats = {}
# Memo of the last differential split in this process:
# dict(folder=str, entries={actor: (rows_object, segment)}). It lets plain
# (untracked) row lists prove "unchanged" by object identity; production
# worlds carry HistoryRows, whose append tracking is exact and does not
# rely on this memo.
_last_memo = None


def split(folder, w, *, compress=False, dedup=False, previous=None):
    if 'emotion_records' not in w:
        return w
    if dedup:
        return _split_differential(Path(folder), w, previous)
    raw = dumps(w['emotion_records'])
    digest = hashlib.sha256(raw).hexdigest()
    storage.write_bytes(Path(folder) / FILE, raw, compress=compress)
    state = w.copy()
    # Replace at the original position to preserve serialized logical key order.
    state['emotion_records'] = {KEY: digest}
    return state


def _segment_for(actor, rows):
    import world_parts
    parts = list(world_parts.parts(rows))
    seg = dumps(actor) + b':' + b''.join(parts)
    import chunk_storage
    pieces = list(chunk_storage._part_chunks([dumps(actor) + b':'] + parts))
    return seg, pieces


def _reusable_segment(actor, rows, prev_segments, memo_entries):
    """Return the previous segment for actor iff rows are provably unchanged."""
    seg = prev_segments.get(actor)
    if seg is None or seg['rows'] != len(rows):
        return None
    from emotions import HistoryRows
    if isinstance(rows, HistoryRows):
        # Exact path: a committed/restored baseline with no appends and no
        # non-append mutation since. Any other shape is re-serialized.
        if rows._baseline and rows._appended == 0 and not rows._dirty:
            return seg
        return None
    # Plain lists carry no tracking. Accept only the identical list object
    # seen by the previous split in this process, with matching length and
    # identical boundary rows; anything else is re-serialized.
    entry = memo_entries.get(actor)
    if entry is not None and entry[0] is rows and len(rows) == entry[1]:
        if not rows or (rows[0] is entry[2] and rows[-1] is entry[3]):
            return seg
    return None


def _split_differential(folder, w, previous):
    global _last_memo
    import chunk_storage

    records = w['emotion_records']
    path = folder / FILE
    root = chunk_storage.root_for(path)

    prev_info = None
    prev_segments = {}
    if previous is not None:
        try:
            candidate = json.loads(chunk_storage.reference(Path(previous) / FILE).read_bytes())
            if candidate.get('emotion_format') == 2:
                prev_info = candidate
                prev_segments = {
                    actor: dict(digest=digest, bytes=size, rows=n, chunks=list(keys))
                    for actor, digest, size, n, keys in candidate['segments']
                }
        except Exception:
            prev_info = None
            prev_segments = {}
    memo_entries = {}
    if _last_memo is not None and previous is not None and _last_memo['folder'] == str(previous):
        memo_entries = _last_memo['entries']

    actor_order = list(records)
    is_store = isinstance(records, EmotionStore)
    # C-07: a lazy store's unmaterialized, untouched actors must not be
    # loaded just to prove them unchanged. When the store's backing
    # checkpoint is the `previous` checkpoint, its archived segment for
    # such an actor is exactly the previous segment, so it is reused
    # directly without materializing the actor's rows.
    store_fast_path = is_store and previous is not None \
        and Path(previous) == records._folder
    segments = []          # per-actor segment dicts, in stream order
    changed_pieces = []    # byte pieces that must go through the chunk store
    changed_spans = []     # (segment index, start, count) into changed_pieces keys
    serialized = hashed = 0
    reused = 0
    fetched = {}           # actor -> rows, only for actors actually read
    for actor in actor_order:
        if store_fast_path and actor not in records._cache \
                and actor not in records._added \
                and actor not in records._dirty:
            seg = prev_segments.get(actor)
            if seg is not None:
                segments.append(dict(seg))
                reused += 1
                continue
        rows = records[actor]
        fetched[actor] = rows
        seg = _reusable_segment(actor, rows, prev_segments, memo_entries)
        if seg is not None:
            seg = dict(seg)
            reused += 1
        else:
            seg_bytes, pieces = _segment_for(actor, rows)
            seg = dict(digest=hashlib.sha256(seg_bytes).hexdigest(),
                       bytes=len(seg_bytes), rows=len(rows), chunks=None)
            changed_spans.append((len(segments), len(changed_pieces), len(pieces)))
            changed_pieces.extend(pieces)
            serialized += len(seg_bytes)
            hashed += len(seg_bytes)
        segments.append(seg)

    # Root digest over the ordered segment digests (see module docstring).
    root_hasher = hashlib.sha256()
    for seg in segments:
        root_hasher.update(bytes.fromhex(seg['digest']))
    root_digest = root_hasher.hexdigest()
    hashed += 32 * len(segments)

    separators = [b'{', b',', b'}'] if segments else [b'{}']
    keys = list(chunk_storage.store_parts(root, iter(changed_pieces + separators)))
    piece_keys = keys[:len(changed_pieces)]
    for index, start, count in changed_spans:
        segments[index]['chunks'] = piece_keys[start:start + count]
    open_key = chunk_storage.sha(b'{') if segments else chunk_storage.sha(b'{}')
    comma_key = chunk_storage.sha(b',')
    close_key = chunk_storage.sha(b'}')

    chunks = []
    total = 2
    for i, seg in enumerate(segments):
        if i:
            chunks.append(comma_key)
            total += 1
        else:
            chunks.append(open_key)
        chunks.extend(seg['chunks'])
        total += seg['bytes']
    if segments:
        chunks.append(close_key)
    else:
        chunks.append(open_key)
        total = 2

    info = dict(version=1, bytes=total, sha256=root_digest, chunks=chunks,
                emotion_format=2,
                segments=[[actor, seg['digest'], seg['bytes'], seg['rows'], seg['chunks']]
                          for actor, seg in zip(actor_order, segments)])
    reference = chunk_storage.reference(path)
    # U19-e (chunk packing) adds blob_exists/blob_bytes; prefer them when
    # present so packed stores work whichever unit merges first.
    blob_exists = getattr(chunk_storage, 'blob_exists', None) or (
        lambda r, k: chunk_storage.blob(r, k).is_file())
    if (prev_info is not None and prev_info['bytes'] == total
            and prev_info['sha256'] == root_digest and prev_info['chunks'] == chunks
            and all(blob_exists(root, k) for k in chunks)):
        chunk_storage.atomic(reference, chunk_storage.reference(Path(previous) / FILE).read_bytes())
    else:
        chunk_storage.atomic(reference, json.dumps(info, separators=(',', ':')).encode())
    _write_index(folder, info, actor_order, segments)
    chunk_storage.sync_dir(folder)

    from emotions import HistoryRows
    entries = {}
    # Only actors actually read above are noted committed, and the memo
    # only keeps plain (untracked) row lists: HistoryRows prove
    # "unchanged" through their own append tracking, and holding every
    # actor's rows in the memo would keep a lazy store's actors resident
    # and defeat release() (C-07).
    for actor, rows in fetched.items():
        if isinstance(rows, HistoryRows):
            rows._note_committed()
        else:
            entries[actor] = (rows, len(rows),
                              rows[0] if rows else None, rows[-1] if rows else None)
    _last_memo = dict(folder=str(folder), entries=entries)
    if is_store:
        # C-06: the rows just committed now live in this checkpoint, not
        # in the checkpoint the store was loaded from. Rebind the store
        # to the new checkpoint so release() followed by a reload reads
        # the committed rows instead of resurrecting the load-time ones.
        new_entries = []
        offset = 1
        for actor, seg in zip(actor_order, segments):
            new_entries.append((actor, offset, seg['bytes']))
            offset += seg['bytes'] + 1
        records._rebind_committed(folder, new_entries,
                                  _verify_v2_stream(folder, info))
    last_split_stats.clear()
    last_split_stats.update(
        serialized_bytes=serialized, hashed_bytes=hashed,
        total_bytes=total, changed_actors=len(changed_spans),
        reused_actors=reused)
    state = w.copy()
    state['emotion_records'] = {KEY2: root_digest}
    return state


def _write_index(folder, info, records, segments):
    """Write the per-actor byte index of the reassembled emotion stream.

    Segment offsets are cumulative over the stream layout
    ``{`` seg0 ``,`` seg1 ... ``}``: the first segment starts at byte 1 and
    each later segment follows the previous segment plus its comma. The
    index binds itself to the manifest through the root digest and total
    length so a stale index is detectable instead of silently wrong.
    """
    import chunk_storage
    entries = []
    offset = 1
    for actor, seg in zip(records, segments):
        entries.append([actor, offset, seg['bytes']])
        offset += seg['bytes'] + 1
    index = dict(version=INDEX_VERSION, emotion_format=2,
                 sha256=info['sha256'], bytes=info['bytes'], entries=entries)
    chunk_storage.atomic(Path(folder) / INDEX_FILE,
                         json.dumps(index, ensure_ascii=False,
                                    separators=(',', ':')).encode())


def read_index(folder):
    """Verified per-actor byte ranges of a v2 checkpoint's emotion stream.

    Returns [(actor, offset, length), ...] in stream order, or None when
    the checkpoint is not v2 or the index is missing, malformed or stale
    (digest/length mismatch, or entries that do not reproduce the
    manifest's segment table exactly). None is always safe: the manifest
    segments carry the same information, so callers can rebuild the ranges
    or fall back to a full scan/restore.
    """
    import chunk_storage
    folder = Path(folder)
    try:
        info = json.loads(chunk_storage.reference(folder / FILE).read_bytes())
    except Exception:
        return None
    if info.get('emotion_format') != 2:
        return None
    try:
        index = json.loads((folder / INDEX_FILE).read_bytes())
    except Exception:
        return None
    if (index.get('version') != INDEX_VERSION
            or index.get('emotion_format') != 2
            or index.get('sha256') != info.get('sha256')
            or index.get('bytes') != info.get('bytes')):
        return None
    segments = info.get('segments')
    entries = index.get('entries')
    if (not isinstance(segments, list) or not isinstance(entries, list)
            or len(entries) != len(segments)):
        return None
    out = []
    offset = 1
    for entry, seg in zip(entries, segments):
        if (not isinstance(entry, list) or len(entry) != 3
                or entry[0] != seg[0] or entry[1] != offset
                or entry[2] != seg[2]):
            return None
        out.append((entry[0], entry[1], entry[2]))
        offset += entry[2] + 1
    if segments:
        if offset != info['bytes']:
            return None
    elif info['bytes'] != 2:
        return None
    return out


def restore(folder, w):
    marker = w.get('emotion_records')
    if not isinstance(marker, dict) or len(marker) != 1:
        return w
    if set(marker) == {KEY2}:
        return _restore_differential(Path(folder), w, marker[KEY2])
    if set(marker) != {KEY}:
        return w
    raw = storage.read_bytes(Path(folder) / FILE)
    if hashlib.sha256(raw).hexdigest() != marker[KEY]:
        raise ValueError('emotion archive checksum mismatch')
    history = loads(raw)
    if not isinstance(history, dict):
        raise ValueError('invalid emotion archive')
    from emotions import HistoryRows
    w['emotion_records'] = {k: HistoryRows(rows) for k, rows in history.items()}
    for rows in w['emotion_records'].values():
        rows._note_committed()
    return w


# --- U19-i I2: lazy per-actor store ----------------------------------------

from bisect import bisect_right
from collections.abc import Mapping

import storage_profile


def _verified_chunk(root, key):
    import chunk_storage
    raw = gzip.decompress(chunk_storage.blob_bytes(root, key))
    if len(raw) > chunk_storage.MAX or chunk_storage.sha(raw) != key:
        raise ValueError('chunk checksum mismatch: ' + key)
    return raw


def _segment_key_end(seg):
    """Offset just past the closing quote of a segment's actor key.

    The scan is escape-aware: a quote preceded by an odd number of
    backslashes is part of the name, not its end (same rule as
    _restore_differential).
    """
    pos = 1
    while True:
        pos = seg.index(b'"', pos)
        backslashes = 0
        j = pos - 1
        while j >= 0 and seg[j:j + 1] == b'\\':
            backslashes += 1
            j -= 1
        if backslashes % 2 == 0:
            return pos + 1
        pos += 1


class EmotionStore(Mapping):
    """Lazy per-actor view of a checkpoint's emotion archive (U19-i I2).

    The archive was fully verified at load time (see restore_lazy); this
    store only retains the actor order, the per-actor byte ranges into the
    reassembled stream and the chunk span map. An actor's HistoryRows are
    materialized on first access and cached; assigning an actor (or
    creating one via setdefault) records it in the dirty set, while row
    appends on a materialized actor are tracked by HistoryRows itself —
    the same tracking the differential split consumes. items()/values()
    iterate in stream order, materializing one actor at a time;
    materialize_all() is the explicit bulk form, for verification only.
    """

    def __init__(self, folder, entries, chunk_spans):
        self._folder = Path(folder)
        self._root = None  # chunk root, resolved on first read
        self._entries = list(entries)
        self._positions = {actor: (offset, length)
                           for actor, offset, length in self._entries}
        self._spans = list(chunk_spans)
        self._span_starts = [start for start, _end, _key in self._spans]
        self._cache = {}   # archived actors: materialized or replaced rows
        self._added = {}   # actors assigned through the store (not archived)
        self._dirty = set()
        self._last_chunk = None  # (key, raw) one-chunk read cache

    # -- Mapping protocol ---------------------------------------------------
    def __iter__(self):
        for actor, _offset, _length in self._entries:
            yield actor
        for actor in self._added:
            yield actor

    def __len__(self):
        return len(self._entries) + len(self._added)

    def __contains__(self, actor):
        return actor in self._positions or actor in self._added

    def __getitem__(self, actor):
        if actor in self._added:
            return self._added[actor]
        rows = self._cache.get(actor)
        if rows is not None:
            return rows
        span = self._positions.get(actor)
        if span is None:
            raise KeyError(actor)
        rows = self._load(actor, span)
        self._cache[actor] = rows
        return rows

    # -- Writes (design section 3.1: assignment and setdefault) -------------
    def __setitem__(self, actor, rows):
        from emotions import HistoryRows
        if not isinstance(rows, HistoryRows):
            rows = HistoryRows(rows)
        if actor in self._positions:
            self._cache[actor] = rows
        else:
            self._added[actor] = rows
        self._dirty.add(actor)

    def setdefault(self, actor, default=None):
        if actor in self._added or actor in self._positions:
            return self[actor]
        if default is None:
            from emotions import HistoryRows
            default = HistoryRows()
        self[actor] = default
        return self._added[actor]

    @property
    def dirty_actors(self):
        """Actors assigned or created through this store since load."""
        return frozenset(self._dirty)

    def materialize_all(self):
        """Full materialization as a plain dict (verification only)."""
        return {actor: self[actor] for actor in self}

    def release(self, actor):
        """Drop a materialized actor's rows when they are provably
        unchanged since load (committed baseline, no appends, no store
        assignment). Streaming readers (emotions.summary,
        affective_culture.configure) release each actor after consuming
        it so a full scan stays bounded to one actor's rows; anything
        appended or replaced is dirty for the differential split and is
        never released. Returns True when the rows were dropped."""
        rows = self._cache.get(actor)
        if rows is None or actor in self._dirty:
            return False
        from emotions import HistoryRows
        if isinstance(rows, HistoryRows) and rows._baseline \
                and rows._appended == 0 and not rows._dirty:
            del self._cache[actor]
            return True
        return False

    def _rebind_committed(self, folder, entries, chunk_spans):
        """Point this store at a checkpoint a differential split just
        wrote from it (C-06). The cached and newly assigned rows are the
        rows that were committed, so they stay resident; every other
        actor's range now refers to the new checkpoint's segments, and
        actors assigned through the store become archived actors."""
        self._folder = Path(folder)
        self._root = None
        self._entries = list(entries)
        self._positions = {actor: (offset, length)
                           for actor, offset, length in self._entries}
        self._spans = list(chunk_spans)
        self._span_starts = [start for start, _end, _key in self._spans]
        self._last_chunk = None
        for actor, rows in self._added.items():
            self._cache[actor] = rows
        self._added = {}
        self._dirty = set()

    # -- Per-actor reads ------------------------------------------------------
    def _load(self, actor, span):
        segment = self._read_range(*span)
        end = _segment_key_end(segment)
        if segment[end:end + 1] != b':' or loads(segment[:end]) != actor:
            raise ValueError('emotion segment actor mismatch')
        from emotions import HistoryRows
        rows = HistoryRows(loads(segment[end + 1:]))
        rows._note_committed()
        return rows

    def _read_range(self, start, length):
        import chunk_storage
        if self._root is None:
            self._root = chunk_storage.root_for(self._folder / FILE)
        end = start + length
        out = bytearray()
        i = bisect_right(self._span_starts, start) - 1
        while 0 <= i < len(self._spans) and self._spans[i][0] < end:
            cstart, cend, key = self._spans[i]
            if cend > start:
                if self._last_chunk is not None and self._last_chunk[0] == key:
                    raw = self._last_chunk[1]
                else:
                    raw = _verified_chunk(self._root, key)
                    self._last_chunk = (key, raw)
                out.extend(raw[max(start - cstart, 0):
                               min(end - cstart, len(raw))])
            i += 1
        if len(out) != length:
            raise ValueError('emotion segment range mismatch')
        return bytes(out)


def _verify_v2_stream(folder, info):
    """Streaming full verification of a v2 archive; returns chunk spans.

    Mirrors _restore_differential's checks (chunk sequence, chunk hashes,
    per-segment digests and lengths, root digest, total length) while
    retaining only the chunk span map.
    """
    import chunk_storage
    root = chunk_storage.root_for(folder / FILE)
    segments = info['segments']
    expected = []
    ranges = []
    offset = 1
    for i, (actor, digest, size, _n, keys) in enumerate(segments):
        expected.append(chunk_storage.sha(b'{' if i == 0 else b','))
        expected.extend(keys)
        ranges.append((offset, offset + size))
        offset += size + 1
    expected.append(chunk_storage.sha(b'}' if segments else b'{}'))
    if expected != info['chunks']:
        raise ValueError('emotion archive checksum mismatch')
    spans = []
    root_hasher = hashlib.sha256()
    seg_hasher = hashlib.sha256()
    seg_index = 0
    seg_fed = 0
    pos = 0
    for key in info['chunks']:
        raw = _verified_chunk(root, key)
        spans.append((pos, pos + len(raw), key))
        cursor, end = pos, pos + len(raw)
        while cursor < end and seg_index < len(ranges):
            start, stop = ranges[seg_index]
            if cursor < start:
                cursor = min(start, end)
            elif cursor >= stop:
                if seg_fed != segments[seg_index][2] or \
                        seg_hasher.hexdigest() != segments[seg_index][1]:
                    raise ValueError('emotion segment checksum mismatch')
                root_hasher.update(bytes.fromhex(segments[seg_index][1]))
                seg_index += 1
                seg_hasher = hashlib.sha256()
                seg_fed = 0
            else:
                take = min(stop, end) - cursor
                seg_hasher.update(raw[cursor - pos:cursor - pos + take])
                seg_fed += take
                cursor += take
        pos = end
    if seg_index < len(ranges):
        if seg_fed != segments[seg_index][2] or \
                seg_hasher.hexdigest() != segments[seg_index][1]:
            raise ValueError('emotion segment checksum mismatch')
        root_hasher.update(bytes.fromhex(segments[seg_index][1]))
        seg_index += 1
    if seg_index != len(segments) or pos != info['bytes'] or \
            root_hasher.hexdigest() != info['sha256']:
        raise ValueError('emotion archive checksum mismatch')
    return spans


class _ScanError(Exception):
    """The v1 stream cannot be indexed by the streaming entry scanner."""


class _EntryScanner:
    """Incremental top-level entry scanner for a v1 emotion stream.

    Feed decompressed stream bytes in order. Completed entries are
    collected as (actor, offset, length) in stream coordinates, where an
    entry is dumps(actor) + b':' + dumps(rows) — the same segment layout
    the v2 format stores explicitly. Only the current token is buffered;
    the stream itself is never retained. Structural surprises raise
    _ScanError so the caller can fall back to a full restore.
    """

    def __init__(self):
        self.buf = b''
        self.i = 0            # cursor into buf
        self.base = 0         # absolute stream offset of buf[0]
        self.entries = []
        self.stage = 'open'   # open -> key_or_end -> colon -> value -> sep
        self.actor = None
        self.entry_start = 0
        self.depth = 0
        self.seen = set()
        self.done = False

    def feed(self, data):
        if self.i:
            self.base += self.i
            self.buf = self.buf[self.i:]
            self.i = 0
        self.buf += data
        self._pump(final=False)

    def finish(self):
        self._pump(final=True)
        rest = self.buf[self.i:]
        if not self.done or rest.strip(b' \t\r\n'):
            raise _ScanError('emotion stream is not a single JSON object')
        return self.entries

    def _token(self, final):
        """Consume one token; (kind, start, end, raw) or None if incomplete."""
        buf, n = self.buf, len(self.buf)
        i = self.i
        while i < n and buf[i] in b' \t\r\n':
            i += 1
        self.i = i
        if i >= n:
            return None
        start = self.base + i
        head = buf[i:i + 1]
        if head == b'"':
            match = storage_profile._STRING.match(buf, i)
            if match is None:
                if final:
                    raise _ScanError('invalid JSON string in emotion stream')
                return None
            self.i = match.end()
            return 'string', start, self.base + self.i, match[0]
        if head in b'{}[],:':
            self.i = i + 1
            return 'punct', start, self.base + self.i, head
        match = storage_profile._SCALAR.match(buf, i)
        if match is None:
            if final:
                raise _ScanError('invalid JSON value in emotion stream')
            return None
        # A scalar that runs to the end of the buffer, or stops just before
        # a byte that could extend it ('.', 'e', 'E', sign), may continue in
        # the next chunk; wait for more data rather than mis-tokenize it.
        if not final and (match.end() == n
                          or buf[match.end():match.end() + 1] in b'.eE+-'):
            return None
        self.i = match.end()
        return 'scalar', start, self.base + self.i, match[0]

    def _begin_entry(self, start, raw):
        actor = loads(raw)
        if not isinstance(actor, str) or actor in self.seen:
            raise _ScanError('invalid or duplicate actor in emotion stream')
        self.seen.add(actor)
        self.actor = actor
        self.entry_start = start
        self.stage = 'colon'

    def _end_value(self, end):
        self.entries.append((self.actor, self.entry_start,
                             end - self.entry_start))
        self.stage = 'sep'

    def _pump(self, final):
        while not self.done:
            token = self._token(final)
            if token is None:
                return
            kind, start, end, raw = token
            if self.stage == 'open':
                if raw != b'{':
                    raise _ScanError('emotion stream does not open an object')
                self.stage = 'key_or_end'
            elif self.stage == 'key_or_end':
                if raw == b'}':
                    self.done = True
                elif kind == 'string':
                    self._begin_entry(start, raw)
                else:
                    raise _ScanError('expected actor key in emotion stream')
            elif self.stage == 'colon':
                if raw != b':':
                    raise _ScanError('expected colon in emotion stream')
                self.stage = 'value'
                self.depth = 0
            elif self.stage == 'value':
                if self.depth == 0:
                    if raw in (b'{', b'['):
                        self.depth = 1
                    elif kind in ('string', 'scalar'):
                        self._end_value(end)
                    else:
                        raise _ScanError('invalid value in emotion stream')
                else:
                    if raw in (b'{', b'['):
                        self.depth += 1
                    elif raw in (b'}', b']'):
                        self.depth -= 1
                        if self.depth == 0:
                            self._end_value(end)
            elif self.stage == 'sep':
                if raw == b',':
                    self.stage = 'key_or_end'
                elif raw == b'}':
                    self.done = True
                else:
                    raise _ScanError('expected separator in emotion stream')
            else:  # pragma: no cover - the stages above are exhaustive
                raise _ScanError('scanner in unknown stage')


def _lazy_store_v2(folder, root_digest):
    import chunk_storage
    info = json.loads(chunk_storage.reference(folder / FILE).read_bytes())
    if info.get('emotion_format') != 2 or info.get('sha256') != root_digest \
            or not isinstance(info.get('segments'), list):
        raise ValueError('emotion archive checksum mismatch')
    entries = read_index(folder)
    if entries is None:
        # The sidecar is a derivative; rebuild the ranges from the
        # manifest's segment table (e.g. when play.package dropped it).
        entries = []
        offset = 1
        for actor, _digest, size, _n, _keys in info['segments']:
            entries.append((actor, offset, size))
            offset += size + 1
    spans = _verify_v2_stream(folder, info)
    return EmotionStore(folder, entries, spans)


def _lazy_store_v1(folder, digest):
    import chunk_storage
    path = folder / FILE
    info = chunk_storage.manifest(path)
    if info['sha256'] != digest:
        raise ValueError('emotion archive checksum mismatch')
    root = chunk_storage.root_for(path)
    scanner = _EntryScanner()
    hasher = hashlib.sha256()
    spans = []
    pos = 0
    for key in info['chunks']:
        raw = _verified_chunk(root, key)
        spans.append((pos, pos + len(raw), key))
        hasher.update(raw)
        scanner.feed(raw)
        pos += len(raw)
    if pos != info['bytes'] or hasher.hexdigest() != digest:
        raise ValueError('emotion archive checksum mismatch')
    entries = scanner.finish()
    return EmotionStore(folder, entries, spans)


# --- U19-i I3: runtime on/off switch for the lazy read path ----------------
# The switch is a runtime flag only (environment or set_lazy_enabled): it
# leaves no trace in the saved form. play.read consults it to choose
# restore_lazy (on) or the conventional full restore (off), which is
# what the on/off equivalence verification (design section 5) compares.

_lazy_override = None


def lazy_enabled():
    if _lazy_override is not None:
        return _lazy_override
    return os.environ.get('CIVCHAT_EMOTION_LAZY', '1') != '0'


def set_lazy_enabled(value):
    """Force the runtime flag (None restores the environment lookup)."""
    global _lazy_override
    _lazy_override = None if value is None else bool(value)


def restore_lazy(folder, w):
    """Restore emotion history as a lazy EmotionStore (U19-i I2).

    The integrity guarantee matches restore(): the whole archive is
    verified at load (chunk hashes and the marker digest; per-segment
    digests and the root digest for v2) in a streaming pass that retains
    nothing, and each actor's segment is hash-verified again when it is
    materialized. Formats the lazy path cannot index — a v1 archive kept
    as a raw or gzip-compressed file rather than a chunk manifest, and
    inline legacy saves — fall back to restore() unchanged.
    """
    marker = w.get('emotion_records')
    if not isinstance(marker, dict) or len(marker) != 1:
        return w
    folder = Path(folder)
    if set(marker) == {KEY2}:
        w['emotion_records'] = _lazy_store_v2(folder, marker[KEY2])
        return w
    if set(marker) != {KEY}:
        return w
    import chunk_storage
    path = folder / FILE
    if path.is_file() or storage.compressed(path).is_file() \
            or not chunk_storage.reference(path).is_file():
        return restore(folder, w)
    try:
        w['emotion_records'] = _lazy_store_v1(folder, marker[KEY])
    except _ScanError:
        return restore(folder, w)
    return w


def _restore_differential(folder, w, root_digest):
    import chunk_storage
    path = folder / FILE
    info = json.loads(chunk_storage.reference(path).read_bytes())
    if info.get('emotion_format') != 2 or info.get('sha256') != root_digest:
        raise ValueError('emotion archive checksum mismatch')
    root = chunk_storage.root_for(path)
    blob_bytes = getattr(chunk_storage, 'blob_bytes', None) or (
        lambda r, k: chunk_storage.blob(r, k).read_bytes())
    history = {}
    chunks = []
    total = 2
    root_hasher = hashlib.sha256()
    for i, (actor, digest, size, _n, keys) in enumerate(info['segments']):
        seg = bytearray()
        for key in keys:
            raw = gzip.decompress(blob_bytes(root, key))
            if len(raw) > chunk_storage.MAX or chunk_storage.sha(raw) != key:
                raise ValueError('chunk checksum mismatch: ' + key)
            seg.extend(raw)
        if len(seg) != size or hashlib.sha256(seg).hexdigest() != digest:
            raise ValueError('emotion segment checksum mismatch')
        # The key is a JSON string; find its closing quote (escape-aware)
        # rather than the first colon, which may occur inside the name.
        pos = 1
        while True:
            pos = seg.index(b'"', pos)
            backslashes = 0
            j = pos - 1
            while j >= 0 and seg[j:j + 1] == b'\\':
                backslashes += 1
                j -= 1
            if backslashes % 2 == 0:
                break
            pos += 1
        if seg[pos + 1:pos + 2] != b':' or loads(bytes(seg[:pos + 1])) != actor:
            raise ValueError('emotion segment actor mismatch')
        history[actor] = loads(bytes(seg[pos + 2:]))
        root_hasher.update(bytes.fromhex(digest))
        chunks.append(chunk_storage.sha(b'{' if i == 0 else b','))
        chunks.extend(keys)
        total += size + (1 if i else 0)
    if info['segments']:
        chunks.append(chunk_storage.sha(b'}'))
    else:
        chunks.append(chunk_storage.sha(b'{}'))
        total = 2
    if (root_hasher.hexdigest() != root_digest or chunks != info['chunks']
            or total != info['bytes']):
        raise ValueError('emotion archive checksum mismatch')
    from emotions import HistoryRows
    w['emotion_records'] = {k: HistoryRows(rows) for k, rows in history.items()}
    for rows in w['emotion_records'].values():
        rows._note_committed()
    return w
