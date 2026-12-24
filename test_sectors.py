import unittest
import engine as e
import society as s
import shock

class Sector(unittest.TestCase):
    def test_lag(self):
        d=shock.compare(40002,44)
        c,t=d['control'],d['shortage']
        for delay,k in enumerate(['fuel','transport','food']):
            if delay:self.assertEqual(c[0][k],t[0][k])
            self.assertGreater(t[delay][k],c[delay][k])
        self.assertLess(t[-1]['fuel']-c[-1]['fuel'],t[3]['fuel']-c[3]['fuel'])

    def test_fixed_demand_lag(self):
        import sectors,copy
        w=e.init(42,44);e.begin(w)
        r='ネルヴァ';m=w['markets'][r];m['demand']=m['capacity']
        u=copy.deepcopy(m)
        for i in range(3):
            w['supply_factors']={}
            sectors.update(w,r,m)
            w['supply_factors']={r:{'fuel':.5}}
            sectors.update(w,r,u)
            for delay,k in enumerate(['fuel','transport','food']):
                x,y=m['industries'][k]['price'],u['industries'][k]['price']
                if i<delay:self.assertEqual(x,y)
                else:self.assertGreater(y,x)

    def test_lineage(self):
        w=e.init(42,44);e.begin(w)
        a=w['actors']['02'];a['skills']['research']=1
        for i in range(5):
            if i==2:w['markets'][a['market']]['industries']['fuel']['price']=1.5
            oid=e.make(w,'02','research_report','研究',1,1)
            s.research(w,'02',oid,e.log)
        self.assertEqual(w['methods'][oid]['saving'],1)
        self.assertEqual(w['methods'][oid]['output'],1)
        self.assertEqual(w['methods'][w['methods'][oid]['parent']]['branch'],'output')
        e.audit(w)

    def test_frozen_history(self):
        w=e.init(1,44);e.step(w)
        key='ネルヴァ'
        v=w['market_history'][0][key]['industries']['food']['price']
        w['markets'][key]['industries']['food']['price']=2
        self.assertEqual(w['market_history'][0][key]['industries']['food']['price'],v)

class FoodPressure(unittest.TestCase):
    def test_shortfall_factors(self):
        import sectors
        w={'markets':{'A':{'industries':{'food':{'supply':1.}}}},'food_pressure':1}
        self.assertEqual((sectors.shortfall(w,'A'),sectors.death_factor(w,'A'),sectors.birth_factor(w,'A')),(0.,1.,1.))
        w['markets']['A']['industries']['food']['supply']=.7
        self.assertAlmostEqual(sectors.shortfall(w,'A'),.3);self.assertAlmostEqual(sectors.death_factor(w,'A'),1.6);self.assertAlmostEqual(sectors.birth_factor(w,'A'),.55)
        self.assertNotIn('food_supply_ref',w)
        w.pop('food_pressure');self.assertEqual((sectors.death_factor(w,'A'),sectors.birth_factor(w,'A')),(1.,1.))
        self.assertEqual(sectors.shortfall({},'A'),0.)

    def test_shortfall_zero_supply_with_established_ref(self):
        import sectors
        w={'markets':{'A':{'industries':{'food':{'supply':0.}}}},'food_pressure':1,'food_supply_ref':{'A':1.}}
        self.assertEqual(sectors.shortfall(w,'A'),1.)
        self.assertEqual(sectors.death_factor(w,'A'),3.);self.assertAlmostEqual(sectors.birth_factor(w,'A'),.1)
        self.assertEqual(w['food_supply_ref'],{'A':1.})

    def test_shortfall_zero_supply_without_ref(self):
        import sectors
        # s=0 before any reference is recorded: full shortfall, and
        # shortfall() itself records nothing (it is a pure read, B-14).
        w={'markets':{'A':{'industries':{'food':{'supply':0.}}}},'food_pressure':1}
        self.assertEqual(sectors.shortfall(w,'A'),1.)
        self.assertNotIn('food_supply_ref',w)
        # Without a recorded reference the nominal supply (1.0) is the
        # reference, so the first positive observation does not become
        # its own reference and report no shortfall.
        w['markets']['A']['industries']['food']['supply']=.8
        self.assertAlmostEqual(sectors.shortfall(w,'A'),.2)
        self.assertNotIn('food_supply_ref',w)
        w['markets']['A']['industries']['food']['supply']=.4
        self.assertAlmostEqual(sectors.shortfall(w,'A'),.6)

    def test_shortfall_stored_zero_ref_counts_as_unset(self):
        import sectors
        # A ref of 0 stored by an old save / external edit must not divide:
        # the nominal supply is used instead, and shortfall() does not
        # rewrite the stored value.
        w={'markets':{'A':{'industries':{'food':{'supply':0.}}}},'food_pressure':1,'food_supply_ref':{'A':0.}}
        self.assertEqual(sectors.shortfall(w,'A'),1.)
        w['markets']['A']['industries']['food']['supply']=.9
        self.assertAlmostEqual(sectors.shortfall(w,'A'),.1)
        self.assertEqual(w['food_supply_ref'],{'A':0.})

    def test_update_records_unshocked_reference(self):
        import sectors
        # A food supply shock already running at the first update (the
        # first year) must show up as a shortfall: update records the
        # reference from the unshocked supply, not the shocked one.
        def world(output,shock,pressure=1):
            rows={k:dict(price=1.,capacity=100,output=output) for k in sectors.WEIGHTS}
            w={'markets':{'A':dict(capacity=100,demand=100,industries=rows)},
               'supply_factors':{'A':{'food':shock}}}
            if pressure:w['food_pressure']=1
            return w
        w=world(100,.5);sectors.update(w,'A',w['markets']['A'])
        self.assertEqual(w['markets']['A']['industries']['food']['supply'],.5)
        self.assertEqual(w['food_supply_ref'],{'A':1.})
        self.assertEqual(sectors.shortfall(w,'A'),.5)
        # Output below capacity: the reference is that region's own
        # unshocked supply (.8+.2*.5=.9), so the shortfall is the shock.
        w=world(50,.5);sectors.update(w,'A',w['markets']['A'])
        self.assertAlmostEqual(w['food_supply_ref']['A'],.9)
        self.assertAlmostEqual(sectors.shortfall(w,'A'),.5)
        # A recorded reference is not overwritten by later updates.
        w['supply_factors']={}
        sectors.update(w,'A',w['markets']['A'])
        self.assertAlmostEqual(w['food_supply_ref']['A'],.9)
        self.assertEqual(sectors.shortfall(w,'A'),0.)
        # Worlds without food_pressure record no reference.
        w=world(100,.5,pressure=0);sectors.update(w,'A',w['markets']['A'])
        self.assertNotIn('food_supply_ref',w)
        # Before the first year-end no reference is recorded yet; the
        # nominal supply is the reference in the meantime, so a running
        # shock still shows.  At the year-end update the unshocked
        # supply is recorded.
        w=world(100,.5);w['period']=0;sectors.update(w,'A',w['markets']['A'])
        self.assertNotIn('food_supply_ref',w)
        self.assertEqual(sectors.shortfall(w,'A'),.5)
        w['period']=3;sectors.update(w,'A',w['markets']['A'])
        self.assertEqual(w['food_supply_ref'],{'A':1.})
        self.assertEqual(sectors.shortfall(w,'A'),.5)

    def test_shortfall_missing_supply_is_zero(self):
        import sectors
        self.assertEqual(sectors.shortfall({},'A'),0.)
        self.assertEqual(sectors.shortfall({'markets':{'A':{'industries':{'food':{}}}}},'A'),0.)
        self.assertEqual(sectors.shortfall({'markets':{'A':{'industries':{'food':{'supply':None}}}}},'A'),0.)
