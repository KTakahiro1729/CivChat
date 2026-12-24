import copy
import unittest
from unittest.mock import patch

import diplomacy
import engine
import observation
import political_history as politics
import real_economy

A,B='リュセ','オルシア'
KEY=diplomacy.key(A,B)

class Fixed:
    def random(self):return 0.
    def uniform(self,a,b):return (a+b)/2

class Negotiation(unittest.TestCase):
    def world(self):
        w=engine.init(42,44,'full');politics.configure(w);diplomacy.configure(w);engine.begin(w)
        return w

    def evidence(self,w,surplus):
        w['market_history']=[{A:{'real_flows':{'food':{'consumed':100,'unmet':900}}},B:{'real_flows':{'food':{'consumed':900,'unmet':0,'closing':surplus}}}}]
        return {A:{'food_shortfall':.9},B:{'food_shortfall':0.}}

    def test_request_refusal_restriction(self):
        w=self.world();rel=w['political_history']['relations'][KEY];row=w['diplomacy']['issues'][KEY]
        evidence=self.evidence(w,0);rel['tension']=.6
        with patch.object(engine,'rng',return_value=Fixed()):
            diplomacy.decide(w,engine,KEY,rel,evidence,politics.transition)
            self.assertEqual(row['pending']['kind'],'food')
            self.assertEqual(rel['state'],'peace')
            w['period']+=1;diplomacy.decide(w,engine,KEY,rel,evidence,politics.transition)
            self.assertEqual(row['rejections'],1);self.assertIsNone(row['pending'])
            w['period']+=1;diplomacy.decide(w,engine,KEY,rel,evidence,politics.transition)
            self.assertEqual(rel['state'],'dispute')
        self.assertEqual(diplomacy.factor(w,A,B),.4)
        self.assertEqual([e['kind'] for e in w['events'] if e['kind'].startswith('diplomatic_')][-4:],['diplomatic_proposal','diplomatic_refusal','diplomatic_restriction_imposed','diplomatic_transition'])
        self.assertEqual(len({e['id'] for e in w['events']}),len(w['events']))

    def test_accepted_food_contract_material_conservation(self):
        w=self.world();rel=w['political_history']['relations'][KEY];row=w['diplomacy']['issues'][KEY]
        evidence=self.evidence(w,300)
        diplomacy.decide(w,engine,KEY,rel,evidence,politics.transition)
        w['period']+=1;diplomacy.decide(w,engine,KEY,rel,evidence,politics.transition)
        self.assertIsNotNone(row['treaty']);self.assertEqual(row['treaty']['quantity'],225)
        w['period']+=1
        buyer,seller=politics.GOVERNMENTS[A],politics.GOVERNMENTS[B]
        before=(w['money'][buyer],w['money'][seller]);cash=sum(w['money'].values())
        # Reserve 100 units for the seller; capacity limits the transaction to 60.
        w['markets'][B]['price']=1.;w['markets'][B]['industries']['food']['price']=1.
        w['markets'][B]['household_spent']=100
        rows={A:{'food':dict(available=0,imports=0,exports=0)},B:{'food':dict(available=250,imports=0,exports=0)}}
        cap={KEY:60}
        deliveries=diplomacy.deliver(w,engine,rows,cap,1.)
        self.assertEqual(deliveries[0]['realized'],60)
        self.assertEqual(rows[A]['food']['available'],60);self.assertEqual(rows[B]['food']['available'],190)
        self.assertEqual(cap[KEY],0);self.assertEqual(row['treaty']['missed'],1)
        self.assertEqual((w['money'][buyer],w['money'][seller]),(before[0]-6000,before[1]+6000))
        self.assertEqual(sum(w['money'].values()),cash)
        # A reservation cannot manufacture food; no delivery below domestic demand.
        rows[B]['food']['available']=90;cap[KEY]=100
        self.assertEqual(diplomacy.deliver(w,engine,rows,cap,1.),[])
        self.assertEqual(cap[KEY],100)

    def test_generic_trade_preserves_domestic_food(self):
        w=self.world()
        for r,m in w['markets'].items():
            m.update(price=1.,spent=10000,household_spent=10000,capacity=100000)
            for k,v in m['industries'].items():v['price']=1.;v['output']=0
        w['markets'][B]['industries']['food']['output']=1
        w['season_trade_flows']=[dict(origin=B,destination=A,volume=100)]
        result=real_economy.clear(w,engine)
        self.assertEqual(result[B]['food']['exports'],0)
        self.assertEqual(result[B]['food']['consumed'],1)
        self.assertEqual(w['season_trade_flows'][0]['realized'],0)

    def test_settlement_lifts_active_restriction(self):
        w=self.world();rel=w['political_history']['relations'][KEY];row=w['diplomacy']['issues'][KEY]
        rel.update(state='dispute',since=-8,tension=.5)
        row.update(restriction=dict(initiator=A,recipient=B,until=6),rejections=1)
        evidence=self.evidence(w,0)
        with patch.object(engine,'rng',return_value=Fixed()):
            diplomacy.decide(w,engine,KEY,rel,evidence,politics.transition)
            self.assertEqual(row['pending']['kind'],'settlement')
            w['period']+=1;diplomacy.decide(w,engine,KEY,rel,evidence,politics.transition)
        self.assertEqual(rel['state'],'peace');self.assertIsNone(row['restriction']);self.assertEqual(row['rejections'],0)

class DiplomaticDeliveryMarketReflection(unittest.TestCase):
    """Review findings 100/101/102/104 (diplomatic part): a diplomatic
    delivery must reach the seller's and buyer's market balance,
    exports / imports and price even when the ordinary routes realize
    exactly as planned (previously the price correction in
    real_economy.clear only ran when the ordinary realized total
    differed from the planned total, so a diplomatic delivery was
    reflected only when some other trade happened to shortfall)."""

    def build(self,ordinary=0,food=250):
        w=engine.init(42,44,'full');politics.configure(w);diplomacy.configure(w);engine.begin(w)
        row=w['diplomacy']['issues'][KEY]
        row['treaty']=dict(id='D1',buyer=A,seller=B,quantity=60,until=w['period']+5,delivered=0,missed=0)
        for r,m in w['markets'].items():
            m.update(price=1.,spent=0,household_spent=0,demand=100)
            for v in m['industries'].values():v['price']=1.;v['output']=0
        w['markets'][B]['industries']['food']['output']=food
        # The pre-trade basis and provisional state society.clear
        # would have recorded: balance 500 in both regions, with the
        # ordinary planned trade (if any) already applied to it.
        for m in w['markets'].values():
            m['balance_pre_trade']=500;m['price_pre_trade']=m['price'];m['balance']=500
            m['sector_prices_pre_trade']={k:v['price'] for k,v in m['industries'].items()}
            m['basket_pre_trade']=m.get('basket',1)
        w['season_trade_flows']=[]
        if ordinary:
            w['markets'][B]['balance']-=ordinary;w['markets'][A]['balance']+=ordinary
            w['season_trade_flows']=[dict(origin=B,destination=A,volume=ordinary)]
        w['market_history']=[copy.deepcopy(w['markets'])]
        return w

    def test_delivery_reflected_without_any_other_shortfall(self):
        w=self.build()
        rows=real_economy.clear(w,engine)
        seller,buyer=w['markets'][B],w['markets'][A]
        self.assertEqual(rows[B]['food']['exports'],60)
        self.assertEqual(seller['exports'],60);self.assertEqual(buyer['imports'],60)
        self.assertEqual(seller['balance'],440);self.assertEqual(buyer['balance'],560)
        import society
        expected=society.price_sales(dict(seller,price=seller['price_pre_trade']),440)
        self.assertEqual((seller['sales'],seller['price']),expected)
        snap=w['market_history'][-1][B]
        self.assertEqual(snap['balance'],440);self.assertEqual(snap['price'],seller['price'])
        self.assertEqual(snap['exports'],60)

    def test_delivery_not_double_counted_when_correction_runs(self):
        # Ordinary planned 100, but only 120 units of food exist and
        # the diplomatic delivery takes 60 first, so the ordinary
        # route realizes 60 and the realized-trade correction runs.
        w=self.build(ordinary=100,food=120)
        real_economy.clear(w,engine)
        self.assertEqual(w['season_trade_flows'][0]['realized'],60)
        # 500 - 60 (ordinary realized) - 60 (diplomatic) on the
        # seller side; the diplomatic delivery is counted once.
        self.assertEqual(w['markets'][B]['balance'],380)
        self.assertEqual(w['markets'][A]['balance'],620)


class Observer(unittest.TestCase):
    def test_different_observation_same_history(self):
        base=engine.init(42,44,'full');politics.configure(base);diplomacy.configure(base)
        results=[];journals=[]
        for count,mode in [(0,'summary'),(5,'observed'),(100,'full')]:
            w=copy.deepcopy(base);observation.configure(w,count,mode);observation.refresh(w,engine)
            events=[];p=None
            with patch.object(engine,'EVENT_SINK',events.append):
                for i in range(8):
                    if i==4 and count==5:
                        observation.configure(w,25,'summary');observation.refresh(w,engine)
                    p,_=engine.step(w,p,novelty=False);engine.audit(w,p)
            for e in events:
                if e['kind']=='tracking':e.pop('observed',None)
            journals.append(events)
            self.assertLessEqual(len(w['tracked']),w['observation']['count'])
            for field in ('events','tracked','observation'):w.pop(field)
            w['config'].pop('log_mode')
            results.append(w)
        self.assertEqual(results[0],results[1]);self.assertEqual(results[1],results[2])
        self.assertEqual(journals[0],journals[1]);self.assertEqual(journals[1],journals[2])

    def test_nested_selection(self):
        w=engine.init(42,44,'full')
        observation.configure(w,5);observation.refresh(w,engine);first=list(w['tracked'])
        observation.configure(w,10);observation.refresh(w,engine)
        self.assertEqual(w['tracked'][:5],first)
