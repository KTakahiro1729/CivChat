"""Append-only SQLite event journal. Checkpoint ancestry defines committed history.
Before v5.8 discarded events cannot be recovered. Orphan segments are retained
but not visible from LATEST if checkpoint publication was interrupted.
"""
import sqlite3,json,uuid,os,queue,threading
from pathlib import Path
from event_codec import encode,decode
import event_subject_index as subject_index
import event_schema
import event_archive

class Capture:
    def __init__(self,root,w,api):
        self.root=Path(root);self.api=api
        self.parent=(self.root/'LATEST').read_text().strip() if (self.root/'LATEST').exists() else ''
        self.start=w['event_seq'];self.next=self.start+1
        self.segment=uuid.uuid4().hex;self.rows=[];self.committed=False
        self.subjects={};self.subjects_ok=True
        self.encode=json.JSONEncoder(ensure_ascii=False,separators=(',',':')).encode
        self.db=sqlite3.connect(self.root/'events.sqlite')
        self.db.execute('PRAGMA journal_mode=DELETE')
        event_schema.initialize(self.db)
        self.writer=event_schema.Writer(self.db)
        # Hot data may be stored raw to avoid creating a compressor for each
        # event; the offline block archive compresses this history later.
        self.compress_payload=not self.writer.v2 or os.environ.get('CIVCHAT_HOT_EVENT_CODEC','raw')=='compressed'
        self.db.executescript(subject_index.SCHEMA)
        # Read immutable checkpoint ancestry before the writer can hold an exclusive lock.
        self.parent_rows,_=lineage(self.db,self.parent)
        self.background=os.environ.get('CIVCHAT_ASYNC_JOURNAL','0')=='1'
        self.worker=None;self.failure=None
        if self.background:
            self.jobs=queue.Queue(maxsize=4)
        else:self.db.execute('BEGIN')
    def _write(self):
        # The worker alone owns its SQLite connection and transaction.
        try:
            with sqlite3.connect(self.root/'events.sqlite') as db:
                db.execute('BEGIN')
                writer=event_schema.Writer(db)
                while True:
                    op,data=self.jobs.get()
                    if op=='rows':writer.insert(data)
                    elif op=='index':subject_index.publish(db,self.segment,data)
                    elif op=='publish':
                        db.execute('INSERT INTO segments VALUES(?,?,?,?,?)',data)
                        db.commit();return
                    else:
                        db.rollback();return
        except BaseException as exc:self.failure=exc
        finally:
            if 'db' in locals():db.close()
    def _check(self):
        if self.failure is not None:raise RuntimeError('event journal worker failed') from self.failure
    def _send(self,op,data=None):
        while True:
            self._check()
            if not self.worker.is_alive():raise RuntimeError('event journal worker stopped')
            try:self.jobs.put((op,data),timeout=.1);return
            except queue.Full:continue
    def add(self,e):
        if e['id']!=self.next:raise ValueError('event journal sequence gap')
        self.next+=1
        if self.subjects_ok and not subject_index.add(self.subjects,e):
            self.subjects_ok=False;self.subjects.clear()
        payload=self.encode(e)
        self.rows.append((self.segment,e['id'],e['period'],e['kind'],encode(payload) if self.compress_payload else payload))
        if len(self.rows)>=4096:self.flush()
    def flush(self):
        if not self.rows:return
        if self.background:
            self._send('rows',self.rows);self.rows=[]
        else:
            self.writer.insert(self.rows);self.rows.clear()
    def compact(self,w):
        rows=self.parent_rows
        first=rows[0][2] if rows else self.start+1
        if rows and rows[-1][3]!=self.start:raise ValueError('journal checkpoint mismatch')
        keep=[];count=0
        for e in w['events']:
            if first<=e['id']<=w['event_seq'] and e['period']<w['period']:count+=1
            else:keep.append(e)
        if count:
            w['events']=keep
            old=w.get('event_archive',{})
            w['event_archive']=dict(first_id=min(old.get('first_id',first),first),last_id=w['event_seq'],removed=old.get('removed',0)+count)
        elif 'event_archive' in w:w['event_archive']['last_id']=w['event_seq']
    def publish(self,checkpoint,w):
        if self.next!=w['event_seq']+1:raise ValueError('event journal lost events')
        self.flush()
        row=(checkpoint,self.parent,self.segment,self.start+1,w['event_seq'])
        if self.background:
            if self.subjects_ok:self._send('index',self.subjects)
            self._send('publish',row);self.worker.join();self._check()
        else:
            if self.subjects_ok:subject_index.publish(self.db,self.segment,self.subjects)
            self.db.execute('INSERT INTO segments VALUES(?,?,?,?,?)',row)
            self.db.commit()
        self.committed=True
    def __enter__(self):
        if getattr(self.api,'EVENT_SINK',None) is not None:raise ValueError('nested event capture')
        if self.background:
            self.worker=threading.Thread(target=self._write,name='civchat-journal',daemon=True)
            self.worker.start()
        self.api.EVENT_SINK=self.add;return self
    def __exit__(self,*args):
        self.api.EVENT_SINK=None
        try:
            if self.background and self.worker is not None:
                if not self.committed and self.worker.is_alive():
                    try:self._send('rollback')
                    except RuntimeError:pass
                self.worker.join()
                if args[0] is None:self._check()
            elif not self.committed:self.db.rollback()
        finally:self.db.close()

def lineage(db,checkpoint):
    rows=[];seen=set()
    while checkpoint:
        if checkpoint in seen:raise ValueError('cyclic journal ancestry')
        seen.add(checkpoint)
        row=db.execute('SELECT parent,segment,first_id,last_id FROM segments WHERE checkpoint=?',(checkpoint,)).fetchone()
        if row is None:break
        rows.append(row);checkpoint=row[0]
    return rows[::-1],checkpoint

def check_lineage_continuity(rows):
    """Raise ValueError unless consecutive lineage segments are
    contiguous in event id (each segment starts one past the
    previous segment's last id). Iterates with a single running
    predecessor, so it makes no copy of the lineage list."""
    previous=None
    for row in rows:
        if previous is not None and row[2]!=previous[3]+1:
            raise ValueError('journal ancestry gap')
        previous=row

def query(root,kind=None,period=None,limit=30):
    root=Path(root);path=root/'events.sqlite'
    if not path.exists():return dict(coverage=None,events=[])
    with sqlite3.connect(path) as db:
        rows,base=lineage(db,(root/'LATEST').read_text().strip())
        check_lineage_continuity(rows)
        clauses=[];args=[]
        if kind:clauses.append('kind=?');args.append(kind)
        if period is not None:clauses.append('period=?');args.append(period)
        extra=(' AND '+' AND '.join(clauses)) if clauses else ''
        out=[]
        for _,seg,first,last in reversed(rows):
            cold=event_archive.rows(root,db,seg,kind=kind or None,period=period,reverse=True,limit=max(0,limit-len(out)))
            if cold is not None:out.extend(json.loads(x[3]) for x in cold)
            else:
                q='SELECT payload FROM events WHERE segment=?'+extra+' ORDER BY id DESC LIMIT ?'
                out.extend(json.loads(decode(x[0])) for x in db.execute(q,[seg,*args,max(0,limit-len(out))]))
            if len(out)>=limit:break
        return dict(coverage=dict(base_checkpoint=base,first_id=rows[0][2] if rows else None,last_id=rows[-1][3] if rows else None,segments=len(rows)),events=out)


def coverage(root):
    """Journal metadata only: total event count without reading any event.

    Returns None when there is no journal file. The count comes from the
    segment lineage (first_id..last_id), whose ids are contiguous.
    """
    root=Path(root);path=root/'events.sqlite'
    if not path.exists():return None
    with sqlite3.connect(path) as db:
        rows,base=lineage(db,(root/'LATEST').read_text().strip())
        check_lineage_continuity(rows)
        return dict(base_checkpoint=base,first_id=rows[0][2] if rows else None,
                    last_id=rows[-1][3] if rows else None,segments=len(rows),
                    count=(rows[-1][3]-rows[0][2]+1) if rows else 0)


def event_count(root):
    """Total number of committed events, without reading any event payload.

    None when there is no journal file: a missing journal is
    unobservable, not a measured zero (review 78), matching
    coverage() returning None in that case.
    """
    info=coverage(root)
    return None if info is None else info['count']


def iter_events(root):
    """Yield committed events one at a time, in ascending id order.

    Streaming counterpart of query(): segments are visited in lineage
    order and hot rows are fetched in batches through a cursor, and
    cold (archived) segments are read one block at a time, so the
    memory held for event payloads stays bounded by the batch / block
    size no matter how many events the journal holds. The lineage
    itself is held as one small metadata row per segment, so that
    part of the memory use grows with the number of segments, not
    with the number of events; no stronger guarantee is made.

    Completeness is verified while streaming, not assumed: segment
    ids must be contiguous across the lineage, archived blocks must
    yield exactly the ids of their recorded range, and hot rows must
    arrive with every id from the segment's first_id to its last_id
    in order. A missing row -- at the start, in the middle or at the
    end of a segment -- raises ValueError instead of ending the
    stream early as if the history were complete (the same check
    verify_archive applies through event_archive.check_coverage).

    A missing journal file raises FileNotFoundError instead of
    yielding nothing (review 78): 'no journal' must not be read as
    'zero events' by a caller that forgot to check first. Callers
    for which a missing journal is a legitimate, explicitly
    reported state (the axes report None, run_compare reports the
    side as unobservable) check for the file before iterating.
    """
    root=Path(root);path=root/'events.sqlite'
    if not path.is_file():
        raise FileNotFoundError(f'no event journal: {path}')
    with sqlite3.connect(path) as db:
        rows,base=lineage(db,(root/'LATEST').read_text().strip())
        check_lineage_continuity(rows)
        for _,seg,first,last in rows:
            blocks=event_archive.refs(db,seg)
            if blocks:
                for ref in blocks:
                    cold=event_archive.rows(root,db,seg,ids=range(ref[0],ref[1]+1))
                    if cold is None or len(cold)!=ref[1]-ref[0]+1:
                        raise ValueError('event journal segment gap')
                    yield from (json.loads(x[3]) for x in cold)
            else:
                expected=first
                cursor=db.execute('SELECT id,payload FROM events WHERE segment=? ORDER BY id ASC',(seg,))
                try:
                    while True:
                        batch=cursor.fetchmany(1024)
                        if not batch:break
                        for ident,payload in batch:
                            if ident!=expected:raise ValueError('event journal segment gap')
                            expected+=1
                            yield json.loads(decode(payload))
                finally:cursor.close()
                if expected!=last+1:raise ValueError('event journal segment gap')


def verify_archive(root,checkpoint,w):
    """Structural verification run on every restore (play.read).

    Level: lineage continuity, per-segment block range continuity and
    block file existence, and hot-segment row counts (check_coverage at
    the light level). Block contents are not hashed here; full content
    verification happens at seal time and in verify-events
    (check_coverage full=True / event_archive.verify). A successful
    return must not be read as a full content verification.
    """
    archive=w.get('event_archive')
    if not archive:return
    path=Path(root)/'events.sqlite'
    if not path.is_file():raise ValueError('archived events require events.sqlite')
    with sqlite3.connect(path) as db:
        rows,base=lineage(db,checkpoint)
        if not rows or rows[0][2]>archive['first_id'] or rows[-1][3]!=w['event_seq']:raise ValueError('event archive checkpoint coverage mismatch')
        try:check_lineage_continuity(rows)
        except ValueError:raise ValueError('event archive segment gap')
        for _,seg,first,last in rows:event_archive.check_coverage(root,db,seg,first,last)
