import copy
import random
import json
import unittest
import engine
import demographic_cohorts as dem
import cohort_migration as mig
import material_economy as mat
import conditional_history as history
import opaque_dynamics as opaque
import causal_opportunities as causal
import sf_mode
import world_laws


DROUGHT={'shocks':[dict(region='リュセ',commodity='food',start_period=1,end_period=4,bps=1000)]}


def world(n=100,scenario=None,opaque_on=False,migration=True):
    w=engine.init(42,n,'summary');sf_mode.configure(w,False);dem.configure(w)
    if migration:mig.configure(w)
    if opaque_on:opaque.configure(w)
    mat.configure(w,scenario)
    return w


def macro(w,quarters):
    for _ in range(quarters):
        mat.advance(w)
        if w['period']%4==3:dem.advance(w)
        w['period']+=1
    dem.audit(w,True);mat.audit(w,True)


class MaterialEconomy(unittest.TestCase):
    def test_baseline_zero_initial_capacity_uses_current_capacity(self):
        # Pointer 185: with the initial capacity as the scaling base,
        # a commodity starting at zero could never be produced, even
        # after equipment investment raised the current capacity.
        s={'regions':{'r':{'initial_capacity':{'food':0,'fuel':10,'goods':0},
                           'initial_labor':10}},'shocks':[]}
        cap={'food':100,'fuel':10,'goods':0}
        out=mat.baseline(s,'r',cap,10,0)
        self.assertEqual(out['food'],100)
        # A positive initial capacity keeps the original formula.
        self.assertEqual(out['fuel'],10)

    def test_multiple_routes_between_same_regions_add_capacity(self):
        # Pointer 189 (user decision 2026-12-21): separate routes
        # between the same pair of regions are separate freight
        # capacity, so their caps add up.
        w=engine.init(42,100,'summary');sf_mode.configure(w,False);dem.configure(w);mig.configure(w)
        t=w['routes'][0]
        w['routes'].append(dict(t))
        mat.configure(w)
        a,b=sorted((mat._region(w,t['a']),mat._region(w,t['b'])))
        row=[x for x in w[mat.FIELD]['routes'] if x['regions']==[a,b]]
        self.assertEqual(len(row),1)
        single=world()
        row1=[x for x in single[mat.FIELD]['routes'] if x['regions']==[a,b]]
        self.assertEqual(len(row1),1)
        for k in mat.COMMODITIES:
            self.assertEqual(row[0]['capacity'][k],2*row1[0]['capacity'][k])

    def test_direct_max_flow_reallocates_early_freight(self):
        s={'routes':[dict(regions=[a,b],capacity={'food':5}) for a,b in [('a','c'),('a','d'),('b','c')]],'closures':[]}
        shipments=mat.match(s,'food',1,dict(a=5,b=5,c=0,d=0),dict(a=0,b=0,c=5,d=5))
        self.assertEqual(sum(x['units'] for x in shipments),10)
        self.assertEqual([(x['origin'],x['destination']) for x in shipments],[('a','d'),('b','c')])

    def test_conservation_and_closure(self):
        pair=['リュセ','オルシア'];scenario={'closures':[dict(regions=pair,start_period=1,end_period=4)]}
        a=world();b=world(scenario=scenario)
        macro(a,8);macro(b,8)
        self.assertTrue(any(sorted((x['origin'],x['destination']))==sorted(pair) for x in a[mat.FIELD]['quarters'][0]['shipments']))
        for q in b[mat.FIELD]['quarters'][:4]:
            self.assertFalse(any(sorted((x['origin'],x['destination']))==sorted(pair) for x in q['shipments']))
        before=copy.deepcopy(b);mat.detail(b,2);self.assertEqual(b,before)
        b[mat.FIELD]['quarters'][0]['regions']['リュセ']['commodities']['food']['closing']+=1
        with self.assertRaises(ValueError):mat.audit(b,True)

    def test_drought_changes_population_and_fixed_law_is_respected(self):
        shock={'shocks':[dict(region='オルシア',commodity='food',start_period=1,end_period=4,bps=1000)]}
        a=world(migration=False);b=world(scenario=shock,migration=False)
        macro(a,4);macro(b,4)
        ar=a[dem.FIELD]['regions']['オルシア']['flows'][0];br=b[dem.FIELD]['regions']['オルシア']['flows'][0]
        self.assertGreater(br['food_shortage_bps'],ar['food_shortage_bps'])
        self.assertLess(br['births'],ar['births']);self.assertGreater(sum(br['deaths']),sum(ar['deaths']))
        c=world(scenario=shock,migration=False);world_laws.configure(c,'fixed:60','public')
        macro(c,4)
        for r,x in c[dem.FIELD]['regions'].items():
            self.assertEqual(x['flows'][0]['deaths'],[n if a+1>=60 else 0 for a,n in enumerate(x['initial'])])

    def test_shortage_refusal_conserves_counts_and_identity(self):
        w=world(scenario=DROUGHT);macro(w,4)
        f=mig.row_at(w,4);self.assertGreater(sum(sum(e['ages']) for e in f['shortage_blocked']),0)
        e=max(f['edges'],key=lambda e:sum(e['ages']));age=max(range(len(e['ages'])),key=lambda a:e['ages'][a])
        q=dem.migrant_at(w,4,e['origin'],e['destination'],age,0);i=q['identity']
        follow=dem.follow_at(w,i['region'],i['origin_period'],i['origin_age'],i['origin_rank'],4)
        self.assertEqual(q['end'],follow['end']);self.assertEqual(q['moves'],follow['moves'])
        f['shortage_bps'][e['destination']]+=1
        with self.assertRaises(ValueError):dem.audit(w,True)

    def test_shortage_changes_only_affected_destination_identities(self):
        w=world(scenario=DROUGHT);macro(w,4);f=mig.row_at(w,4);pre=dem.trace_all(w,4)[1][-1]
        potential=mig.draw(w,pre,4)[0];sh=dict(f['shortage_bps'])
        x=max(f['edges'],key=lambda e:sum(e['ages']))['destination'];sh[x]=10000
        kept,refused=mig.refuse(w,potential,sh,4);g=dict(f,edges=kept,shortage_blocked=refused,shortage_bps=sh)
        changed=0;rng=random.Random(1);people=[]
        for r,ages in pre.items():
            for a in sorted(range(len(ages)),key=lambda i:-ages[i])[:6]:people+=[(r,a,rng.randrange(ages[a])) for _ in range(25)]
        for e in f['edges']:   # include actual movers into the changed destination
            if e['destination']==x:
                a=max(range(len(e['ages'])),key=lambda i:e['ages'][i])
                for m in (0,e['ages'][a]-1):people.append((e['origin'],a,mig.reverse_rank(w,pre,f,x,a,mig.destination_rank(w,pre,f,e['origin'],x,a,m))[1]))
        for r,a,k in people:
            p=mig.forward_rank(w,pre,f,r,a,k);q=mig.forward_rank(w,pre,g,r,a,k)
            if p[0]!=q[0]:self.assertEqual((p[0],q[0]),(x,r));changed+=1
            for flow,t in ((f,p),(g,q)):self.assertEqual(mig.reverse_rank(w,pre,flow,t[0],a,t[1]),(r,k))
        self.assertGreater(changed,0)

    def test_dropping_refusal_records_fails_audit(self):
        for key in ('shortage_blocked','blocked'):
            w=world(scenario=DROUGHT);macro(w,4);f=mig.row_at(w,4)
            if key=='blocked':f[key]=[dict(origin='x',destination='y',ages=[0,1])]
            else:
                self.assertTrue(f[key]);f[key]=[]
            with self.assertRaises(ValueError):dem.audit(w,True)

    def test_opaque_full_engine_resolution_and_reload(self):
        a=world(100,opaque_on=True);b=world(200,opaque_on=True);p=q=None
        for i in range(8):
            p,ok=engine.step(a,p,novelty=False);self.assertTrue(ok)
            q,ok=engine.step(b,q,novelty=False);self.assertTrue(ok)
            if i==3:a=json.loads(json.dumps(a,ensure_ascii=False))
        for w,physics in ((a,p),(b,q)):
            engine.audit(w,physics);dem.audit(w,True);mat.audit(w,True);causal.audit(w,True);opaque.audit(w,True)
        self.assertEqual(a[mat.FIELD],b[mat.FIELD]);self.assertEqual(a[dem.FIELD],b[dem.FIELD])
        self.assertTrue(a[causal.FIELD]['records'])
        self.assertTrue(all(x['unit']==mat.UNIT for x in a[causal.FIELD]['records'].values()))

    def test_late_activation_preserves_prior_census(self):
        w=engine.init(42,100,'summary');dem.configure(w);mig.configure(w)
        w['period']=3;dem.advance(w);w['period']=4
        old=copy.deepcopy(w[dem.FIELD]);mat.configure(w);macro(w,4)
        for r,x in old['regions'].items():self.assertEqual(x['flows'],w[dem.FIELD]['regions'][r]['flows'][:1])
        self.assertEqual(old['migration']['flows'],w[dem.FIELD]['migration']['flows'][:1])

    def test_invalid_scenario(self):
        for case in [{'shocks':[dict(region='リュセ',commodity='food',start_period=0,end_period=4,bps=0)]},
                     {'production_bps':{'リュセ':{'food':1}}},{'closures':[dict(regions=['リュセ','東方その他'],start_period=1,end_period=0)]}]:
            with self.assertRaises(ValueError):world(scenario=case)


if __name__=='__main__':unittest.main()
