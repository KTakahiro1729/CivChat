import gzip,hashlib,json,random,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import adaptive,chunk_storage as chunks,emotions,event_journal,event_subject_index as idx,life_timeline,engine

class RuntimeIndexes(unittest.TestCase):
    def test_legacy_chunk_boundaries(self):
        def old(raw):
            start=0
            for match in chunks.ANCHOR.finditer(raw):
                pos=match.end()
                while pos-start>chunks.MAX:
                    yield raw[start:start+chunks.MAX];start+=chunks.MAX
                if pos-start>=chunks.CHUNK_MIN and hashlib.blake2s(raw[pos:pos+96],digest_size=2).digest()[0]==0:
                    yield raw[start:pos];start=pos
            while len(raw)-start>chunks.MAX:
                yield raw[start:start+chunks.MAX];start+=chunks.MAX
            if start<len(raw):yield raw[start:]
        raw=json.dumps([{'id':i,'item':hashlib.sha256(str(i).encode()).hexdigest()} for i in range(20000)],separators=(',',':')).encode()
        r=random.Random(5)
        for data in (b'',raw,b'x'*999999,b'},{"x":1'*90000,r.randbytes(900000),raw[:chunks.MAX+1],raw[:chunks.CHUNK_MIN-1]):
            # assertTrue, not assertEqual: when the boundaries disagree,
            # assertEqual builds a diff over megabyte-sized bytes and the
            # shard times out instead of reporting the mismatch.
            expected,actual=list(old(data)),list(chunks.chunks(data))
            self.assertTrue(expected==actual,
                f'chunk boundaries differ: {[len(c) for c in expected]} != {[len(c) for c in actual]}')

    def test_emotion_range_order_and_fallback(self):
        values=[{'period':i//3,'emotion':'x'} for i in range(30)]
        rows=emotions.HistoryRows(values)
        for lo in range(-2,12):
            for hi in range(lo,12):
                self.assertEqual(emotions.between(rows,lo,hi),[r for r in values if lo<r['period']<=hi])
        rows.append({'period':2,'emotion':'late'})
        self.assertFalse(rows.ordered)
        self.assertEqual(emotions.between(rows,1,2),[r for r in rows if r['period']==2])
        self.assertEqual(json.dumps(rows),json.dumps(list(rows)))

    def test_projection_byte_identity_and_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);q=dict(id='2:a',period=2,view={'name':'甲','text':'"requests":abc'})
            w={'header':{'nested':['日本語',2**130]},'requests':[q],'period':2,'rest':'x'*300000}
            raw,ranges=adaptive.serialize_origin(w)
            self.assertEqual(raw,json.dumps(w,ensure_ascii=False,separators=(',',':')).encode())
            adaptive.capture(root,w,None,[q])
            verified={}
            adaptive.verify_origins(root,[q],verified=verified)
            self.assertTrue(verified)
            with patch('chunk_storage.gzip.decompress', side_effect=AssertionError('redundant decode')):
                adaptive.verify_origins(root,[q],verified=verified)
            with self.assertRaises(ValueError):
                adaptive.verify_origins(root,[dict(q,view={'name':'wrong'})])
            d=root/'origins'/q['origin_snapshot'];key=chunks.manifest(d/'world.json')['chunks'][0]
            blob=chunks.blob(root,key);blob.chmod(0o644);blob.write_bytes(gzip.compress(b'bad'))
            with self.assertRaises(ValueError):adaptive.verify_origins(root,[q],verified=verified)

    def test_index_old_and_new_segments(self):
        with tempfile.TemporaryDirectory() as tmp:
            r=Path(tmp);(r/'LATEST').write_text('one')
            with sqlite3.connect(r/'events.sqlite') as db:
                db.executescript('CREATE TABLE segments(checkpoint TEXT PRIMARY KEY,parent TEXT,segment TEXT UNIQUE,first_id INTEGER,last_id INTEGER); CREATE TABLE events(segment TEXT,id INTEGER,period INTEGER,kind TEXT,payload TEXT,PRIMARY KEY(segment,id));')
                db.execute("INSERT INTO segments VALUES('one','','s1',1,2)")
                for i,e in enumerate([{'actor':'A','parents':['B','A']},{'peer':'C','payer':'B'}],1):
                    e.update(id=i,period=1,kind='test')
                    db.execute('INSERT INTO events VALUES(?,?,?,?,?)',('s1',i,1,'test',json.dumps(e)))
            expected={k:life_timeline.rows(r,k) for k in ('A','B','C','D')}
            self.assertEqual(idx.build(r)['events'],2)
            for k,rows in expected.items():self.assertEqual(life_timeline.rows(r,k),rows)
            self.assertEqual(idx.build(r)['events'],0)
            w={'event_seq':2,'period':2,'events':[]}
            with event_journal.Capture(r,w,engine) as j:
                e=dict(id=3,period=2,kind='test',actor='A',payee='D')
                j.add(e);w['event_seq']=3;j.publish('two',w)
            (r/'LATEST').write_text('two')
            self.assertEqual(life_timeline.rows(r,'A'),expected['A']+[e])
            self.assertEqual(life_timeline.rows(r,'A',1),expected['A'])
            self.assertEqual(life_timeline.rows(r,'D'),[e])

if __name__=='__main__':unittest.main()
