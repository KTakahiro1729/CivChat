import unittest,copy,tempfile
from pathlib import Path
import engine as e
class Test(unittest.TestCase):
 def run_periods(self,w,n,p=None):
  for _ in range(n):p,ok=e.step(w,p);self.assertTrue(ok)
  e.audit(w,p);return p
 def test_baseline(self):
  w=e.init(40001,44,"full");p=self.run_periods(w,12)
  self.assertTrue(w['objects']);self.assertTrue(any(x['kind']=='sale' or x['kind']=='background_sale' for x in w['events']))
  self.assertGreater(w['physics_meta']['trials'],0)
  for x in w['events']:
   if x['kind']=='exchange' and x['activity']=='family':self.assertEqual(x['relation'],'family');self.assertEqual(w['actors'][x['peer']]['type'],'person')
 def test_determinism(self):
  a=e.init(42,44,"full");b=e.init(42,44,"full");self.run_periods(a,8);self.run_periods(b,8);self.assertEqual(a,b)
 def test_pause(self):
  w=e.init(42,44,"full");p,ok=e.step(w,None,True);self.assertFalse(ok);self.assertTrue(w['queue']);n=len(w['events'])
  p,ok=e.step(w,p,True);self.assertFalse(ok);self.assertEqual(n,len(w['events']))
  req=w['requests'][-1];e.register(w,{'request':req['id'],'name':'研究会','skill':'learn','ops':[{'op':'produce','kind':'teaching_material','units':2},{'op':'share'}]})
  self.assertEqual(req['status'],'registered');self.assertEqual(len(w['extensions']),1)
  p,ok=e.step(w,p,False);self.assertTrue(ok);e.audit(w,p)
 def test_rules_have_effect(self):
  a=e.init(42,44,"full");self.run_periods(a,4);req=a['requests'][0]
  b=copy.deepcopy(a)
  for w,kind in [(a,'equipment'),(b,'publication')]:
   e.register(w,{'request':req['id'],'name':'新活動','skill':'learn','ops':[{'op':'produce','kind':kind,'units':3}]})
   k=req['actor'];w['actors'][k]['skills']['learn']=1;w['actors'][k]['hours']=900
   for n in range(20):
    w['period']=4+n;e.execute_rule(w,k,'E:'+req['id'])
  ax=[o for o in a['objects'].values() if o['topic']=='新活動'];bx=[o for o in b['objects'].values() if o['topic']=='新活動']
  self.assertTrue(ax and bx);self.assertEqual({o['kind'] for o in ax},{'equipment'});self.assertEqual({o['kind'] for o in bx},{'publication'})
 def test_generation(self):
  w=e.init(42,44,"full")
  for k,a in w['actors'].items():
   if a['type']=='person':
    a['alive']=False
    # Estate settlement, as inherit would do at death: the money
    # audit (review110 B-16) requires a dead account to be empty.
    e.pay(w,k,e.BG,w['money'][k],'遺産の背景世帯移管')
  e.begin(w);self.assertEqual(sum(e.live(a) and a['type']=='person' for a in w['actors'].values()),36);self.assertTrue(any(a['origin']=='background_entry' for a in w['actors'].values()));e.audit(w)
 def test_no_adult_replenish(self):
  w=e.init(42,44,"full");w.pop('init_v2');self.assertTrue(w['no_adult_replenish']);n=lambda:sum(e.live(a) and a['type']=='person' for a in w['actors'].values())
  e.begin(w);self.assertEqual(n(),36)
  for k in [k for k,a in w['actors'].items() if a['type']=='person'][:5]:w['actors'][k]['alive']=False
  w['period']=4;e.begin(w);self.assertEqual(n(),31)
  w.pop('no_adult_replenish');e.begin(w);self.assertEqual(n(),36)
 def test_pop_tracked(self):
  # A-11: expected values below are worked out by hand from the
  # stated rule (each tracked adult stands for population/adults of
  # the region, so the change is population*(births-deaths)/adults),
  # not by re-running the implementation's own formula on live data.
  def world(population,adults,births):
   actors={str(i):{'type':'person','alive':True,'location':'L'} for i in range(adults)}
   children={f'm:{i}':{'parents':[],'age':0,'born':3,'location':'L'} for i in range(births)}
   return {'period':3,'regions':{'R':{'population':population}},'sites':{'L':'R'},
           'actors':actors,'children':children}
  # 1000 people, 4 adults, 2 births, 1 death: net +1 of 4 adults,
  # so the region grows by a quarter of 1000.
  w=world(1000,4,2);e.track_population(w,e.Counter({'R':1}))
  self.assertEqual(w['regions']['R']['population'],1250)
  # Births and deaths cancel: no change.
  w=world(1000,4,1);e.track_population(w,e.Counter({'R':1}))
  self.assertEqual(w['regions']['R']['population'],1000)
  # Every tracked adult dies and nobody is born: population to zero.
  w=world(1000,4,0);e.track_population(w,e.Counter({'R':4}))
  self.assertEqual(w['regions']['R']['population'],0)
  # No tracked adults and no births or deaths: unchanged, no crash.
  w=world(500,0,0);e.track_population(w,e.Counter())
  self.assertEqual(w['regions']['R']['population'],500)
  # The pop_tracked marker still gates the tracked accounting.
  w=e.init(42,44,"full");self.assertTrue(w['pop_tracked']);e.begin(w)
  w.pop('pop_tracked');self.assertFalse(e.pop_tracked(w))
 def test_population_never_goes_negative(self):
  # A-11 boundary, fixed by A-01: deaths exceeding the adults no
  # longer drive the population below zero (marker removed as the
  # test's own note instructed).
  w={'period':3,'regions':{'R':{'population':1000}},'sites':{'L':'R'},
     'actors':{'0':{'type':'person','alive':True,'location':'L'}},'children':{}}
  e.track_population(w,e.Counter({'R':2}))
  self.assertGreaterEqual(w['regions']['R']['population'],0)
 def test_population_opening_adults_and_floor(self):
  # A-01/A-02: the denominator is the opening (start-of-year) adult
  # count, and a region's population never goes below zero even when
  # deaths (adult + minor) exceed that count.
  w=e.init(42,44,"full");e.begin(w)
  # begin() records this year's opening adults, by region.
  stored=w['population_opening_adults'];self.assertEqual(stored['period'],0)
  for r in w['regions']:
   self.assertEqual(stored['adults'][r],sum(e.live(a) and a['type']=='person' and e.site_region(w,a['location'])==r for a in w['actors'].values()))
  r=next(iter(w['regions']));site=next(s for s in w['sites'] if e.site_region(w,s)==r)
  # Normal case, opening != year-end adults: one birth, three deaths,
  # ten opening adults -- the change is scaled by ten, whatever the
  # number of adults alive at the call.
  w['children']['m:t']={'parents':[],'age':0,'school':0,'born':w['period'],'location':site}
  w['regions'][r]['population']=1000000
  e.track_population(w,e.Counter({r:3}),{r:10})
  self.assertEqual(w['regions'][r]['population'],1000000+round(1000000*(1-3)/10))
  # Extreme deaths: more deaths than opening adults floors at zero,
  # never negative (the A-01 reproduction: 1 adult, 2 deaths).
  w['regions'][r]['population']=1000000
  e.track_population(w,e.Counter({r:2}),{r:1})
  self.assertEqual(w['regions'][r]['population'],0)
  w['regions'][r]['population']=1000000
  e.track_population(w,e.Counter({r:1000}),{r:10})
  self.assertEqual(w['regions'][r]['population'],0)
  # No opening adults at all, with (minor) deaths: still not negative.
  w['regions'][r]['population']=1000000
  e.track_population(w,e.Counter({r:2}),{r:0})
  self.assertEqual(w['regions'][r]['population'],0)
 def test_physics_resume(self):
  a=e.init(40001,44,"full");p=self.run_periods(a,12)
  with tempfile.TemporaryDirectory() as tmp:
   e.save(Path(tmp)/'w.json',a);p.export(Path(tmp)/'phy');b=e.load(Path(tmp)/'w.json');q=e.Engine.load(Path(tmp)/'phy')
   p=self.run_periods(a,4,p);q=self.run_periods(b,4,q)
   self.assertEqual(a,b);self.assertEqual(p.audit(),q.audit())
 def test_scaled_population(self):
  w=e.init(7,300,'summary');w.pop('init_v2');p=self.run_periods(w,4)
  self.assertEqual(len(w['actors']),300)
  self.assertEqual(sum(a['entries'] for a in w['actors'].values()),1200)
  self.assertEqual(w['config']['organizations'],30)
  self.assertEqual(len(w['main_ids']+w['sub_ids']),25)
  self.assertEqual(sum(len(v) for v in w['neighbors'].values()),len(w['ties']))
  self.assertTrue(all(w['ties'].get(k+':'+j) for k,vs in w['neighbors'].items() for j in vs))
  self.assertEqual(len(w['pending_actors']),len(set(w['pending_actors'])))
 def test_logging_does_not_change_state(self):
  a=e.init(42,100,'full');b=e.init(42,100,'summary')
  self.run_periods(a,4);self.run_periods(b,4)
  self.assertEqual(a['actors'],b['actors']);self.assertEqual(a['money'],b['money']);self.assertEqual(a['ties'],b['ties']);self.assertEqual(a['objects'],b['objects']);self.assertEqual(a['event_counts'],b['event_counts'])
  self.assertGreater(len(a['events']),len(b['events']))
 def test_observation_seats_do_not_shift_action_queue(self):
  # Finding 11 follow-up (PR #118 remainder): every observation-seat
  # draw (rotation, main-seat top-up, sub-seat draws) runs on the seat
  # stream and the action queue is shuffled on its own stream, so a
  # different seat state at a year boundary must leave the order life
  # behaviour runs in untouched.
  a=e.init(42,44,"full");b=e.init(42,44,"full")
  self.run_periods(a,4);self.run_periods(b,4)
  b['main_ids']=list(b['main_ids'][:5])
  e.begin(a);e.begin(b)
  self.assertNotEqual(a['tracked'],b['tracked'])
  self.assertEqual(a['queue'],b['queue'])


class StepHelpers(unittest.TestCase):
    """A-14: the pieces moved out of step() keep their behaviour."""

    def test_activity_names_order_and_dedup(self):
        a={'special':['learn','trade']}
        self.assertEqual(e._activity_names({},'k',a,False),
                         ['learn','trade','family','social','rest'])
        self.assertEqual(e._activity_names({},'k',a,True),
                         ['learn','trade','maintenance','negotiation',
                          'service'])

    def test_pay_living_costs(self):
        w=e.init(42,44,"full")
        a=w['actors']['01']
        a['due']=1000;a['arrears']=0
        before=w['money']['01']
        paid=e._pay_living_costs(w,'01',a,False)
        self.assertEqual(paid,1000)
        self.assertEqual(a['arrears'],0)
        self.assertEqual(w['money']['01'],before-1000)
        self.assertNotIn('due',a)

if __name__=='__main__':unittest.main()
