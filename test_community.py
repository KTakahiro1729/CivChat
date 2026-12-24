import unittest
import engine as e
import society as s
import community as c
import separation

class Community(unittest.TestCase):
    def setUp(self):
        self.w=e.init(40001,44,'full')
        e.begin(self.w)

    def make_right(self,k):
        w=self.w
        w['actors'][k]['skills']['research']=1
        for _ in range(2):
            oid=e.make(w,k,'research_report','new',1,100)
            s.research(w,k,oid,e.log)
        return oid

    def license(self,k,j):
        e.relation(self.w,k,j)['trust']=.95
        s.bargain(self.w,k,j,None,e.pay,e.log)

    def transfer(self):
        w=self.w
        for j in w['neighbors']['01']:w['ties']['01:'+j]['trust']=.4
        e.relation(w,'01','03').update(kind='family',trust=1,affinity=1)
        w['actors']['01']['alive']=False
        s.inherit(w,'01',e.pay,e.log,e.live)
        e.audit(w)

    def test_vote(self):
        w=self.w
        for k in ('01','02','03','04'):
            w['actors'][k]['preferences']['social']=int(k in ('01','02'))
        oid=self.make_right('01')
        self.license('01','02')
        self.transfer()
        self.license('03','04')
        g=w['guilds'][oid]
        self.assertEqual(set(g['members']),{'02','03','04'})
        self.assertEqual(g['fee'],150)
        g['members'].append('01')
        with self.assertRaises(AssertionError):e.audit(w)

    def test_dormant_right(self):
        w=self.w
        self.make_right('03')
        oid=self.make_right('01')
        self.transfer()
        self.assertNotEqual(w['actors']['03']['method'],oid)
        self.license('03','04')
        self.assertEqual(w['actors']['04']['method'],oid)

    def test_fiscal(self):
        w=self.w
        for k in c.PUBLIC:
            r=w['actors'][k]['market']
            self.assertEqual(w['markets'][r]['capacity'],sum(round(x['finances']['annual_receipts']*25)
                for j,x in w['actors'].items() if j not in c.PUBLIC and x['market']==r))
            before=w['markets'][r]['output']
            e.activity(w,k,'production')
            self.assertEqual(before,w['markets'][r]['output'])

    def test_real_evidence(self):
        w=self.w;p=None
        for _ in range(12):p,_=e.step(w,p)
        e.audit(w,p)
        self.assertGreater(w['event_counts']['plan_research'],0)
        self.assertGreater(w['event_counts']['plan_investment'],0)
        self.assertTrue(all(i['value']!=i['realized'] for i in w['device']['new_original_records']))

    def test_constitution(self):
        votes=[(True,False),(False,True),(False,True)]
        self.assertTrue(c.decide('majority',votes,False))
        self.assertFalse(c.decide('dual',votes,False))
        self.assertFalse(c.decide('crown',votes,False))

    def test_dual_with_an_empty_group(self):
        # A-10: a group with no voters does not veto. With no
        # transport voters, the non-transport majority decides; and
        # the other way round. Both groups present: unchanged, each
        # group needs its own majority. Nobody voting: still False.
        self.assertTrue(c.decide('dual',[(False,True),(False,True)],False))
        self.assertFalse(c.decide('dual',[(False,True),(False,False)],False))
        self.assertTrue(c.decide('dual',[(True,True),(True,True)],False))
        self.assertFalse(c.decide('dual',[(True,True),(True,False)],False))
        self.assertTrue(c.decide('dual',[(True,True),(False,True)],False))
        self.assertFalse(c.decide('dual',[],True))

    def test_trust(self):
        w=self.w
        c.child(w,'01','02',17,e.log)
        cid=list(w['children'])[-1]
        self.transfer()
        self.assertGreater(w['money'][cid],0)
        c.year(w,e.rng,e.pay,e.log,e.relation,e.new_adult,e.live)
        self.assertEqual(w['money'][cid],0)
        k=w['children'][cid]['adult']
        self.assertEqual(w['actors'][k]['parents'],['01','02'])
        self.assertEqual(w['actors'][k]['age'],18)
        e.audit(w)

class BirthAndMarriageConditions(unittest.TestCase):
    """A-11: community.year birth and marriage conditions, exercised
    on a minimal world with a scripted random source so each
    condition can be switched on and off on its own."""

    def make_world(self,draws,**overrides):
        def actor(age,**kw):
            base=dict(type='person',alive=True,age=age,market='R',location='L',
                      parents=[],solidarity=.5,arrears=False,industry='services',
                      finances={'annual_receipts':100,'annual_expenses':100})
            base.update(kw);return base
        w={'period':3,'children':{},'marriage':{},'markets':{'R':{}},
           'regions':{'R':{'population':1000}},'sites':{'L':'R','M':'R'},
           'funds':{'R':{'account':'fund:R','members':[],'history':[],'norm':.5}},
           'policies':{'R':'majority'},
           'money':{'fund:R':0,'a':1000,'b':1000},
           'actors':{'a':actor(30,id='a'),'b':actor(32,id='b')},
           'neighbors':{'a':['b'],'b':['a']},
           'ties':{'a:b':{'kind':'acquaintance','trust':.9},
                   'b:a':{'kind':'acquaintance','trust':.9}}}
        for key,value in overrides.items():
            if key in ('a','b'):
                w['actors'][key].update(value)
            elif key=='tie':
                w['ties']['a:b'].update(value);w['ties']['b:a'].update(value)
            else:
                w[key]=value
        self.log=[]
        values=iter(draws)
        class Rand:
            def random(self):
                return next(values)
            def choice(self,seq):
                return seq[0]
        rand=Rand()
        self.run_year=lambda: c.year(
            w,lambda w,key:rand,lambda *args:True,
            lambda w,kind,**kw:self.log.append((kind,kw)),
            lambda w,x,y:w['ties'].setdefault(x+':'+y,{'kind':'acquaintance','trust':0}),
            lambda *args,**kw:self.fail('no child should reach adulthood here'),
            lambda a:a.get('alive',True))
        return w

    def married_world(self,draws,**overrides):
        overrides.setdefault('a',{}).setdefault('spouse','b')
        overrides.setdefault('b',{}).setdefault('spouse','a')
        return self.make_world(draws,**overrides)

    def test_birth_inside_age_and_draw_conditions(self):
        # Both parents 46 (the oldest age that still counts) and a
        # draw below the 0.18 yearly rate: one child, born this period.
        w=self.married_world([.17],a={'age':46},b={'age':46})
        self.run_year()
        self.assertEqual(len(w['children']),1)
        child=next(iter(w['children'].values()))
        self.assertEqual(child['parents'],['a','b'])
        self.assertEqual(child['born'],3)
        self.assertIn('birth',[kind for kind,_ in self.log])

    def test_no_birth_at_or_above_the_rate(self):
        w=self.married_world([.18])
        self.run_year()
        self.assertEqual(w['children'],{})

    def test_no_birth_when_either_parent_is_over_46(self):
        for ages in ((47,30),(30,47)):
            with self.subTest(ages=ages):
                w=self.married_world([],a={'age':ages[0]},b={'age':ages[1]})
                self.run_year()
                self.assertEqual(w['children'],{})

    def test_no_birth_without_a_spouse(self):
        # A single person below the marriage rate still has no child;
        # the second draw is the migration check, kept above 0.12.
        w=self.make_world([.0,.99,.99,.99])
        self.run_year()
        self.assertEqual(w['children'],{})

    def test_marriage_inside_all_conditions(self):
        # Age gap exactly 15 and trust exactly at the 0.35 threshold
        # both still count; the draw is below the 0.08 yearly rate.
        w=self.make_world([.07],a={'age':30},b={'age':45},tie={'trust':.35})
        self.run_year()
        self.assertEqual(w['actors']['a']['spouse'],'b')
        self.assertEqual(w['actors']['b']['spouse'],'a')
        self.assertEqual(w['ties']['a:b']['kind'],'family')
        self.assertEqual(w['ties']['b:a']['kind'],'family')
        self.assertIn('marriage',[kind for kind,_ in self.log])

    def test_no_marriage_at_or_above_the_rate(self):
        w=self.make_world([.08,.99,.99,.99])
        self.run_year()
        self.assertNotIn('spouse',w['actors']['a'])

    def test_marriage_rejections(self):
        cases={
            'too young':dict(a={'age':18}),
            'too old':dict(a={'age':49},b={'age':40}),
            'age gap over 15':dict(a={'age':30},b={'age':46}),
            'trust below threshold':dict(tie={'trust':.34}),
            'already family':dict(tie={'kind':'family'}),
            'shared parent':dict(a={'parents':['p']},b={'parents':['p']}),
            'parent and child':dict(a={'parents':['b']}),
            'different location':dict(b={'location':'M'}),
            'candidate already married':dict(b={'spouse':'a'}),
        }
        for name,overrides in cases.items():
            with self.subTest(case=name):
                # First draws are the marriage attempts (below the
                # rate, so only the named condition can stop it);
                # later draws keep migration from firing.
                w=self.make_world([.0,.0,.99,.99,.99,.99],**overrides)
                self.run_year()
                self.assertNotEqual(w['actors']['a'].get('spouse'),'b')
                self.assertNotIn('marriage',[kind for kind,_ in self.log])



class MigrationSeparation(unittest.TestCase):
    """A-09: migration between the two sites of an active separation
    window does not happen; without the window the same setup moves."""

    def make_world(self,window=None):
        def actor(age,market,location):
            return dict(type='person',alive=True,age=age,market=market,
                        id='a' if location=='L' else 'b',
                        location=location,parents=[],solidarity=.5,
                        arrears=False,industry='services',
                        finances={'annual_receipts':100,
                                  'annual_expenses':100})
        w={'period':3,'children':{},'marriage':{},
           'markets':{'R':dict(sales=1,price=1,basket=1,base=1),
                      'S':dict(sales=2,price=1,basket=1,base=7)},
           'regions':{'R':{'population':1000},'S':{'population':1000}},
           'sites':{'L':'R','M':'S'},
           'funds':{r:{'account':'fund:'+r,'members':[],'history':[],
                       'norm':.5} for r in ('R','S')},
           'policies':{'R':'majority','S':'majority'},
           'money':{'fund:R':0,'fund:S':0,'a':1000,'b':1000},
           'actors':{'a':actor(30,'R','L'),'b':actor(60,'S','M')},
           'neighbors':{'a':['b'],'b':['a']},
           'ties':{'a:b':{'kind':'acquaintance','trust':.9,'affinity':.9},
                   'b:a':{'kind':'acquaintance','trust':.9,'affinity':.9}},
           'routes':[{'a':'L','b':'M','fare':1}]}
        if window is not None:
            separation.configure(w,*window)
        self.log=[];self.payments=[]
        self.draws=iter([.99,0.0,.99])  # marriage attempt, a migrates, b not
        case=self
        class Rand:
            def random(self):return next(case.draws)
            def choice(self,seq):return seq[0]
        rand=Rand()
        def pay(w_,x,y,n,reason):
            self.payments.append((x,y,n,reason));return True
        self.run_year=lambda: c.year(
            w,lambda w_,key:rand,pay,
            lambda w_,kind,**kw:self.log.append((kind,kw)),
            lambda w_,x,y:w_['ties'].setdefault(
                x+':'+y,{'kind':'acquaintance','trust':0}),
            lambda *args,**kw:self.fail('no child should reach adulthood'),
            lambda a:a.get('alive',True))
        return w

    def test_migration_blocked_inside_window(self):
        # Journal period is 4, inside the window 1 <= p < 10.
        w=self.make_world(window=('L','M',1,10))
        self.run_year()
        self.assertEqual(w['actors']['a']['location'],'L')
        self.assertEqual(w['actors']['a']['market'],'R')
        self.assertNotIn('migration',[kind for kind,_ in self.log])
        self.assertNotIn('移住運賃',[r for *_,r in self.payments])

    def test_migration_proceeds_without_window(self):
        w=self.make_world()
        self.run_year()
        self.assertEqual(w['actors']['a']['location'],'M')
        self.assertEqual(w['actors']['a']['market'],'S')
        self.assertIn('migration',[kind for kind,_ in self.log])

    def test_migration_proceeds_outside_window_periods(self):
        w=self.make_world(window=('L','M',10,20))
        self.run_year()
        self.assertEqual(w['actors']['a']['location'],'M')
