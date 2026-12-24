"""Immutable, self-contained content-addressed snapshot archives.

Manifests enumerate independently compressed content-defined byte ranges. No
parent snapshots are required to read old history, including after a fork.

Manifest version 2 additionally records each chunk's decoded length
(``sizes``), so read_ranges can locate and verify only the chunks that
overlap the requested ranges. Version 1 manifests keep the original
full-verification read path. Full reads (read()) verify every chunk and
the full snapshot hash under both versions.
"""
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

MIN = 32 * 1024
# chunks() splits whole snapshots (capture, origin_archive fields). Its
# minimum is larger than MIN so a snapshot publishes fewer blobs: measured
# on a real origin, 128KiB cuts the blob count from 1,389 to 610 and the
# split time with it, while the steady-state dedup share only falls from
# 24.3% to 21.1% of bytes. _part_chunks() keeps the 32KiB grouping
# threshold: checkpoint and emotion parts average ~40-48KiB, and grouping
# them more coarsely would widen what a small change invalidates.
CHUNK_MIN = 128 * 1024
MAX = 256 * 1024
# JSON object/array delimiters offer cheap stable candidates. The following
# bytes decide cuts, so an insertion does not shift every subsequent chunk.
ANCHOR = re.compile(rb'[}\]],(?=["{])')
HASH = re.compile(r'[0-9a-f]{64}')


def reference(path):
    path = Path(path)
    return path.with_name(path.name + '.chunks')


def root_for(path):
    parent = Path(path).parent.parent
    return parent.parent if parent.name == 'origins' else parent


def chunks(raw):
    start=0
    cursor=CHUNK_MIN-2
    # Ignore anchors that cannot possibly be selected. Their traversal has no
    # effect on boundaries; after a cut, jump directly to the next minimum.
    while True:
        match=ANCHOR.search(raw,cursor)
        if match is None:break
        pos=match.end()
        while pos-start>MAX:
            yield raw[start:start+MAX]
            start+=MAX
        if pos-start>=CHUNK_MIN and hashlib.blake2s(raw[pos:pos+96],digest_size=2).digest()[0]==0:
            yield raw[start:pos]
            start=pos
            cursor=start+CHUNK_MIN-2
        else:
            cursor=max(pos,start+CHUNK_MIN-2)
    while len(raw)-start>MAX:
        yield raw[start:start+MAX]
        start+=MAX
    if start<len(raw):
        yield raw[start:]


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def sync_dir(path):
    if hasattr(os, 'O_DIRECTORY'):
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


_syncfs_cache = []


def _syncfs():
    """The syncfs callable for this platform, or None if unavailable.

    Python 3.12 has no os.syncfs, so on Linux the libc function is
    called through ctypes. Platforms without syncfs (for example
    macOS) return None and callers keep the per-blob fsync form.
    """
    if not _syncfs_cache:
        func = getattr(os, 'syncfs', None)
        if func is None:
            try:
                import ctypes
                libc = ctypes.CDLL(None, use_errno=True)
                raw = libc.syncfs
            except (ImportError, OSError, AttributeError):
                raw = None
            if raw is not None:
                raw.argtypes = [ctypes.c_int]
                raw.restype = ctypes.c_int

                def func(fd):
                    if raw(fd):
                        err = ctypes.get_errno()
                        raise OSError(err, os.strerror(err))
        _syncfs_cache.append(func)
    return _syncfs_cache[0]


def _sync_filesystem(path):
    """Flush every pending write on the filesystem holding path.

    Returns False when syncfs is unavailable; in that case writers
    have already fsynced each blob before it became visible, so no
    further flush is needed for the publication order to hold.
    """
    func = _syncfs()
    if func is None or os.environ.get('CIVCHAT_CHUNK_SYNC') == 'per-blob':
        return False
    fd = os.open(path, os.O_RDONLY)
    try:
        func(fd)
    finally:
        os.close(fd)
    return True


def atomic(path, data, immutable=False, sync=True):
    fd, tmp = tempfile.mkstemp(prefix=path.name+'.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            if immutable:
                if hasattr(os,'fchmod'):
                    os.fchmod(f.fileno(), 0o444)
                else:
                    os.chmod(tmp,0o444)
            f.flush()
            if sync:
                os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def blob(root, key):
    """Loose (unpacked) path for a chunk. Packed chunks have no such file;
    production readers must use blob_bytes/blob_size/blob_exists instead.
    blob() is kept for loose-store callers and tests that address a loose
    file directly (U19-e design point 1)."""
    if not isinstance(key, str) or not HASH.fullmatch(key):
        raise ValueError('invalid chunk hash')
    return Path(root)/'chunks'/key


# --- U19-e: physical packing -------------------------------------------------
# Logical chunks stay content-addressed and immutable; only their physical
# placement changes. Loose blobs (the hot, just-written form) are sealed into
# immutable pack files under chunks/packs/, indexed by chunks/pack_index.json
# mapping key -> [pack_id, offset, compressed_length]. Publication order is
# crash-safe: pack bytes are fsynced and every packed blob is re-read and
# verified from the pack file before the index that references them is
# atomically published, and loose files are removed only after the index is
# durable. A pack file
# with no index entry is an orphan: never read, reclaimable by
# reclaim_orphans(). Readers prefer the pack, then fall back to the loose
# file, so packed, loose and mixed stores all read identically.
PACK_MAX = 64 * 1024 * 1024
# A stored blob is the gzip form of one raw chunk, and a raw chunk is at
# most MAX bytes, so a legitimate compressed blob stays well under this
# bound (gzip adds only a small overhead to incompressible data). Pack
# index entries naming a longer read are rejected, and no reader ever
# asks a pack file for more than this many bytes for one chunk.
MAX_BLOB = MAX + 64 * 1024
_index_cache = {}


def _packs_dir(root):
    return Path(root)/'chunks'/'packs'


def _index_path(root):
    return Path(root)/'chunks'/'pack_index.json'


def _pack_path(root, pack_id):
    """Pack file for an index entry. The pack id is a content hash; any
    other value (including parent-directory references) is rejected, and
    the resolved path must stay inside the packs directory."""
    if not isinstance(pack_id, str) or not HASH.fullmatch(pack_id):
        raise ValueError('invalid pack id')
    packs = _packs_dir(root).resolve()
    path = (packs/(pack_id + '.pack')).resolve()
    if path.parent != packs:
        raise ValueError('pack path outside pack directory')
    return path


def decompress_chunk(data):
    """Decompress one chunk, enforcing the raw size limit while the
    data is produced: at most MAX+1 bytes are ever materialised, so an
    oversized result is rejected without first expanding it in full."""
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
        raw = f.read(MAX + 1)
    if len(raw) > MAX:
        raise ValueError('chunk decompressed size exceeds limit')
    return raw


def pack_index(root):
    path = _index_path(root)
    if not path.is_file():
        return {}
    stat = path.stat()
    cache_key = (str(path), stat.st_mtime_ns, stat.st_size)
    if cache_key not in _index_cache:
        data = json.loads(path.read_bytes())
        if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('entries'), dict):
            raise ValueError('invalid pack index')
        for key, entry in data['entries'].items():
            if not HASH.fullmatch(key) or not (isinstance(entry, list) and len(entry) == 3
                    and isinstance(entry[0], str) and HASH.fullmatch(entry[0])
                    and all(type(v) is int and v >= 0 for v in entry[1:])
                    and entry[2] <= MAX_BLOB):
                raise ValueError('invalid pack index entry')
        _index_cache.clear()
        _index_cache[cache_key] = data['entries']
    return _index_cache[cache_key]


def is_packed(root, key):
    return key in pack_index(root)


def blob_bytes(root, key):
    if not isinstance(key, str) or not HASH.fullmatch(key):
        raise ValueError('invalid chunk hash')
    entry = pack_index(root).get(key)
    if entry is not None:
        pack_id, offset, length = entry
        try:
            with _pack_path(root, pack_id).open('rb') as f:
                if offset + length > f.seek(0, os.SEEK_END):
                    raise ValueError('pack entry outside pack file: ' + key)
                f.seek(offset)
                data = f.read(length)
            if len(data) != length:
                raise ValueError('pack entry truncated: ' + key)
            return data
        except (OSError, ValueError):
            # A missing or damaged pack must not hide a readable loose
            # copy (one survives when packing was interrupted after the
            # index was published but before the loose files were
            # removed). Fall back to it; re-raise when there is none.
            loose = blob(root, key)
            if loose.is_file():
                return loose.read_bytes()
            raise
    return blob(root, key).read_bytes()


def blob_size(root, key):
    entry = pack_index(root).get(key)
    if entry is not None and _pack_path(root, entry[0]).is_file():
        return entry[2]
    return blob(root, key).stat().st_size


def blob_exists(root, key):
    """True only when the chunk's bytes are actually on disk: a loose
    file, or a pack file that exists and is large enough to hold the
    index entry's range. An index entry by itself proves nothing."""
    if not isinstance(key, str) or not HASH.fullmatch(key):
        raise ValueError('invalid chunk hash')
    if blob(root, key).is_file():
        return True
    entry = pack_index(root).get(key)
    if entry is None:
        return False
    pack = _pack_path(root, entry[0])
    return pack.is_file() and pack.stat().st_size >= entry[1] + entry[2]


def blob_intact(root, key):
    """True only if the stored blob decodes to bytes hashing to its key.

    Existence alone (blob_exists) does not establish this: a corrupt blob
    must not be trusted by deduplication or by manifest reuse, or the
    corruption is carried into every new checkpoint that reuses it (E-17).
    """
    try:
        raw = decompress_chunk(blob_bytes(root, key))
    except Exception:
        return False
    return len(raw) <= MAX and sha(raw) == key


def _publish_index(root, entries):
    path = _index_path(root)
    path.parent.mkdir(exist_ok=True)
    atomic(path, json.dumps(dict(version=1, entries=entries), separators=(',', ':')).encode())
    sync_dir(path.parent)


def pack_loose(root, max_pack_bytes=PACK_MAX):
    """Seal every loose blob not yet in the index into immutable packs.

    Returns counts. Publication order per pack: write the pack file,
    verify every blob from the pack file itself (decompress + raw
    hash == key), publish the index, and only then remove the loose
    files. Because the index is published after verification, a failed
    pack leaves the loose store untouched and readable; the unverified
    pack file stays an unread orphan for reclaim_orphans().
    """
    root = Path(root)
    pool = root/'chunks'
    index = dict(pack_index(root))
    loose = sorted(p.name for p in pool.iterdir()
                   if p.is_file() and HASH.fullmatch(p.name) and p.name not in index) if pool.is_dir() else []
    result = dict(packs=0, blobs=0, bytes=0, loose_remaining=len(loose))
    groups, group, group_bytes = [], [], 0
    for key in loose:
        size = (pool/key).stat().st_size
        if group and group_bytes + size > max_pack_bytes:
            groups.append(group); group, group_bytes = [], 0
        group.append((key, size)); group_bytes += size
    if group:
        groups.append(group)
    packs_dir = _packs_dir(root); packs_dir.mkdir(parents=True, exist_ok=True)
    for group in groups:
        pack_id = sha(''.join(k for k, _ in group).encode())
        pack_path = packs_dir/(pack_id + '.pack')
        entries, offset, payload = {}, 0, bytearray()
        for key, size in group:
            data = (pool/key).read_bytes()
            if len(data) != size:
                raise ValueError('loose blob changed while packing: ' + key)
            entries[key] = [pack_id, offset, size]
            payload.extend(data); offset += size
        payload = bytes(payload)
        # An existing pack file is trusted only if its bytes are exactly
        # the payload: a same-size leftover from an interrupted pack may
        # be corrupt, so size alone never suffices.
        if not (pack_path.is_file() and pack_path.read_bytes() == payload):
            atomic(pack_path, payload, immutable=True)
        sync_dir(packs_dir)
        # Verify from the pack file itself, before the index is
        # published: until publication the pack is an unread orphan, so
        # a verification failure cannot strand the store on a bad pack.
        pack_data = pack_path.read_bytes()
        for key, entry in entries.items():
            raw = decompress_chunk(pack_data[entry[1]:entry[1] + entry[2]])
            if len(raw) > MAX or sha(raw) != key:
                raise ValueError('pack verification failed: ' + key)
        # Index is published only after the pack bytes are durable
        # and verified.
        index.update(entries)
        _publish_index(root, index)
        sync_dir(pool)
        for key in entries:
            (pool/key).unlink()
        sync_dir(pool)
        result['packs'] += 1; result['blobs'] += len(entries); result['bytes'] += len(payload)
    result['loose_remaining'] = sum(1 for p in pool.iterdir()
                                    if p.is_file() and HASH.fullmatch(p.name)) if pool.is_dir() else 0
    return result


def reclaim_orphans(root):
    """Remove pack files no index entry references, and loose duplicates of
    packed blobs (both are unreachable leftovers of an interrupted pack)."""
    root = Path(root)
    index = pack_index(root)
    removed = 0
    packs_dir = _packs_dir(root)
    if packs_dir.is_dir():
        live = {entry[0] + '.pack' for entry in index.values()}
        for f in packs_dir.iterdir():
            if f.is_file() and f.name not in live:
                f.chmod(0o644); f.unlink(); removed += 1
        if removed:
            sync_dir(packs_dir)
    pool = root/'chunks'
    if pool.is_dir():
        dup = [p for p in pool.iterdir() if p.is_file() and HASH.fullmatch(p.name) and p.name in index]
        for p in dup:
            p.unlink()
        if dup:
            sync_dir(pool); removed += len(dup)
    return removed


def migrate_packs(root, dry_run=False):
    """Offline packing of an existing store (U19-e design point 3).

    Logical content is untouched: manifests still name the same chunk keys.
    Verification is per-blob inside pack_loose plus the caller's read-back;
    dry_run only reports how many loose files would be sealed.
    """
    root = Path(root)
    pool = root/'chunks'
    index = pack_index(root)
    loose = [p for p in pool.iterdir() if p.is_file() and HASH.fullmatch(p.name) and p.name not in index] if pool.is_dir() else []
    if dry_run:
        return dict(blobs=len(loose), bytes=sum(p.stat().st_size for p in loose), dry_run=True)
    result = pack_loose(root)
    result['dry_run'] = False
    return result


def manifest(path):
    info = json.loads(reference(path).read_bytes())
    if info.get('version') not in (1, 2) or not isinstance(info.get('chunks'), list):
        raise ValueError('invalid chunk manifest')
    if not isinstance(info.get('bytes'), int) or info['bytes'] < 0:
        raise ValueError('invalid chunk length')
    if not isinstance(info.get('sha256'), str) or not HASH.fullmatch(info['sha256']):
        raise ValueError('invalid manifest hash')
    for key in info['chunks']:
        if not isinstance(key,str) or not HASH.fullmatch(key):raise ValueError('invalid chunk hash')
    if info['version'] == 2:
        # Version 2 records each chunk's decoded length so a range read can
        # locate the overlapping chunks without decoding the whole snapshot.
        sizes = info.get('sizes')
        if (not isinstance(sizes, list) or len(sizes) != len(info['chunks'])
                or any(type(s) is not int or not 0 < s <= MAX for s in sizes)
                or sum(sizes) != info['bytes']):
            raise ValueError('invalid chunk sizes')
    return info


def read(path):
    info = manifest(path)
    root = root_for(path)
    out = bytearray()
    for key in info['chunks']:
        raw = decompress_chunk(blob_bytes(root,key))
        if len(raw)>MAX or sha(raw)!=key:
            raise ValueError('chunk checksum mismatch: '+key)
        out.extend(raw)
        if len(out)>info['bytes']:
            raise ValueError('chunk manifest length mismatch')
    if len(out)!=info['bytes'] or sha(out)!=info['sha256']:
        raise ValueError('snapshot checksum mismatch')
    return bytes(out)


def read_ranges(path,ranges,expected_sha, *, verified=None):
    """Verify the chunks behind the requested ranges, retain only slices.

    Version 1 manifests verify every chunk and the full snapshot. Version 2
    manifests record each chunk's decoded length, so only the chunks that
    overlap a requested range are read, decoded and checked; chunks no range
    touches are not verified by this call and the full snapshot hash is not
    recomputed (their corruption surfaces when they are read, or in a full
    read). The returned ranges themselves are always fully checked.
    """
    info=manifest(path)
    if info['sha256']!=expected_sha:raise ValueError('snapshot checksum mismatch')
    root=root_for(path)
    ordered=sorted((start,end,name) for name,(start,end) in ranges.items())
    if any(type(a) is not int or type(b) is not int or not 0<=a<b<=info['bytes'] for a,b,_ in ordered):
        raise ValueError('invalid snapshot range')
    # A process-local proof is reusable only after reading and hashing the
    # compressed blobs it rests on again. File metadata alone is not a
    # corruption check. Identical compressed bytes imply identical decoded
    # bytes, even across an external gate wait. Under version 1 the proof
    # covers every chunk; under version 2 it covers the chunks the ranges
    # overlap, which are the only chunks the returned fields rest on.
    cache_key=(str(Path(path).resolve()),expected_sha,tuple(ordered),tuple(info['chunks']),info['bytes'])
    if verified is not None and cache_key in verified:
        hashes,fields=verified[cache_key]
        if all(sha(blob_bytes(root,key))==recorded for key,recorded in hashes.items()):
            return fields.copy()
        del verified[cache_key]
    if info['version']==2:
        return _read_ranges_located(info,root,ordered,verified,cache_key)
    out={name:bytearray() for _,_,name in ordered}
    digest=hashlib.sha256();pos=0;hashes={}
    for key in info['chunks']:
        compressed=blob_bytes(root,key)
        if verified is not None:hashes[key]=sha(compressed)
        raw=decompress_chunk(compressed)
        if len(raw)>MAX or sha(raw)!=key:raise ValueError('chunk checksum mismatch: '+key)
        end=pos+len(raw)
        if end>info['bytes']:raise ValueError('chunk manifest length mismatch')
        digest.update(raw)
        for a,b,name in ordered:
            if a<end and b>pos:
                out[name].extend(raw[max(a-pos,0):min(b-pos,len(raw))])
        pos=end
    if pos!=info['bytes'] or digest.hexdigest()!=expected_sha:raise ValueError('snapshot checksum mismatch')
    fields={name:bytes(part) for name,part in out.items()}
    if verified is not None:verified[cache_key]=(hashes,fields.copy())
    return fields


def _read_ranges_located(info,root,ordered,verified,cache_key):
    """Version 2 range read: the recorded chunk lengths locate the chunks
    that overlap a requested range; only those are read and verified."""
    starts=[];pos=0
    for size in info['sizes']:
        starts.append(pos);pos+=size
    out={name:bytearray() for _,_,name in ordered}
    hashes={}
    for index,key in enumerate(info['chunks']):
        start=starts[index];end=start+info['sizes'][index]
        if not any(a<end and b>start for a,b,_ in ordered):
            continue
        compressed=blob_bytes(root,key)
        if verified is not None:hashes[key]=sha(compressed)
        raw=decompress_chunk(compressed)
        if len(raw)!=info['sizes'][index] or sha(raw)!=key:
            raise ValueError('chunk checksum mismatch: '+key)
        for a,b,name in ordered:
            if a<end and b>start:
                out[name].extend(raw[max(a-start,0):min(b-start,len(raw))])
    fields={name:bytes(part) for name,part in out.items()}
    if verified is not None:verified[cache_key]=(hashes,fields.copy())
    return fields


def store_parts(root,parts):
    """Store ordered immutable byte parts. Consume fully before publishing."""
    root=Path(root);pool=root/'chunks';pool.mkdir(exist_ok=True)
    from concurrent.futures import ThreadPoolExecutor
    from collections import deque
    pending=deque();scheduled=set();written=[]
    # Default 8 workers (raised from 4 on 2026-12-22). Capture runs
    # synchronously inside play.advance, after the season step and
    # before the rest of the advance, so the workers do not compete
    # with the simulation in the same process; they overlap the main
    # thread's splitting and hashing. On the U6f material after the
    # syncfs, gzip-level and chunk-minimum changes, an empty-store
    # write on the workspace filesystem took a median 2.478s with 4
    # workers and 2.377s with 8 (8 runs each, load average roughly
    # 1-4 on a 4-CPU VM), with total CPU time unchanged, so the wider
    # pool costs no extra CPU work. CIVCHAT_CHUNK_WORKERS still
    # overrides the default, capped at 8, for hosts where fewer
    # concurrent writers are wanted.
    workers=max(1,min(8,int(os.environ.get('CIVCHAT_CHUNK_WORKERS','8'))))
    # Per-blob fsync dominates the write cost on the workspace
    # filesystem (U6f: serial 88.600s for 1,389 blobs, against a 6.804s
    # median for writing without fsync and one syncfs at the end).
    # When syncfs is available, blobs are written without fsync and
    # flushed together below, before any caller can publish a manifest
    # naming them. CIVCHAT_CHUNK_SYNC=per-blob restores the old form.
    batched=_syncfs() is not None and os.environ.get('CIVCHAT_CHUNK_SYNC')!='per-blob'
    def store(dest,part):
        # U19-c raised gzip from 3 to 6 for ratio (0.2005 -> 0.1741);
        # lowered back to 3 on 2026-12-22 for write cost. On the U6f
        # material (108MB, 1,389 chunks) serial compression roughly
        # halves and the whole write falls about 13%, while new blobs
        # grow about 16% (level 4: about 9% larger, less time saved).
        # Existing blobs are not rewritten, so only new writes grow.
        # Blob identity uses the raw-content hash and readers accept
        # any level, so existing stores and mixed levels remain valid.
        atomic(dest,gzip.compress(part,compresslevel=3,mtime=0),immutable=True,sync=not batched)
        written.append(dest)
    # Bounded submissions overlap hashing, compression and disk latency;
    # the manifest is never published early.
    with ThreadPoolExecutor(max_workers=workers) as executor:
        for part in parts:
            key=sha(part)
            dest=pool/key
            if key not in scheduled and not (blob_exists(root, key) and blob_intact(root, key)):
                if blob_exists(root, key) and is_packed(root, key):
                    # A corrupt packed blob cannot be shadowed by a loose
                    # write (readers prefer the pack); surface it instead of
                    # silently carrying the corruption forward (E-17).
                    raise ValueError('chunk checksum mismatch: ' + key)
                scheduled.add(key)
                if workers==1:store(dest,part)
                else:
                    pending.append(executor.submit(store,dest,part))
                    if len(pending)>=2*workers:pending.popleft().result()
            yield key
        for job in pending:job.result()
    if batched:
        # One flush for every blob written above, before the caller
        # publishes a manifest naming them. It runs even when nothing
        # was written here: a concurrent writer may have replaced a
        # blob this call then treated as already stored, and that
        # blob is durable only once a syncfs has covered it. If the
        # flush itself fails, fsync each written blob individually
        # rather than publishing on an unflushed store.
        try:
            _sync_filesystem(pool)
        except OSError:
            for dest in written:
                with dest.open('rb') as stream:
                    os.fsync(stream.fileno())
    sync_dir(pool)
    sync_dir(root)

def write(path, raw, *, previous=None, digest=None):
    path = Path(path)
    root = root_for(path)
    pool = root/'chunks'
    pool.mkdir(exist_ok=True)
    digest=sha(raw) if digest is None else digest
    return _publish(path, len(raw), digest, lambda: chunks(raw), previous)


def _part_chunks(parts):
    buffer = bytearray()
    for part in parts:
        if len(part) > MAX:
            if buffer:
                yield bytes(buffer)
                buffer.clear()
            yield from chunks(part)
        else:
            if buffer and len(buffer) + len(part) > MAX:
                yield bytes(buffer)
                buffer.clear()
            buffer.extend(part)
            if len(buffer) >= MIN:
                yield bytes(buffer)
                buffer.clear()
    if buffer:
        yield bytes(buffer)


def write_parts(path, parts, *, previous=None):
    """Store ordered byte parts, grouping small parts and splitting oversized ones."""
    # Materialize first: parts may be a one-shot iterator, and _publish
    # traverses the sequence a second time. Without this, an iterator is
    # already exhausted at that point and an empty manifest is published
    # under the digest of the full content (E-01).
    parts = list(parts)
    digest = hashlib.sha256()
    size = 0
    for part in parts:
        size += len(part)
        digest.update(part)
    return _publish(Path(path), size, digest.hexdigest(), lambda: _part_chunks(parts), previous)


def _publish(path, size, digest, pieces_factory, previous):
    root = root_for(path)
    if previous is not None and root_for(previous)==root and reference(previous).is_file():
        old=manifest(previous)
        if old['bytes']==size and old['sha256']==digest and all(blob_intact(root,k) for k in old['chunks']):
            # A visible blob is no longer necessarily durable: its
            # writer flushes once at the end of store_parts, which may
            # not have run yet. Flush before publishing a manifest
            # that names those blobs.
            if (root/'chunks').is_dir():
                _sync_filesystem(root/'chunks')
            atomic(reference(path),reference(previous).read_bytes())
            sync_dir(path.parent)
            return old
    sizes=[]
    def pieces():
        for piece in pieces_factory():
            sizes.append(len(piece))
            yield piece
    keys=list(store_parts(root,pieces()))
    info = dict(version=2, bytes=size, sha256=digest, chunks=keys, sizes=sizes)
    atomic(reference(path), json.dumps(info,separators=(',',':')).encode())
    sync_dir(path.parent)
    return info


def referenced_keys(root, checkpoint):
    """Only chunk keys reachable from the selected checkpoint and bundled origins."""
    root=Path(root)
    files=list((root/checkpoint).glob('*.json.chunks'))
    if (root/'origins').is_dir():
        files.extend(p for p in (root/'origins').glob('*/world.json.chunks') if HASH.fullmatch(p.parent.name))
    keys=set()
    for ref in files:
        original=ref.with_name(ref.name[:-len('.chunks')])
        keys.update(manifest(original)['chunks'])
    import origin_archive
    for directory in (root/'origins').glob('*'):
        if HASH.fullmatch(directory.name) and (directory/origin_archive.FILE).is_file():
            keys.update(origin_archive.keys(directory,directory.name))
    return sorted(keys)


def referenced(root, checkpoint):
    """Loose files for referenced chunks. Packed chunks have no loose file;
    callers that must cover them use referenced_keys + blob_bytes, or the
    pack files from referenced_pack_files (fork/package/export paths)."""
    root=Path(root)
    return [blob(root,key) for key in referenced_keys(root,checkpoint) if blob(root,key).is_file()]


def referenced_pack_files(root, keys):
    """Distinct pack files holding any of the given keys."""
    index = pack_index(root)
    return sorted({_pack_path(root, index[key][0]) for key in keys if key in index})


def link_immutable(src, dest):
    """Independently named files, sharing immutable inode data when possible."""
    try:
        os.link(src,dest)
    except OSError:
        shutil.copy2(src,dest)
    return str(dest)


def fork_chunks(source, dest, checkpoint):
    """Reproduce the fork's immutable sharing at pack granularity (U19-e
    design point 2): loose chunks are hardlinked as before; packed chunks
    share by hardlinking the whole pack file they live in, and the dest
    index names only the referenced keys in it. The dest stays
    self-contained and independent once the source is gone; unreferenced
    blobs inside a shared pack are physically present but unreachable
    through the dest index, exactly as extra loose blobs never were."""
    keys=referenced_keys(source,checkpoint)
    if not keys:
        return
    dest=Path(dest); source=Path(source)
    (dest/'chunks').mkdir()
    index=pack_index(source)
    loose=[k for k in keys if k not in index]
    for key in loose:
        link_immutable(blob(source,key),dest/'chunks'/key)
    packed=[k for k in keys if k in index]
    if packed:
        packs_dir=dest/'chunks'/'packs'; packs_dir.mkdir()
        for pack_file in referenced_pack_files(source,packed):
            link_immutable(pack_file,packs_dir/pack_file.name)
        _publish_index(dest,{k:index[k] for k in packed})
        sync_dir(packs_dir)
    # Hardlinked (or copied) blob data may not be durable yet if its
    # writer has not reached its end-of-store flush; cover it here so
    # the dest names never outlive the data they name.
    _sync_filesystem(dest/'chunks')
    sync_dir(dest/'chunks')


def migrate(root, dry_run=False):
    """Offline conversion, byte-verification before removal of old files."""
    root=Path(root)
    marker=(root/'LATEST').read_text().strip()
    if not re.fullmatch(r'season-[0-9]+(?:-[0-9a-f]+)?',marker) or not (root/marker).is_dir():
        raise ValueError('invalid save marker')
    from checkpoint_storage import read_bytes, compressed
    paths=[]
    for folder in sorted(root.glob('season-*')):
        if folder.is_dir() and not folder.is_symlink() and re.fullmatch(r'season-[0-9]+(?:-[0-9a-f]+)?',folder.name):
            paths.extend(folder/name for name in ('world.json','emotion_history.json'))
    paths.extend(d/'world.json' for d in sorted((root/'origins').glob('*')) if d.is_dir() and HASH.fullmatch(d.name))
    result=dict(files=0,old_bytes=0,new_blobs=0,dry_run=dry_run)
    for path in paths:
        old=[p for p in (path,compressed(path)) if p.is_file()]
        if not old:
            continue
        result['files']+=1
        result['old_bytes']+=sum(p.stat().st_size for p in old)
        if dry_run:
            continue
        raw=read_bytes(path)
        # On migration, all old copies must match even after an interrupted run.
        for p in old:
            if (gzip.decompress(p.read_bytes()) if p==compressed(path) else p.read_bytes())!=raw:
                raise ValueError('conflicting old snapshot: '+str(p))
        if path.parent.parent.name=='origins' and sha(raw)!=path.parent.name:
            raise ValueError('origin checksum mismatch: '+str(path))
        if not reference(path).is_file():
            write(path,raw)
        if read(path)!=raw:
            raise ValueError('migration verification failed: '+str(path))
        for p in old:
            p.unlink()
        sync_dir(path.parent)
    if (root/'chunks').is_dir():
        result['new_blobs']=sum(1 for p in (root/'chunks').iterdir() if HASH.fullmatch(p.name))
    return result


if __name__ == '__main__':
    # Offline store maintenance (U19-e): python chunk_storage.py pack <root>
    # [--dry-run] | reclaim <root>. Hot writes never pack; sealing is an
    # explicit operational step, like event_archive's archive command.
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('command', choices=['pack', 'reclaim'])
    ap.add_argument('root', type=Path)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()
    if args.command == 'pack':
        print(json.dumps(migrate_packs(args.root, dry_run=args.dry_run)))
    else:
        print(json.dumps(dict(reclaimed=reclaim_orphans(args.root))))
