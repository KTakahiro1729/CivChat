"""Native/fallback stream equivalence and transactional checkpoint regressions."""
import hashlib,json,random,sqlite3,tempfile,unittest,os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import engine,emotions,native_random,emotion_storage,event_journal
import fast_storage
from fast_storage import dumps
class NativeStorage(unittest.TestCase):
    def test_native_draw_and_continuation(self):
        native=native_random.FIRST
        for mode in (None,native):
            with patch.object(native_random,'FIRST',mode):
                for seed in (0,-5,'世界',2**130):
                    w={'seed':seed}
                    for i in range(100):
                        key=f'trial:{i}'
                        expect=engine.rng(w,key)
                        value=expect.random()
                        self.assertEqual(value,engine.first_random(w,key))
                        self.assertIsNone(engine.accepted_rng(w,key,value))
                        got=engine.accepted_rng(w,key,1.)
                        self.assertEqual(expect.getstate(),got.getstate())
                        self.assertEqual(expect.random(),got.random())
    def test_native_seed_boundaries_and_bytes(self):
        if native_random.FIRST is None:self.skipTest('optional C accelerator not built')
        for x in [0,1,2**32-1,2**32,2**64-1,2**64,2**96,2**128-1]+[
            int.from_bytes(hashlib.sha256(str(i).encode()).digest()[:16],'big') for i in range(1024)]:
            self.assertEqual(random.Random(x).random(),native_random.FIRST(x.to_bytes(16,'big')))
    def test_dumps_paths_agree(self):
        state={'b':[1,.25,'甲',None,True],'a':{'x':2**70}}
        expected=dumps(state)
        with patch.object(fast_storage,'orjson',None):
            self.assertEqual(dumps(state),expected)
        if fast_storage.orjson is not None:
            self.assertEqual(dumps(state),expected)
    def test_disposition_refresh(self):
        w={'seed':'test'};key='A'
        for weights in ((.1,.2,.3,.4),(.1,.9,.3,.4),(.1,.2,.3,.4)):
            expected=dict(emotions._base_traits(w['seed'],key,engine.rng))
            for (pref,labels),v in zip(emotions.GROUPS.items(),weights):
                for x in labels:expected[x]*=.75+.5*v
            self.assertEqual(expected,emotions._disposition(w['seed'],key,engine.rng,weights))
    def test_emotion_archive_exact_roundtrip(self):
        state={'a':1,'emotion_records':{'甲':[{'period':1,'interpretation':None,'intensity':.25}]},'affect_state':{'甲':{'recent':['a1']}},'b':2}
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            self.assertIs(state,emotion_storage.restore(folder,state))
            split=emotion_storage.split(folder,state)
            self.assertNotEqual(split,state)
            self.assertEqual(dumps(state),dumps(emotion_storage.restore(folder,json.loads(dumps(split)))))
            (folder/emotion_storage.FILE).write_bytes(b'{}')
            with self.assertRaisesRegex(ValueError,'checksum'):emotion_storage.restore(folder,split)
    def test_journal_modes_commit_rollback_and_freeze(self):
        for mode in ('0','1'):
            with patch.dict(os.environ,{'CIVCHAT_ASYNC_JOURNAL':mode}),tempfile.TemporaryDirectory() as directory:
                root=Path(directory);(root/'LATEST').write_text('base')
                api=SimpleNamespace(EVENT_SINK=None);w={'event_seq':0,'period':1,'events':[]}
                with event_journal.Capture(root,w,api) as j:
                    for i in range(1,4100):
                        e=dict(id=i,period=1,kind='test',payload=[i],padding='x'*1500)
                        j.add(e);e['payload'].append('changed')
                    w['event_seq']=4099;j.compact(w);j.publish('one',w)
                (root/'LATEST').write_text('one')
                self.assertEqual(event_journal.query(root,limit=1)['events'][0]['payload'],[4099])
                with self.assertRaisesRegex(RuntimeError,'abort'):
                    with event_journal.Capture(root,w,api) as j:
                        j.add(dict(id=4100,period=2,kind='test'));j.flush()
                        raise RuntimeError('abort')
                with sqlite3.connect(root/'events.sqlite') as db:
                    self.assertEqual(4099,db.execute('SELECT count(*) FROM events').fetchone()[0])
                self.assertIsNone(api.EVENT_SINK)
    def test_worker_failure_not_published(self):
        with patch.dict(os.environ,{'CIVCHAT_ASYNC_JOURNAL':'1'}),tempfile.TemporaryDirectory() as directory:
            root=Path(directory);api=SimpleNamespace(EVENT_SINK=None);w={'event_seq':1}
            with self.assertRaisesRegex(RuntimeError,'worker failed'):
                with event_journal.Capture(root,{'event_seq':0},api) as j:
                    j.add(dict(id=1,period=1,kind='test'));j.rows.append(j.rows[0])
                    j.publish('never',w)
            with sqlite3.connect(root/'events.sqlite') as db:
                self.assertEqual(db.execute('SELECT count(*) FROM segments').fetchone()[0],0)
                self.assertEqual(db.execute('SELECT count(*) FROM events').fetchone()[0],0)
if __name__=='__main__':unittest.main()
