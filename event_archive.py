"""Immutable, content-addressed event blocks; only published segments are moved.

SQLite remains authoritative for lineage, hot rows and indexes. Cold payloads
are kept as losslessly compressed blocks with independently verified hashes.
Archiving is an explicit offline operation, never on the simulation hot path.
"""
from bisect import bisect_left
from contextlib import closing
import gzip
import hashlib
import json
import os
from pathlib import Path
import sqlite3

import event_schema
import event_subject_index as subjects
from event_codec import decode
from chunk_storage import atomic, sync_dir, link_immutable

BLOCK_ROWS=4096
DIRECTORY='event_blocks'


def _key(db,segment):
    row=db.execute('SELECT key FROM segment_names WHERE name=?',(segment,)).fetchone()
    return row[0] if row else None


def refs(db,segment):
    if not event_schema.compact(db):return []
    return db.execute('SELECT first_id,last_id,min_period,max_period,kinds,digest FROM event_blocks WHERE segment=? ORDER BY first_id',(_key(db,segment),)).fetchall()


def block_path(root,digest):
    if not isinstance(digest,str) or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):
        raise ValueError('invalid event block digest')
    return Path(root)/DIRECTORY/(digest+'.gz')


def _raw(rows):
    return '\n'.join(json.dumps(r,ensure_ascii=False,separators=(',',':')) for r in rows).encode('utf-8')


def _lines(root,ref):
    first,last,*_,digest=ref
    raw=gzip.decompress(block_path(root,digest).read_bytes())
    if hashlib.sha256(raw).hexdigest()!=digest:raise ValueError('event block checksum mismatch')
    lines=raw.splitlines()
    if len(lines)!=last-first+1:raise ValueError('event block ID mismatch')
    return lines


def _load(root,ref):
    first,last,lo,hi,kinds,digest=ref
    rows=[json.loads(line) for line in _lines(root,ref)]
    if any(r[0]!=first+i for i,r in enumerate(rows)):
        raise ValueError('event block ID mismatch')
    if min(r[1] for r in rows)!=lo or max(r[1] for r in rows)!=hi or sorted({r[2] for r in rows})!=json.loads(kinds):
        raise ValueError('event block metadata mismatch')
    return rows


def rows(root,db,segment,*,kind=None,period=None,ids=None,reverse=False,limit=None):
    """Return None for a hot segment; cold rows contain original logical text."""
    blocks=refs(db,segment)
    if not blocks:return None
    if limit is not None and limit<=0:return []
    if ids is not None:
        ids=sorted(set(ids))
        wanted=set(ids)
    else:wanted=None
    out=[]
    for ref in reversed(blocks) if reverse else blocks:
        first,last,lo,hi,kinds,_=ref
        if period is not None and not lo<=period<=hi:continue
        if kind is not None and kind not in json.loads(kinds):continue
        if ids is not None:
            i=bisect_left(ids,first)
            if i==len(ids) or ids[i]>last:continue
            matching=ids[i:bisect_left(ids,last+1)]
            positions=[ident-first for ident in matching]
        else:positions=range(last-first+1)
        # Verify the entire immutable block, but deserialize only requested
        # rows. In particular an actor lookup need not parse thousands of
        # unrelated JSON objects in each matching block.
        lines=_lines(root,ref)
        for pos in reversed(positions) if reverse else positions:
            ident,p,k,payload,is_text=json.loads(lines[pos])
            if ident!=first+pos:raise ValueError('event block ID mismatch')
            if (kind is None or k==kind) and (period is None or p==period) and (wanted is None or ident in wanted):
                out.append((ident,p,k,payload))
                if limit is not None and len(out)>=limit:return out
    return out


def files(root):
    root=Path(root);path=root/'events.sqlite'
    if not path.is_file():return []
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        if not event_schema.compact(db):return []
        return [block_path(root,r[0]) for r in db.execute('SELECT DISTINCT digest FROM event_blocks ORDER BY digest')]


def fork(source,dest):
    paths=files(source)
    if paths:
        folder=Path(dest)/DIRECTORY;folder.mkdir()
        for src in paths:link_immutable(src,folder/src.name)


def _publish_block(root,rows):
    raw=_raw(rows);digest=hashlib.sha256(raw).hexdigest()
    target=block_path(root,digest)
    if not target.exists():atomic(target,gzip.compress(raw,compresslevel=6,mtime=0),immutable=True)
    ref=(rows[0][0],rows[-1][0],min(r[1] for r in rows),max(r[1] for r in rows),
         json.dumps(sorted({r[2] for r in rows}),ensure_ascii=False,separators=(',',':')),digest)
    if _load(root,ref)!=rows:raise ValueError('event block verification failed')
    return ref


def check_coverage(root,db,segment,first,last,*,full=False):
    blocks=refs(db,segment)
    if blocks:
        if blocks[0][0]!=first or blocks[-1][1]!=last or any(b[0]!=a[1]+1 for a,b in zip(blocks,blocks[1:])):
            raise ValueError('event block coverage mismatch')
        if full and db.execute('SELECT 1 FROM events WHERE segment=? LIMIT 1',(segment,)).fetchone():
            raise ValueError('archived segment also has hot rows')
        for ref in blocks:
            if not block_path(root,ref[-1]).is_file():raise ValueError('event block missing')
            if full:_load(root,ref)
        return
    # A segment without blocks is hot: its rows live in the events
    # table. The count/span check is a single aggregate query, cheap
    # enough to run at every verification level -- without it a light
    # check cannot detect missing hot rows at all.
    n,lo,hi=db.execute('SELECT count(*),min(id),max(id) FROM events WHERE segment=?',(segment,)).fetchone()
    if n!=max(0,last-first+1) or (n and (lo!=first or hi!=last)):
        raise ValueError('event row coverage mismatch')
    if full:
        # E-15: full verification decodes and checks every hot row's
        # payload, as _load does for archived blocks. Count/span
        # alone cannot see a payload that no longer decodes, is not
        # JSON, or disagrees with its id/period/kind columns -- and
        # the subject-index rebuild in verify() cannot see the last
        # of those either, since it reads only the payload.
        expected=first
        for ident,period,kind,payload in db.execute(
                'SELECT id,period,kind,payload FROM events '
                'WHERE segment=? ORDER BY id',(segment,)):
            if ident!=expected:
                raise ValueError('event row coverage mismatch')
            expected+=1
            try:
                event=json.loads(decode(payload))
            except Exception as exc:
                raise ValueError(
                    'event row payload is corrupt (segment %r, id %r)'
                    %(segment,ident)) from exc
            if not isinstance(event,dict) or event.get('id')!=ident \
                    or event.get('period')!=period \
                    or event.get('kind')!=kind:
                raise ValueError(
                    'event row payload identity mismatch '
                    '(segment %r, id %r)'%(segment,ident))


def _check_subject_index(root,db,segments):
    """Rebuild the per-subject index from the event payloads and
    compare it with the stored index (review 172).

    The payloads are authoritative; the index is derived. A segment
    whose payloads cannot be indexed (subjects.add refuses, e.g.
    legacy non-array parents) must have no stored index entry, and an
    indexed segment's stored rows must equal the rebuilt ones exactly.
    """
    if segments and not subjects.exists(db):
        raise ValueError('event subject index missing')
    expected={}
    for segment,first,last in segments:
        blocks=refs(db,segment)
        if blocks:
            payloads=[row[3] for ref in blocks for row in _load(root,ref)]
        else:
            payloads=[decode(p) for (p,) in db.execute(
                'SELECT payload FROM events WHERE segment=? ORDER BY id',
                (segment,))]
        index={};ok=True
        for raw in payloads:
            if not subjects.add(index,json.loads(raw)):ok=False;break
        if ok:expected[segment]=index
    stored_segments={r[0] for r in db.execute('SELECT segment FROM event_subject_segments')}
    if stored_segments!=set(expected):
        raise ValueError('event subject index segment set mismatch')
    for segment,index in expected.items():
        stored={actor:ids for actor,ids in db.execute(
            'SELECT actor,ids FROM event_subjects WHERE segment=?',(segment,))}
        rebuilt={actor:subjects.pack(ids) for actor,ids in index.items()}
        if stored!=rebuilt:
            raise ValueError('event subject index mismatch for segment %r'%(segment,))


def verify(root):
    """Full verification of every segment in the store.

    The returned 'events' count covers only the LATEST lineage -- the
    finalized history a reader of this run actually sees. Segments the
    lineage does not reach (leftovers of interrupted or superseded
    publishes) are still fully checked, but their events are reported
    separately as 'orphan_events' so the two are never conflated
    (contrast logical_digest, whose count deliberately includes
    orphans as a store-wide checksum).

    Two distinct things are verified: the physical integrity of the
    store (DB integrity, segment coverage, block contents, and the
    per-subject index rebuilt from the payloads) and the logical
    completeness of the finalized history. The second requires
    LATEST: a LATEST that names a checkpoint the lineage cannot
    resolve fails the verification outright (review 170), and a
    missing LATEST leaves the finalized history unverifiable, which
    is reported as verified=False with every segment counted as an
    orphan instead of silently counting all events as finalized
    (review 171).
    """
    root=Path(root)
    with closing(sqlite3.connect((root/'events.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
        if db.execute('PRAGMA integrity_check').fetchone()!=('ok',):raise ValueError('event DB integrity check failed')
        latest=(root/'LATEST').read_text().strip() if (root/'LATEST').is_file() else None
        lineage_verified=latest is not None
        if latest is not None:
            from event_journal import lineage
            rows,unresolved=lineage(db,latest)
            # A fully resolved lineage ends at the root checkpoint,
            # whose parent is '' (or None); any other leftover name
            # is a checkpoint the lineage could not resolve.
            if unresolved or not rows:
                raise ValueError('LATEST checkpoint %r is not in the journal lineage'%(latest,))
            chain={seg for _,seg,_,_ in rows}
        else:
            chain=set()
        segments=list(db.execute('SELECT segment,first_id,last_id FROM segments'))
        count=0;orphans=0
        for segment,first,last in segments:
            check_coverage(root,db,segment,first,last,full=True)
            if segment in chain:count+=max(0,last-first+1)
            else:orphans+=max(0,last-first+1)
        _check_subject_index(root,db,segments)
    return dict(events=count,orphan_events=orphans,
                verified=lineage_verified,lineage_verified=lineage_verified)


def logical_digest(root):
    """Storage-independent checksum of every event and segment, including orphans."""
    root=Path(root)
    h=hashlib.sha256();count=0
    with closing(sqlite3.connect((root/'events.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
        names={r[0] for r in db.execute('SELECT DISTINCT segment FROM events')}
        if event_schema.compact(db):
            names.update(r[0] for r in db.execute('SELECT DISTINCT s.name FROM event_blocks b JOIN segment_names s ON s.key=b.segment'))
        def payloads(segment):
            cold=refs(db,segment)
            if cold:
                for ref in cold:
                    for ident,period,kind,payload,_ in _load(root,ref):
                        yield ident,period,kind,payload
            else:
                for ident,period,kind,payload in db.execute('SELECT id,period,kind,payload FROM events WHERE segment=? ORDER BY id',(segment,)):
                    yield ident,period,kind,decode(payload)
        for segment in sorted(names):
            for ident,period,kind,text in payloads(segment):
                h.update(json.dumps([segment,ident,period,kind,text],ensure_ascii=False,separators=(',',':')).encode())
                h.update(b'\n');count+=1
        segments=list(db.execute('SELECT * FROM segments ORDER BY checkpoint'))
    return count,h.hexdigest(),segments


def require_closed(path):
    """Refuse to copy events.sqlite while a journal/WAL sidecar may
    still hold un-checkpointed rows (E-09).  Copying only the main
    file would silently drop those rows; the archive path has always
    refused this, and fork/package now refuse it the same way."""
    path = Path(path)
    if any(path.with_name(path.name + s).exists()
           for s in ('-wal', '-journal', '-shm')):
        raise ValueError(
            'event journal must be closed before copying events.sqlite')


def archive(root,keep_segments=2):
    """Offline: publish immutable files and atomically replace hot rows per segment."""
    if keep_segments<0:raise ValueError('keep_segments must be nonnegative')
    root=Path(root);path=root/'events.sqlite'
    if not path.is_file():return dict(events=0,segments=0)
    if any(path.with_name(path.name+s).exists() for s in ('-wal','-journal','-shm')):
        raise ValueError('event journal must be closed before archiving')
    from event_journal import lineage
    before=path.stat().st_size
    result=dict(events=0,segments=0,blocks=0,skipped=0)
    with closing(sqlite3.connect(path)) as db:
        if not event_schema.compact(db):raise ValueError('run optimize-events before archiving')
        (root/DIRECTORY).mkdir(exist_ok=True)
        chain,_=lineage(db,(root/'LATEST').read_text().strip())
        nonempty=[r for r in chain if r[3]>=r[2]]
        chosen=nonempty[:-keep_segments] if keep_segments else nonempty
        for _,segment,first,last in chosen:
            if refs(db,segment):continue
            # Keep the write lock throughout the move; interrupted moves leave
            # only unreferenced immutable files, never missing committed data.
            with db:
                db.execute('BEGIN IMMEDIATE')
                index={};block=[];metadata=[];next_id=first;valid=True
                cursor=db.execute('SELECT id,period,kind,payload FROM events WHERE segment=? ORDER BY id',(segment,))
                for ident,period,kind,payload in cursor:
                    if ident!=next_id:raise ValueError('event archive sequence gap')
                    next_id+=1
                    raw=decode(payload);event=json.loads(raw)
                    if event.get('id')!=ident or event.get('period')!=period or event.get('kind')!=kind:
                        raise ValueError('event archive row identity mismatch')
                    if not subjects.add(index,event):
                        valid=False;break
                    # Preserve the logical JSON byte-for-byte, plus the original
                    # storage type for standalone SQLite restoration.
                    block.append([ident,period,kind,raw,isinstance(payload,str)])
                    if len(block)==BLOCK_ROWS:
                        metadata.append(_publish_block(root,block));block=[]
                cursor.close()
                if not valid:
                    result['skipped']+=1
                    continue
                if next_id!=last+1:raise ValueError('event archive sequence gap')
                if block:metadata.append(_publish_block(root,block))
                sync_dir(root/DIRECTORY);sync_dir(root)
                # Rebuild this derived index from authoritative events.
                db.execute('DELETE FROM event_subjects WHERE segment=?',(segment,))
                db.execute('DELETE FROM event_subject_segments WHERE segment=?',(segment,))
                subjects.publish(db,segment,index)
                key=_key(db,segment)
                db.executemany('INSERT INTO event_blocks VALUES(?,?,?,?,?,?,?)',((key,*ref) for ref in metadata))
                removed=db.execute('DELETE FROM event_rows WHERE segment=?',(key,)).rowcount
                if removed!=last-first+1:raise ValueError('event archive deletion mismatch')
                check_coverage(root,db,segment,first,last)
                result['events']+=removed;result['segments']+=1;result['blocks']+=len(metadata)
        if result['segments']:db.execute('VACUUM')
    result.update(old_db_bytes=before,new_db_bytes=path.stat().st_size,
                  cold_bytes=sum(p.stat().st_size for p in files(root)))
    return result


def restore_sqlite(root,destination):
    """Standalone complete SQLite export, including cold history. Source unchanged."""
    from event_codec import MAGIC, DICTIONARY
    import zlib
    root=Path(root);dest=Path(destination)
    # Exclusive creation prevents accidentally overwriting a source or export.
    with dest.open('xb'):pass
    try:
        with closing(sqlite3.connect((root/'events.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(dest)) as db:
            src.backup(db)
            restored=0
            if event_schema.compact(db):
                writer=event_schema.Writer(db)
                with db:
                    for segment, in db.execute('SELECT DISTINCT s.name FROM event_blocks b JOIN segment_names s ON s.key=b.segment').fetchall():
                        for ref in refs(db,segment):
                            batch=[]
                            for ident,period,kind,text,is_text in _load(root,ref):
                                if is_text:payload=text
                                else:
                                    compressor=zlib.compressobj(level=1,zdict=DICTIONARY)
                                    payload=MAGIC+compressor.compress(text.encode('utf-8'))+compressor.flush()
                                batch.append((segment,ident,period,kind,payload))
                            writer.insert(batch);restored+=len(batch)
                    db.execute('DELETE FROM event_blocks')
                for segment,first,last in db.execute('SELECT segment,first_id,last_id FROM segments'):
                    check_coverage(root,db,segment,first,last,full=True)
            if db.execute('PRAGMA integrity_check').fetchone()!=('ok',):raise ValueError('restored event DB integrity check failed')
        return dict(restored=restored,bytes=dest.stat().st_size)
    except BaseException:
        dest.unlink(missing_ok=True);raise
