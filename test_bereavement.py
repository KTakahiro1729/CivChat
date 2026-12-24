import unittest
import affect_dynamics as d,bereavement as b,engine as e
class Bereavement(unittest.TestCase):
    def setUp(self):
        w=self.w=e.init(40001,44,'full');e.begin(w);w.update(emotion_version=1,affect_dynamics_version=1)
        e.relation(w,'01','02').update(kind='family',trust=.8,affinity=.8)
        e.relation(w,'01','03').update(kind='acquaintance',trust=.3,affinity=.3);w['ties'].pop('03:01',None)
    def test_depth_selects_bereaved(self):
        ks=[k for k,_ in b.bereaved(self.w,'01',e.live)];self.assertIn('02',ks);self.assertNotIn('03',ks)
        self.assertGreater(b.depth(self.w,'01','02'),b.depth(self.w,'01','03'))
    def test_mourning_decays_and_shifts_snapshot(self):
        w=self.w;before=d.snapshot(w,'02');b.mourn(w,'01',e.live)
        v=d.snapshot(w,'02');self.assertGreater(v['rest'],before['rest']);self.assertLess(v['drive'],before['drive'])
        w['period']+=4;self.assertLess(d.snapshot(w,'02')['rest'],v['rest'])
        d.consume(w,'02');self.assertNotIn('02',w.get('affect_state',{}))  # mourning is not baked into the stored vector
    def test_mourn_parents_records_dead_id(self):
        w=self.w;b.mourn_parents(w,['02'],dead='99')
        self.assertEqual(w['mourning']['02']['of'],['99'])
        # Without a known dead id the record keeps its previous shape.
        w2=e.init(40002,44,'full');b.mourn_parents(w2,['02'])
        self.assertEqual(w2['mourning']['02']['of'],[])
    def test_heir_by_depth(self):
        w=self.w;w['actors']['01']['alive']=False;e.relation(w,'01','03').update(trust=.4)
        for j in w['neighbors']['01']:
            if j not in ('02','03'):w['actors'][j]['alive']=False
        import society as s;s.inherit(w,'01',e.pay,e.log,e.live)
        self.assertEqual(w['event_counts']['inherit'],1);self.assertEqual([x for x in w['events'] if x['kind']=='inherit'][-1]['peer'],'02')
if __name__=='__main__':unittest.main()
