import statistics
import unittest
from collections import Counter

import engine as e

FARM=('農民','綿作農家')

def fill(w):
    for k,a in w['actors'].items():
        if a['type']=='person':
            a['alive']=False
            # Estate settlement, as inherit would do at death: the
            # money audit (review110 B-16) requires a dead account
            # to be empty.
            e.pay(w,k,e.BG,w['money'][k],'遺産の背景世帯移管')
    e.begin(w)
    return [a for a in w['actors'].values() if a['type']=='person' and a['origin']=='background_entry' and e.live(a)]

class T(unittest.TestCase):
    def test_mix_and_spread(self):
        w=e.init(42,1000,'summary');self.assertTrue(w['init_v2'])
        n=fill(w);self.assertGreater(len(n),800)
        farm=sum(a['occupation'] in FARM for a in n)/len(n);self.assertGreater(farm,.25)
        south=[a for a in n if a['name'].startswith('南湾')];self.assertGreater(len({a['occupation'] for a in south}),4)
        d=Counter(a['finances']['annual_receipts'] for a in n if a['occupation']=='農民');self.assertGreater(len(d),30)
        self.assertGreater(statistics.pstdev(a['finances']['other_assets'] for a in n),20)
        e.audit(w)
    def test_legacy_world_without_marker(self):
        w=e.init(42,1000,'summary');w.pop('init_v2');n=fill(w)
        self.assertLessEqual(len({a['occupation'] for a in n if a['name'].startswith('南湾')}),3);self.assertLess(sum(a['occupation'] in FARM for a in n),.1*len(n))
if __name__=='__main__':unittest.main()

class Households(unittest.TestCase):
    def test_households(self):
        w=e.init(42,1000,'summary');e.begin(w)
        P={k:a for k,a in w['actors'].items() if a['type']=='person'};C=w['children']
        share=len(C)/(len(C)+len(P));self.assertTrue(.25<share<.4)
        sp=[k for k,a in P.items() if a.get('spouse')];self.assertTrue(.5<len(sp)/len(P)<.9)
        for k in sp:
            j=P[k]['spouse'];self.assertEqual(P[j]['spouse'],k);self.assertLessEqual(abs(P[k]['age']-P[j]['age']),16)
        for c in C.values():
            self.assertGreaterEqual(min(P[p]['age'] for p in c['parents'])-c['age'],18);self.assertLess(c['age'],18)
        kids=lambda k:sorted(c['age'] for c in C.values() if k in c['parents'])
        self.assertEqual(kids('17'),[2,6,9]);self.assertTrue(P['06'].get('spouse') and P['19'].get('spouse'))
        self.assertGreater(len({len(kids(k)) for k in sp}),3)
        e.audit(w)
    def test_legacy_households(self):
        w=e.init(42,1000,'summary');w.pop('init_v2');e.begin(w)
        self.assertFalse(w['actors']['17'].get('spouse'))
