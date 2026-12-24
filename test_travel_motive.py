import unittest
import travel_motive as tm
import engine as e

def world():
    w=e.init(40001,60)
    for a in w['actors'].values():a['hours']=200
    return w

class TravelMotive(unittest.TestCase):
    def test_off_by_default(self):
        w=world();a=next(a for a in w['actors'].values() if a['type']=='person')
        self.assertFalse(tm.applies(w,a))
    def test_applies_to_persons_without_travel_special_only(self):
        w=world();w['universal_travel']=1
        p=next(a for a in w['actors'].values() if a['type']=='person' and 'travel' not in a['special'])
        self.assertTrue(tm.applies(w,p));p['special']=p['special']+['travel'];self.assertFalse(tm.applies(w,p))
    def test_need_raises_probability(self):
        w=world();w['universal_travel']=1
        k=next(k for k,a in w['actors'].items() if a['type']=='person');a=w['actors'][k]
        a['life']=dict(needs=dict(curiosity=.4,belonging=.4));lo=tm.bonus(w,k,[])
        a['life']['needs']['curiosity']=1.;self.assertGreater(tm.bonus(w,k,[]),lo)
    def test_missing_faith_on_both_sides_is_not_same_faith(self):
        w=world();w['universal_travel']=1
        k=next(k for k,a in w['actors'].items() if a['type']=='person')
        j=next(j for j,b in w['actors'].items() if j!=k and b['type']=='person')
        loc=w['actors'][j]['location']
        # Isolate j: drop every other neighbour's trust below the minimum.
        for x in w['neighbors'].get(k,[]):
            if x!=j and k+':'+x in w['ties']:w['ties'][k+':'+x]['trust']=0.
        w['actors'][k]['identity']={};w['actors'][j]['identity']={}
        e.relation(w,k,j)['trust']=.9
        trusted,same=tm.contacts(w,k)
        self.assertEqual(trusted.get(loc),1)
        self.assertNotIn(loc,same)
        # A present, equal faith still counts as same.
        w['actors'][k]['identity']={'faith':'x'};w['actors'][j]['identity']={'faith':'x'}
        _,same2=tm.contacts(w,k)
        self.assertEqual(same2.get(loc),1)
    def test_destination_weight_rises_with_trusted_contact(self):
        w=world();w['universal_travel']=1
        k=next(k for k,a in w['actors'].items() if a['type']=='person')
        far=next(s for s in w['sites'] if s!=w['actors'][k]['location'])
        j=next(j for j,b in w['actors'].items() if j!=k and b['type']=='person')
        w['actors'][j]['location']=far
        e.relation(w,k,j)['trust']=.1
        before=tm.dest_weights(w,k,[far],e.site_region)[far]
        e.relation(w,k,j)['trust']=.9
        self.assertGreater(tm.dest_weights(w,k,[far],e.site_region)[far],before)
if __name__=='__main__':unittest.main()
