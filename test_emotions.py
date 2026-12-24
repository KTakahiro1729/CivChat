import unittest,copy
import emotions as em,engine as e,play
from reset_early import reset
from pathlib import Path
import tempfile
class Affect(unittest.TestCase):
    def test_population_sampling(self):
        w=e.init(74,100);w['emotion_version']=1
        k=next(k for k,a in w['actors'].items() if a['type']=='person')
        for _ in range(3000):e.log(w,'birth',actor=k)
        rows=w['emotion_records'][k]
        rare=[x for x in rows if x['sampling_slot']!='ordinary']
        self.assertGreater(len(rare),0);self.assertTrue(.025<len(rare)/len(rows)<.08)
        for x in rows:
            self.assertIsNone(x['interpretation'])
            if x['sampling_slot']=='context_outlier':self.assertNotIn(x['emotion'],em.PALETTES['birth'])
        self.assertEqual(w['event_seq'],3000)
        self.assertEqual(len(em.history(w,k,12)),12)
    def test_simulation_equivalence(self):
        # Scope of this equivalence: both worlds run with the affect
        # dynamics disabled (affect_dynamics_version=0), so this only
        # shows that emotion *records* do not feed back when the
        # dynamics are off. With the dynamics on, observe() generates
        # rows and ingest() updates the causal state (see the emotions
        # module docstring), so this test must not be cited as evidence
        # that the affect system as a whole is observation-only.
        with tempfile.TemporaryDirectory() as t:
            w=reset(Path(t)/'a',actors=100)
            w['affect_dynamics_version']=0;off=copy.deepcopy(w);off['emotion_version']=0
            p=play.advance(w,None,None,'host');q=play.advance(off,None,None,'host')
            for key in ('actors','money','objects','event_seq','event_counts','events','requests','ties','children','mining_lab','physics_meta'):
                self.assertEqual(w[key],off[key],key)
            self.assertEqual(p.audit(),q.audit())
            self.assertGreater(w['reports'][-1]['affect']['total'],0)
            self.assertEqual(off['emotion_records'],{})
    def test_nonperson_dead_and_unlogged(self):
        w=e.init(77,100,log_mode='summary');w['emotion_version']=1
        k='01';w['actors'][k]['alive']=False
        for _ in range(100):e.log(w,'life_choice',actor=k,success=True)
        self.assertFalse(w.get('emotion_records'))
        w['actors'][k]['alive']=True
        for _ in range(100):e.log(w,'life_choice',actor=k,success=True)
        self.assertTrue(w['emotion_records'][k]);self.assertEqual(w['events'],[])
class Attribution(unittest.TestCase):
    def test_minor_death_parents_get_bereaved_rows(self):
        # C-01: a dead minor has no ties or actor record, so bond
        # depth alone never reaches the parents named by the event.
        w=e.init(40001,44,'full');e.begin(w);w['emotion_version']=1
        event={'kind':'death','actor':'minor:0','child':'minor:0','parents':['01','02']}
        participants=dict(em.participants(w,event))
        self.assertEqual(participants.get('01'),'bereaved')
        self.assertEqual(participants.get('02'),'bereaved')
        e.log(w,'death',actor='minor:0',child='minor:0',parents=['01','02'])
        for k in ('01','02'):
            rows=[r for r in w['emotion_records'][k] if r['context']['kind']=='death']
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]['role'],'bereaved')
            self.assertEqual(rows[0]['context']['other'],'minor:0')
            self.assertEqual(rows[0]['context']['depth'],1.0)
    def test_migration_peer_gets_no_row(self):
        # C-15: only the actor moved; the peer already lived at the
        # destination.
        w=e.init(40001,44,'full')
        event={'kind':'migration','actor':'01','peer':'02','origin':'a','destination':'b'}
        self.assertEqual(em.participants(w,event),[('01','actor')])
    def test_marriage_row_records_pre_marriage_relationship(self):
        # C-16: community.year logs the marriage before rewriting
        # the tie kind to 'family'.
        import community
        w=e.init(40001,44,'full');e.begin(w);w['emotion_version']=1
        for k,a in w['actors'].items():
            if k not in ('01','02'):a['alive']=False
        for k in ('01','02'):
            a=w['actors'][k];a.update(age=30,alive=True,parents=[]);a.pop('spouse',None)
        w['actors']['02']['location']=w['actors']['01']['location']
        w['neighbors']['01']=['02'];w['neighbors']['02']=['01']
        for x,y in (('01','02'),('02','01')):
            w['ties'][x+':'+y]={'kind':'acquaintance','trust':.9,'affinity':.8,'conflict':0}
        w['children']={}
        class Zero:
            def random(self):return 0.0
            def choice(self,seq):return seq[0]
        community.year(w,lambda w,key:Zero(),e.pay,e.log,e.relation,e.new_adult,e.live)
        self.assertEqual(w['actors']['01'].get('spouse'),'02')
        self.assertEqual(w['ties']['01:02']['kind'],'family')
        for k in ('01','02'):
            rows=[r for r in w['emotion_records'][k] if r['context']['kind']=='marriage']
            self.assertTrue(rows)
            self.assertEqual(rows[0]['context']['relationship']['kind'],'acquaintance')
if __name__=='__main__':unittest.main()
