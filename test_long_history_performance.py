"""Exact history sharing and deterministic dispatch regression tests."""
import copy
import statistics
import tempfile
import time
import unittest
from pathlib import Path
from fractions import Fraction as F
from unittest.mock import patch

import causal_rules
import chunk_storage
import evolution
from types import SimpleNamespace
from physics.engine import Branch, Engine, Record, Source, Target, _HistoryMap
from physics.test_engine import branch, engine


class LongHistoryTests(unittest.TestCase):
    def test_deep_history_and_active_only_materialization(self):
        p=engine([branch('root','old')])
        target=Target(60,'shop','plate')
        for i in range(1100):
            bid=next(iter(p.active))
            s=Source(f's{i}','creation',55,str(i))
            b=Branch(str(i),F(1),{target:Record(s.text,s.id)},{s.id:s})
            p.transition({bid:[b]},reason='intervention',intervention=True)
        self.assertIsInstance(p._branches['1098'].records,_HistoryMap)
        self.assertIsInstance(p._branches['1099'].records,dict)
        self.assertEqual(p._branches['1098'].records[target].text,'1098')
        self.assertEqual(list(p._branches['1098'].sources),['s1098'])
        self.assertEqual(p._branches['root'].records[target].text,'old')
        c=copy.deepcopy(p)
        self.assertEqual(c.events[-2],p.events[-2])
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)/'a';b=Path(tmp)/'b'
            p.export(a,compact=True)
            q=Engine.load(a);q.export(b,compact=True)
            for name in ('physics_state.json','physics.jsonl'):
                self.assertEqual((a/name).read_bytes(),(b/name).read_bytes())
            self.assertEqual(q.events[-2],p.events[-2])

    def test_deep_history_growth_rate_is_capped(self):
        # Growth-rate cap for the deep-history transition loop above.
        # Basis: the 2026-12-20 measurement record for the long-run cost
        # bundle (CivChat_第4群_長期ラン計算量_計測記録_2026-12-20.md)
        # reads growth by doubling ratios: near-linear items measure
        # about 2x per doubling, while quadratic items measure about 4x
        # or more per doubling (e.g. item #25: 4x entries -> about 20x
        # cumulative time). At introduction this loop measured, on the
        # development VM, medians of 0.013s / 0.026s / 0.054s for
        # 275 / 550 / 1100 transitions (ratios about 2.0). The cap of
        # 3.2 per doubling sits between the linear and quadratic
        # readings, with room for shared-CI timing noise; medians of 3
        # runs are compared so a single slow run cannot trip it.
        def run(n):
            p=engine([branch('root','old')])
            target=Target(60,'shop','plate')
            start=time.perf_counter()
            for i in range(n):
                bid=next(iter(p.active))
                s=Source(f's{i}','creation',55,str(i))
                b=Branch(str(i),F(1),{target:Record(s.text,s.id)},{s.id:s})
                p.transition({bid:[b]},reason='intervention',intervention=True)
            return time.perf_counter()-start
        scales=(550,1100,2200)
        run(scales[0])
        medians=[statistics.median(run(n) for _ in range(3)) for n in scales]
        for smaller,larger in zip(medians,medians[1:]):
            self.assertLessEqual(larger/smaller,3.2,
                f'growth ratio {larger/smaller:.2f} exceeds cap 3.2 '
                f'(medians {medians})')

    def test_contact_order_and_relation_addition(self):
        w={'actors':{k:{'location':site,'alive':alive} for k,site,alive in
                     [('b','x',True),('a','x',True),('2','x',True),('z','y',True),('d','x',False)]},
           'neighbors':{'b':['z','d','a'],'a':['b']}}
        api=SimpleNamespace(live=lambda a:a['alive'])
        idx=causal_rules.ContactIndex(w,api)
        self.assertEqual(idx.contacts(['b','a']),['a','b'])
        w['neighbors']['b'].append('2')
        self.assertEqual(idx.contacts(['b','a']),['2','a','b'])
        calls=[]
        def known(w,p,rec,state,api,actor,contact_index=None):
            calls.append(contact_index.contacts(['b']))
        known._civchat_schema2=True
        def arbitrary(w,p,rec,state,api,actor):
            w['actors']['z']['location']='x'
            w['actors']['a']['alive']=False
        evolution.dispatch(w,None,{'on_start':[({},known),({},arbitrary),({},known)]},'on_start',api)
        self.assertEqual(calls,[['2','a'],['2','z']])

    def test_identical_manifest_reuse_and_changed_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);a=root/'a';b=root/'b';c=root/'c'
            for d in (a,b,c):d.mkdir()
            original=b'x'*400000
            first=chunk_storage.write(a/'world.json',original)
            with patch.object(chunk_storage,'chunks',side_effect=AssertionError('redundant chunking')):
                self.assertEqual(first,chunk_storage.write(b/'world.json',original,previous=a/'world.json'))
            self.assertEqual(chunk_storage.read(b/'world.json'),original)
            other=original+b'y'
            chunk_storage.write(c/'world.json',other,previous=b/'world.json')
            self.assertEqual(chunk_storage.read(c/'world.json'),other)


if __name__=='__main__':
    unittest.main()
