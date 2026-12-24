import unittest,copy,tempfile
from pathlib import Path
import affect_dynamics as d,emotions as em,engine as e,play
from reset_early import reset
class Feedback(unittest.TestCase):
    def test_mapping_and_decay(self):
        self.assertEqual(set(em.ALL),set(d.VECTORS))
        w=e.init(1,100);w.update(emotion_version=1,affect_dynamics_version=1)
        k='01';row=dict(actor=k,id='test',emotion='怒り',intensity=1.,context={},interpretation=None,sampling_slot='context_outlier')
        d.ingest(w,row);v=d.snapshot(w,k)
        self.assertGreater(v['friction'],0);self.assertLess(d.acceptance_bias(v),0)
        self.assertIsNone(row['interpretation'])
        d.consume(w,k);self.assertAlmostEqual(d.snapshot(w,k)['friction'],v['friction']*.91)
        w['period']+=1;self.assertAlmostEqual(d.snapshot(w,k)['friction'],v['friction']*.91*.48)
    def test_effect_samples_are_not_fixed_to_first_callers(self):
        # 40 records of one kind keep 8 samples drawn from across the
        # whole call sequence (reservoir sampling), not the first 8.
        w=dict(period=0,seed=7,affect_dynamics_version=1,emotion_version=1,
               affect_state={},affect_effects={})
        for i in range(40):d.record(w,'a%02d'%i,'kindx',0,1)
        kept=[s['actor'] for s in w['affect_effects']['1']['samples']['kindx']]
        self.assertEqual(len(kept),8)
        self.assertNotEqual(kept,['a%02d'%i for i in range(8)])
        self.assertTrue(any(int(a[1:])>=8 for a in kept))
    def test_mourning_only_subject_counts_as_active(self):
        # A subject whose personal state was consumed away but who is
        # still mourning has a non-zero snapshot (mourning vector) and
        # must be counted among the active subjects.
        w=e.init(1,100);w.update(emotion_version=1,affect_dynamics_version=1)
        w['affect_state']={};w['mourning']={'01':dict(level=1.,period=w['period'],of=['02'])}
        self.assertEqual(d.report(w,w['period']+1)['active_subjects'],1)
        # And with no mourning and no state, nobody is active.
        w['mourning']={}
        self.assertEqual(d.report(w,w['period']+1)['active_subjects'],0)
    def test_context_does_not_change_effect(self):
        a=e.init(1,100);a.update(emotion_version=1,affect_dynamics_version=1);b=copy.deepcopy(a)
        r=dict(actor='01',id='test',emotion='喜び',intensity=.8,context={'kind':'birth'},interpretation=None)
        d.ingest(a,r);r['context']['kind']='cut_expense';d.ingest(b,r)
        self.assertEqual(d.snapshot(a,'01'),d.snapshot(b,'01'))
        c=copy.deepcopy(a);before=d.snapshot(c,'01')
        r['context']['awareness']='unverified';d.ingest(c,r);self.assertEqual(before,d.snapshot(c,'01'))
    def test_context_changes_attribution_even_when_effect_equal(self):
        # C-08: the snapshot above is affect-only; the attribution
        # side DOES depend on the context kind, and this test now
        # checks that side instead of passing by accident.
        import attribution
        def run(kind):
            w=e.init(1,100);w.update(emotion_version=1,affect_dynamics_version=1,attribution_version=1)
            for i in range(30):
                row=dict(actor='01',id=f't{i}',draw_key=f'k{i}',emotion='喜び',intensity=.8,context={'kind':kind},interpretation=None)
                d.ingest(w,row)
            return w
        a=run('birth');b=run('cut_expense')
        self.assertIn('activity:birth',a.get('attributions',{}).get('01',{}))
        self.assertIn('activity:cut_expense',b.get('attributions',{}).get('01',{}))
        self.assertNotIn('activity:cut_expense',a.get('attributions',{}).get('01',{}))
    def test_attribution_prunes_dead_actors(self):
        # C-09: entries of dead holders and entries pointing at dead
        # actors are dropped by prune_dead.
        import attribution
        w=e.init(1,100);w.update(emotion_version=1,affect_dynamics_version=1,attribution_version=1)
        w['attributions']={'01':{'self':dict(positive=1.,negative=0.,vector=[0.]*7,last=0),
                                 'actor:02':dict(positive=1.,negative=0.,vector=[0.]*7,last=0)},
                           '02':{'self':dict(positive=1.,negative=0.,vector=[0.]*7,last=0)}}
        w['actors']['02']['alive']=False
        attribution.prune_dead(w)
        self.assertNotIn('02',w['attributions'])
        self.assertNotIn('actor:02',w['attributions']['01'])
        self.assertIn('self',w['attributions']['01'])
    def test_integrated(self):
        with tempfile.TemporaryDirectory() as t:
            w=reset(Path(t)/'a',actors=100);off=copy.deepcopy(w);off['affect_dynamics_version']=0
            p=play.advance(w,None,None,'host');q=play.advance(off,None,None,'host')
            a=w['reports'][-1]['affect']['effects']['counts']
            self.assertTrue(a);self.assertFalse(off['reports'][-1]['affect']['effects']['counts'])
            self.assertTrue(all(x['interpretation'] is None for h in w['emotion_records'].values() for x in h))
            e.audit(w,p);e.audit(off,q)
if __name__=='__main__':unittest.main()
