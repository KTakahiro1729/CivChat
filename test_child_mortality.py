import unittest
import child_mortality as cmo,engine as e
class ChildMortality(unittest.TestCase):
    def setUp(self):
        self.w=w=e.init(40001,44,'full');e.begin(w)
        self.cid=next(i for i,c in w['children'].items() if not c.get('adult'))
    def kill(self,**kw):
        w=self.w;w['period']=3;c=w['children'][self.cid];c['age']=0;c.pop('born',None);w['money'][self.cid]=500
        return cmo.year(w,lambda w,k:0.,lambda w,r:1.,e.pay,e.log,e.live,lambda l:'R',**kw)
    def test_flag_on_for_new_worlds(self):self.assertTrue(cmo.on(self.w))
    def test_hazard_by_age(self):self.assertEqual([cmo.chance(a) for a in (0,1,4,5,17)],[.05,.015,.015,.004,.004])
    def test_death_marks_child_and_mourns_parents(self):
        w=self.w;c=w['children'][self.cid];called=[]
        out=self.kill(mourn=lambda carers,dead=None:called.append((carers,dead)));self.assertEqual(out['R'],sum(out.values()))
        self.assertTrue(c['adult']);self.assertEqual(c['died'],3);self.assertTrue(called)
        # The mourning callback receives the dead minor's id so the
        # parents' mourning record can name its cause.
        self.assertEqual(called[0][1],self.cid)
        self.assertEqual(w['money'][self.cid],0)
        self.assertEqual(self.kill(),{}) # not killed twice
    def test_dead_minor_not_counted(self):
        w=self.w;n=sum(not x.get('adult') for x in w['children'].values());self.kill()
        self.assertGreater(n,0);self.assertEqual(sum(not x.get('adult') for x in w['children'].values()),0)
    def test_parent_mourning(self):
        import bereavement as b;p=self.w['children'][self.cid]['parents'][0]
        b.mourn_parents(self.w,[p]);self.assertGreater(b.level_of(self.w,p),.4)
if __name__=='__main__':unittest.main()
