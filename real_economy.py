"""Stock/flow quantities in base-price-equivalent cents, not literal tonnes.
Tracks modeled output and household basket fulfilment without minting money.

Definitions (review package 3 #12/#13): 'unmet' is the stock
shortfall against the affordable amount only (affordable - consumed);
it does not include the part of need that purchasing power could not
reach. That part is recorded separately as 'unmet_affordability'
(need - affordable, floored at 0), and 'unmet_total' is need -
consumed (floored at 0). The undelivered part of what households
already paid for is not refunded by this module (it mints no money);
its value is recorded per commodity as 'shortfall_cents'
(unmet x unit price) and summed into the regional event as
'unsettled_cents', so the unpaid-for-delivery amount stays visible
as a claim instead of disappearing from the accounts.
"""
import copy

import sectors
import society
import political_history as politics
import diplomacy
# Perishability assumptions explicit in this executable table.
RETENTION={'food':.45,'fuel':.85,'goods':.90,'transport':0.,'services':0.}
_ZERO_TRADE={'volume_out':0,'realized_out':0,'volume_in':0,'realized_in':0}

def distribute(total,weights):
    denom=sum(weights.values())
    if total<=0 or denom<=0:return {k:0 for k in weights}
    raw={k:total*v//denom for k,v in weights.items()}
    left=total-sum(raw.values())
    for k in sorted(weights,key=lambda k:(-(total*weights[k]%denom),k))[:left]:raw[k]+=1
    return raw

def clear(w,api):
    markets=w['markets'];state=w.setdefault('real_stocks',{})
    rows={}
    for region,m in markets.items():
        old=state.get(region,{})
        rows[region]={}
        for kind in sectors.WEIGHTS:
            stock=old.get(kind,0);production=max(0,m['industries'][kind]['output'])
            rows[region][kind]=dict(opening=stock,production=production,imports=0,exports=0,available=stock+production,consumed=0,other_use=0,unmet=0,loss=0,closing=0)
    negotiated=diplomacy.active(w)
    if negotiated:
        capacity=diplomacy.capacity(w,politics.routes(w),politics.region)
        deliveries=diplomacy.deliver(w,api,rows,capacity,sectors.WEIGHTS['food'])
    # Transfer only stock actually available. Exports/imports match by commodity.
    for t in w.get('season_trade_flows',[]):
        a,b=rows[t['origin']],rows[t['destination']]
        weights={k:v['available'] for k,v in a.items()}
        if negotiated:
            reserve=diplomacy.domestic_food_request(markets[t['origin']],sectors.WEIGHTS['food'])
            weights['food']=max(0,weights['food']-reserve)
        n=min(t['volume'],sum(weights.values()))
        if negotiated:
            key=diplomacy.key(t['origin'],t['destination']);n=min(n,capacity.get(key,0));capacity[key]=capacity.get(key,0)-n
        # Always record the actually-moved amount separately from the planned
        # volume, whether or not political history is enabled. Observation
        # only: no reader uses this when politics is disabled (politics.finish
        # runs only when enabled, when this was already written).
        t['realized']=n
        for k,q in distribute(n,weights).items():
            a[k]['available']-=q;a[k]['exports']+=q;b[k]['available']+=q;b[k]['imports']+=q
    if negotiated:w['season_trade_flows'].extend(deliveries)
    # Trade split (observation only): planned volume vs actually-moved amount,
    # aggregated per region alongside the per-flow 'realized' written above.
    trade={}
    for t in w.get('season_trade_flows',[]):
        moved=t.get('realized',t['volume'])
        for region,field in ((t['origin'],'out'),(t['destination'],'in')):
            agg=trade.setdefault(region,dict(_ZERO_TRADE))
            agg['volume_'+field]+=t['volume'];agg['realized_'+field]+=moved
    # Realized-trade price correction (review package 3 #11):
    # society.clear formed this period's price from the planned
    # trade volumes. Where the actually-moved amount differs, put
    # the balance back to the pre-trade basis, apply only the
    # realized net flow, and recompute sales/price from the price
    # the original blend started from. The market-history snapshot
    # taken by society.clear is corrected the same way, so the
    # recorded price is the realized one.
    for region,m in markets.items():
        agg=trade.get(region)
        snap=None
        if w.get('market_history'):
            snap=w['market_history'][-1].get(region)
        if agg and 'balance_pre_trade' in m:
            planned_net=agg['volume_out']-agg['volume_in']
            realized_net=agg['realized_out']-agg['realized_in']
            if planned_net!=realized_net:
                corrected=m['balance_pre_trade']-agg['realized_out']+agg['realized_in']
                # Re-run the price formation exactly once, from the
                # pre-trade starting point recorded by society.clear
                # (price, industry prices and basket all restored
                # first, since sectors.update is not idempotent).
                for row_k,row in m['industries'].items():
                    if row_k in m.get('sector_prices_pre_trade',{}):
                        row['price']=m['sector_prices_pre_trade'][row_k]
                if 'basket_pre_trade' in m:m['basket']=m['basket_pre_trade']
                m['balance']=corrected
                m['price']=m.get('price_pre_trade',m['price'])
                society.apply_price(w,region,m)
                m['trade_planned_net']=planned_net
                m['trade_realized_net']=realized_net
                if snap is not None:
                    snap['balance']=corrected
                    snap['sales']=m['sales']
                    snap['price']=m['price']
                    snap['basket']=m['basket']
                    snap['industries']=copy.deepcopy(m['industries'])
                    snap['trade_planned_net']=planned_net
                    snap['trade_realized_net']=realized_net
        # The pre-trade sector state is transient to this finish()
        # pass; drop it from the live market and the snapshot.
        m.pop('sector_prices_pre_trade',None)
        m.pop('basket_pre_trade',None)
        if snap is not None:
            snap.pop('sector_prices_pre_trade',None)
            snap.pop('basket_pre_trade',None)
    need_totals=w.get('regional_need',{})
    for region,goods in rows.items():
        m=markets[region];spent=m.get('household_spent',0)
        other_spent=max(0,m['spent']-spent)
        for k,row in goods.items():
            unit_price=max(.01,m['price']*m['industries'][k]['price'])
            request=round(spent*sectors.WEIGHTS[k]/unit_price)
            other_request=round(other_spent*sectors.WEIGHTS[k]/unit_price)
            actual=min(row['available'],request);row['consumed']=actual;row['unmet']=request-actual
            # Three separate measures, additions only (existing keys keep their
            # meaning): need N (persons' current-period due from engine.begin,
            # decomposed with the same WEIGHTS/unit_price as the affordable
            # amount), affordable D (= request), consumed C (= actual).
            row['need']=round(need_totals.get(region,0)*sectors.WEIGHTS[k]/unit_price)
            row['affordable']=request
            # Additions only (see module docstring): the affordability
            # gap and the total need shortfall, kept apart from 'unmet',
            # and the paid-but-undelivered value recorded as a claim.
            row['unmet_affordability']=max(0,row['need']-request)
            row['unmet_total']=max(0,row['need']-actual)
            row['shortfall_cents']=round(row['unmet']*unit_price)
            remainder=row['available']-actual
            row['other_use']=min(remainder,other_request);remainder-=row['other_use']
            row['closing']=round(remainder*RETENTION[k]);row['loss']=remainder-row['closing']
            assert row['opening']+row['production']+row['imports']==row['exports']+row['consumed']+row['other_use']+row['loss']+row['closing']
        state[region]={k:v['closing'] for k,v in goods.items()}
        if w.get('market_history'):w['market_history'][-1][region]['real_flows']=goods
        agg=trade.get(region,_ZERO_TRADE)
        api.log(w,'regional_real_economy',region=region,consumed=sum(x['consumed'] for x in goods.values()),unmet=sum(x['unmet'] for x in goods.values()),
            need=sum(x['need'] for x in goods.values()),affordable=sum(x['affordable'] for x in goods.values()),
            unmet_affordability=sum(x['unmet_affordability'] for x in goods.values()),unmet_total=sum(x['unmet_total'] for x in goods.values()),
            unsettled_cents=sum(x['shortfall_cents'] for x in goods.values()),
            trade_volume_out=agg['volume_out'],trade_realized_out=agg['realized_out'],trade_volume_in=agg['volume_in'],trade_realized_in=agg['realized_in'])
    for k in sectors.WEIGHTS:
        assert sum(g[k]['imports'] for g in rows.values())==sum(g[k]['exports'] for g in rows.values())
    return rows
