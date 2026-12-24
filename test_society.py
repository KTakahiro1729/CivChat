import unittest,copy
import engine as e
import society as s

class Social(unittest.TestCase):
    def setUp(self):
        self.w=e.init(40001,44,'full')
        e.begin(self.w)

    def test_demand(self):
        w=self.w
        for m in w['markets'].values():
            m.update(output=m['capacity'],spent=m['expenses'])
        v=copy.deepcopy(w)
        for m in v['markets'].values():m['spent']=0
        for u in [w,v]:s.clear(u,e.log)
        for r,m in w['markets'].items():
            self.assertLess(v['markets'][r]['price'],m['price'])
            self.assertLess(v['markets'][r]['sales'],m['sales'])
        self.assertLess(s.income(v,v['actors']['01'],10000),s.income(w,w['actors']['01'],10000))

    def test_trade(self):
        w=self.w
        a,b=[s.region(w,t) for t in ['リュセ市','ヴァルノ王都']]
        for m in w['markets'].values():m.update(output=m['capacity'],spent=m['expenses'])
        w['markets'][a]['output']*=2
        w['markets'][b]['output']=0
        v=copy.deepcopy(w);v['routes']=[]
        for u in [w,v]:s.clear(u,e.log)
        self.assertGreater(w['markets'][a]['exports'],0)
        self.assertGreater(w['markets'][a]['sales'],v['markets'][a]['sales'])
        self.assertLess(w['markets'][b]['price'],v['markets'][b]['price'])
        e.audit(w)

    def test_evidence(self):
        for count,expected in [(2,'investment'),(1,'research')]:
            w=copy.deepcopy(self.w)
            for trial in range(count):
                oid=e.make(w,'03','research_report','experiment',1,10)
                w['objects'][oid]['experiment']=dict(observed='1',realized='2',trial=trial)
                s.study(w,'03',oid,e.log)
            e.step(w,novelty=False)
            self.assertTrue(any(x['kind']=='evidence_plan' and x['actor']=='03' and x['activity']==expected for x in w['events']))

    def test_chain(self):
        w=self.w;a=w['actors']['01'];a['skills']['research']=1
        for _ in range(5):
            oid=e.make(w,'01','research_report','report',1,100)
            s.research(w,'01',oid,e.log)
        self.assertEqual(s.level(w,a),2)
        for j in ('02','03'):
            e.relation(w,'01',j)['trust']=.9
            s.bargain(w,'01',j,None,e.pay,e.log)
            self.assertEqual(s.level(w,w['actors'][j]),2)
        self.assertEqual(w['event_counts']['fee_vote'],1)
        self.assertEqual(s.income(w,a,10000),10700)
        e.relation(w,'01','02').update(kind='family',trust=1,affinity=1)
        a['alive']=False
        s.inherit(w,'01',e.pay,e.log,e.live)
        self.assertEqual(w['methods'][oid]['holder'],'02')
        self.assertEqual(w['objects'][oid]['owner'],'02')
        self.assertEqual(w['money']['01'],0)
        e.audit(w)

    def test_research_same_id_not_overwritten(self):
        w=self.w;a=w['actors']['01'];a['skills']['research']=1
        oid=e.make(w,'01','research_report','report',1,100)
        for _ in range(5):s.research(w,'01',oid,e.log)
        self.assertIn(oid,w['methods'])
        w['methods'][oid]['holder']='02'
        rights_before=list(a['rights'])
        for _ in range(5):s.research(w,'01',oid,e.log)
        self.assertEqual(w['methods'][oid]['holder'],'02')
        self.assertEqual(w['methods'][oid]['creator'],'01')
        self.assertEqual(a['rights'],rights_before)

    def test_research_collision_keeps_studies(self):
        w=self.w;a=w['actors']['01'];a['skills']['research']=1
        oid=e.make(w,'01','research_report','report',1,100)
        for _ in range(5):s.research(w,'01',oid,e.log)
        self.assertIn(oid,w['methods'])
        # Reaching the threshold again with the same (already
        # existing) id must not consume the accumulated studies:
        # an id collision is not a failed study (pointer 62).
        self.assertEqual(a['studies'],2+s.level(w,a))
        s.research(w,'01',oid,e.log)
        self.assertEqual(a['studies'],3+s.level(w,a))
        oid2=e.make(w,'01','research_report','report',1,100)
        s.research(w,'01',oid2,e.log)
        self.assertIn(oid2,w['methods'])

    def test_inherit_holder_mismatch_not_transferred(self):
        w=self.w;a=w['actors']['01'];a['skills']['research']=1
        oid=e.make(w,'01','research_report','report',1,100)
        for _ in range(5):s.research(w,'01',oid,e.log)
        w['methods'][oid]['holder']='03'
        w['actors']['03'].setdefault('rights',[]).append(oid)
        e.relation(w,'01','02').update(kind='family',trust=1,affinity=1)
        a['alive']=False
        s.inherit(w,'01',e.pay,e.log,e.live)
        self.assertEqual(w['methods'][oid]['holder'],'03')
        self.assertNotIn(oid,w['actors']['02'].get('rights',[]))
        e.audit(w)

    def test_inherit_no_candidates_estate_to_background(self):
        w=self.w;a=w['actors']['01'];a['skills']['research']=1
        oid=e.make(w,'01','research_report','report',4,100)
        for _ in range(5):s.research(w,'01',oid,e.log)
        # Three of the four units sit in inventory, one in owner
        # stock: the object ledger audit (review110 B-16) counts
        # every home, so the fixture must not invent units.
        assert e.econ_base.move_owner_stock(w,'01','01',oid,3)
        w['neighbors']['01']=[]
        w['children']={}
        cash=w['money']['01'];bg_before=w['money']['BACKGROUND']
        a['alive']=False
        s.inherit(w,'01',e.pay,e.log,e.live)
        self.assertIsNone(w['methods'][oid]['holder'])
        self.assertEqual(w['objects'][oid]['owner'],'BACKGROUND')
        self.assertEqual(w['background_inventory'][oid],3)
        self.assertNotIn('inventory',a)
        self.assertEqual(w['money']['01'],0)
        self.assertEqual(w['money']['BACKGROUND'],bg_before+cash)
        e.audit(w)

    def test_child_bequest_only_when_pay_succeeds(self):
        w=self.w;a=w['actors']['01']
        w.setdefault('children',{})['C1']=dict(parents=['01'],adult=False)
        w['money']['C1']=0
        a['alive']=False
        s.inherit(w,'01',lambda *args:False,e.log,e.live)
        self.assertFalse(any(x['kind']=='child_bequest' for x in w['events']))
        s.inherit(w,'01',e.pay,e.log,e.live)
        self.assertTrue(any(x['kind']=='child_bequest' for x in w['events']))
