"""Experimental authoritative quarterly provisioning, independent of named actors.

Units are commodity-specific provision units, never cents. The parameters are a
scenario, not calibrated estimates. No money, prices, or household identities.

Reading notes (fixed 2026-12-20, large-review package 3 #19/#20):
- Units: this ledger and real_economy.py use different units -- provision
  units here, base-price-equivalent cents there -- and both can run in the
  same period. Their production/consumption figures must never be added
  together or compared as if they were one ledger.
- Labour ceiling on investment: baseline() caps output at
  min(capacity, initial_capacity * labour * 2 / initial_labour). Capacity
  bought with goods investment (20 goods units = +1 food capacity) raises
  production only up to that labour ceiling; capacity beyond it produces
  nothing while labour is unchanged. Do not read a capacity increase as a
  realised production increase (or as technical progress) without checking
  it against the labour ceiling.
- Zero initial capacity: where a region's initial capacity for a
  commodity is zero, baseline() uses the current capacity as the
  labour-scaling base, so equipment investment can start production
  there (large-review pointer 185).
"""
from collections import deque
from copy import deepcopy

FIELD='material_economy'
VERSION=1
COMMODITIES=('food','fuel','goods')
NEED={'food':100,'fuel':20,'goods':25}
RETAIN={'food':8000,'fuel':9500,'goods':9800}
# Explicit hypothetical specialization; neutral 110% for unknown regions.
PROFILE={
    'リュセ':(7500,7000,14000),'ネルヴァ':(9500,15000,12000),
    'オルシア':(13500,9500,11500),'西海諸国':(9000,8500,12000),
    '北境諸邦':(11500,12500,9000),'南湾沿岸諸国':(12000,8500,10000),
    '東方その他':(11500,10000,10500),
}
UNIT='commodity_provision_v1'


def enabled(w):return FIELD in w


def _region(w,site):
    x=w['sites'][site]
    return x['region'] if isinstance(x,dict) else x


def configure(w,scenario=None):
    import demographic_cohorts as dem
    if enabled(w) or not dem.enabled(w) or w['phase']!='ready' or w['period']%4:
        raise ValueError('material economy requires a new independent annual-boundary cohort configuration')
    scenario={} if scenario is None else scenario
    if not isinstance(scenario,dict) or set(scenario)-{'production_bps','shocks','closures'}:
        raise ValueError('invalid material scenario')
    regions={};profiles=scenario.get('production_bps',{})
    if not isinstance(profiles,dict) or set(profiles)-set(w['regions']):raise ValueError('invalid regional production profile')
    for r,x in sorted(w[dem.FIELD]['regions'].items()):
        n=sum(x['ages']);labor=sum(x['ages'][18:65])
        profile=profiles.get(r,dict(zip(COMMODITIES,PROFILE.get(r,(11000,)*3))))
        if not isinstance(profile,dict) or set(profile)!=set(COMMODITIES) or any(type(v) is not int or not 0<=v<=30000 for v in profile.values()):
            raise ValueError('production profile must be 0..30000 basis points per commodity')
        cap={k:n*NEED[k]*profile[k]//10000 for k in COMMODITIES}
        regions[r]=dict(initial_population=n,initial_labor=labor,initial_capacity=cap,
            capacity=cap.copy(),stock={k:n*NEED[k]//4 for k in COMMODITIES})
    routes={}
    for t in w['routes']:
        a,b=sorted((_region(w,t['a']),_region(w,t['b'])))
        if a==b:continue
        # Fixed starting direct freight capacity, separately for each commodity.
        distance=max(1,round(10+t['days']))
        size=min(regions[a]['initial_population'],regions[b]['initial_population'])
        caps={k:size*NEED[k]*2//distance for k in COMMODITIES}
        key=(a,b)
        # Separate routes between the same pair of regions are
        # separate freight capacity: their caps add up instead of
        # collapsing to the largest one (large-review pointer 189;
        # user decision 2026-12-21: sum the capacities).
        routes[key]={k:routes.get(key,{}).get(k,0)+caps[k] for k in COMMODITIES}
    route_rows=[dict(regions=list(pair),capacity=caps) for pair,caps in sorted(routes.items())]
    shocks=[];closures=[]
    for rows,dest,keys in (
        (scenario.get('shocks',[]),shocks,{'region','commodity','start_period','end_period','bps'}),
        (scenario.get('closures',[]),closures,{'regions','start_period','end_period'})):
        if not isinstance(rows,list) or len(rows)>256:raise ValueError('invalid material interventions')
        for x in rows:
            if not isinstance(x,dict) or set(x)!=keys or type(x['start_period']) is not int or type(x['end_period']) is not int or not w['period']<x['start_period']<=x['end_period']:
                raise ValueError('invalid material intervention interval')
            x=deepcopy(x)
            if dest is shocks:
                if x['region'] not in regions or x['commodity'] not in COMMODITIES or type(x['bps']) is not int or not 0<=x['bps']<=20000:
                    raise ValueError('invalid production shock')
            else:
                if not isinstance(x['regions'],list) or len(x['regions'])!=2 or any(not isinstance(r,str) for r in x['regions']):raise ValueError('invalid freight corridor')
                x['regions']=sorted(x['regions'])
                if tuple(x['regions']) not in routes:raise ValueError('unknown freight corridor')
            dest.append(x)
        dest.sort(key=lambda x:(str(x.get('region',x.get('regions'))),x.get('commodity',''),x['start_period'],x['end_period']))
        for a,b in zip(dest,dest[1:]):
            if (a.get('region'),a.get('commodity'),a.get('regions'))==(b.get('region'),b.get('commodity'),b.get('regions')) and b['start_period']<=a['end_period']:
                raise ValueError('overlapping material interventions')
    w[FIELD]=dict(version=VERSION,origin=w['period'],regions=regions,routes=route_rows,shocks=shocks,closures=closures,quarters=[])


def route_open(s,pair,p):
    return not any(x['regions']==pair and x['start_period']<=p<=x['end_period'] for x in s['closures'])


def match(s,commodity,period,surplus,deficit):
    """Integral maximum direct freight flow; deterministic ordering breaks ties.

    No transshipment, no currency, no diversion from domestic current demand.
    Residual edges are mathematical reallocations, never recorded shipments.
    """
    source=('',0);sink=('',1);adj={};res={};original={}
    def add(a,b,n):
        if n<=0:return
        adj.setdefault(a,[]).append(b);adj.setdefault(b,[]).append(a)
        res[a,b]=n;res[b,a]=0
    for r in sorted(surplus):
        add(source,(r,0),surplus[r]);add((r,1),sink,deficit[r])
    for t in s['routes']:
        a,b=t['regions']
        if not route_open(s,t['regions'],period):continue
        for x,y in ((a,b),(b,a)):
            if surplus[x] and deficit[y]:
                n=min(surplus[x],deficit[y],t['capacity'][commodity])
                if n:add((x,0),(y,1),n);original[x,y]=n
    for v in adj:adj[v].sort()
    while True:
        parents={source:None};q=deque([source])
        while q and sink not in parents:
            a=q.popleft()
            for b in adj.get(a,[]):
                if b not in parents and res[a,b]>0:parents[b]=a;q.append(b)
        if sink not in parents:break
        b=sink;path=[]
        while b!=source:
            a=parents[b];path.append((a,b));b=a
        n=min(res[a,b] for a,b in path)
        for a,b in path:res[a,b]-=n;res[b,a]+=n
    return [dict(origin=a,destination=b,commodity=commodity,units=n-res[(a,0),(b,1)])
            for (a,b),n in sorted(original.items()) if n>res[(a,0),(b,1)]]


def baseline(s,r,capacity,labor,p):
    state=s['regions'][r]
    # A commodity whose initial capacity is zero uses the current
    # capacity as the labour-scaling base: with the initial value as
    # the base, production there would stay zero for ever, however
    # much equipment investment added (large-review pointer 185).
    # Commodities with a positive initial capacity are unchanged.
    output={k:min(capacity[k],(state['initial_capacity'][k] or capacity[k])*labor*2//max(1,state['initial_labor'])) for k in COMMODITIES}
    for x in s['shocks']:
        if x['region']==r and x['start_period']<=p<=x['end_period']:
            k=x['commodity'];output[k]=output[k]*x['bps']//10000
    return output


def advance(w,api=None):
    import demographic_cohorts as dem
    import opaque_dynamics as opaque
    import causal_opportunities as causal
    s=w[FIELD];p=w['period']+1
    if p!=s['origin']+len(s['quarters'])+1:raise ValueError('material quarter out of sync')
    if causal.enabled(w) and api is None:raise ValueError('opaque effects require event API')
    regions={}
    for r,state in s['regions'].items():
        ages=w[dem.FIELD]['regions'][r]['ages'];n=sum(ages);labor=sum(ages[18:65])
        # Production infrastructure caps with an explicit twofold labor-productivity ceiling.
        base=baseline(s,r,state['capacity'],labor,p)
        continuing=opaque.apply(w,api,r,base) if opaque.enabled(w) else base
        production=causal.apply(w,api,r,continuing) if causal.enabled(w) else continuing
        regions[r]=dict(population=n,labor=labor,commodities={k:dict(opening=state['stock'][k],
            capacity=state['capacity'][k],baseline=base[k],production=production[k],demand=n*NEED[k],
            imports=0,exports=0) for k in COMMODITIES})
    trades=[]
    for k in COMMODITIES:
        rows={r:x['commodities'][k] for r,x in regions.items()}
        surplus={r:max(0,x['opening']+x['production']-x['demand']) for r,x in rows.items()}
        deficit={r:max(0,x['demand']-x['opening']-x['production']) for r,x in rows.items()}
        shipments=match(s,k,p,surplus,deficit);trades.extend(shipments)
        for x in shipments:
            rows[x['origin']]['exports']+=x['units'];rows[x['destination']]['imports']+=x['units']
        for r,x in rows.items():
            supply=x['opening']+x['production']+x['imports']-x['exports']
            consumed=min(supply,x['demand'])
            x.update(consumed=consumed,unmet=x['demand']-consumed,investment=0,remainder=supply-consumed)
    for r,x in regions.items():
        rows=x['commodities'];state=s['regions'][r]
        # Invest at most one quarter of unused goods in additional food capacity,
        # at an explicit conversion rate of 20 goods per added quarterly food unit.
        target=x['population']*NEED['food']*115//100
        expansion=min(max(0,target-state['capacity']['food']),rows['goods']['remainder']//80)
        rows['goods']['investment']=20*expansion
        for k,row in rows.items():
            leftover=row.pop('remainder')-row['investment']
            retained=leftover*RETAIN[k]//10000
            closing=min(retained,2*state['initial_population']*NEED[k])
            row.update(loss=leftover-closing,closing=closing,
                       next_capacity=row['capacity']+(expansion if k=='food' else 0))
            state['stock'][k]=closing;state['capacity'][k]=row['next_capacity']
            if api is not None:
                api.log(w,'regional_material_balance',region=r,commodity=k,unit=UNIT,
                        **row)
    quarter=dict(period=p,regions=regions,shipments=trades)
    s['quarters'].append(quarter)
    return quarter


def annual_rows(w,period):
    s=w.get(FIELD)
    if not s or period<=s['origin']:return None
    i=period-s['origin']
    if i<4 or i%4 or i>len(s['quarters']):raise ValueError('material annual period not available')
    return s['quarters'][i-4:i]


def food_shortage_bps(w,r,period):
    rows=annual_rows(w,period)
    if rows is None:return 0
    food=[x['regions'][r]['commodities']['food'] for x in rows]
    demand=sum(x['demand'] for x in food)
    return sum(x['unmet'] for x in food)*10000//demand if demand else 0


def shortage_by_region(w,period):
    """Realized food shortage (bps) of the year just ended, or None before the ledger starts."""
    if annual_rows(w,period) is None:return None
    return {r:food_shortage_bps(w,r,period) for r in sorted(w['regions'])}


def audit(w,full=False):
    if not enabled(w):return
    s=w[FIELD];qs=s['quarters'];rs=s['regions']
    if s['version']!=VERSION or s['origin']%4 or not 0<=s['origin']<=w['period'] or len(qs)!=w['period']-s['origin'] or set(rs)!=set(w['regions']):
        raise ValueError('invalid material ledger')
    import demographic_cohorts as dem
    census=None
    if full:
        census=dem.trace_all(w,w['period']-w['period']%4)[0]
    check=range(len(qs)) if full else range(max(0,len(qs)-1),len(qs))
    for i in check:
        q=qs[i];p=s['origin']+i+1
        if q['period']!=p or set(q['regions'])!=set(rs):raise ValueError('invalid material period')
        if any(x['commodity'] not in COMMODITIES for x in q['shipments']):raise ValueError('unknown freight commodity')
        for r,x in q['regions'].items():
            if type(x['population']) is not int or type(x['labor']) is not int or not 0<=x['labor']<=x['population']:
                raise ValueError('invalid material population exposure')
            if census is not None:
                ages=census[(p-1-w[dem.FIELD]['origin'])//4][r]
                if (x['population'],x['labor'])!=(sum(ages),sum(ages[18:65])):raise ValueError('material population exposure differs')
            caps={k:x['commodities'][k]['capacity'] for k in COMMODITIES}
            if any(x['commodities'][k]['baseline']!=v for k,v in baseline(s,r,caps,x['labor'],p).items()):
                raise ValueError('material production baseline differs')
        for k in COMMODITIES:
            rows={r:x['commodities'][k] for r,x in q['regions'].items()}
            surplus={r:max(0,x['opening']+x['production']-x['demand']) for r,x in rows.items()}
            deficit={r:max(0,x['demand']-x['opening']-x['production']) for r,x in rows.items()}
            expected=match(s,k,p,surplus,deficit)
            if expected!=[x for x in q['shipments'] if x['commodity']==k]:raise ValueError('invalid freight ledger')
            for r,row in rows.items():
                state=rs[r];prev=qs[i-1]['regions'][r]['commodities'][k] if i else None
                opening=prev['closing'] if prev else state['initial_population']*NEED[k]//4
                cap=prev['next_capacity'] if prev else state['initial_capacity'][k]
                im=sum(x['units'] for x in expected if x['destination']==r)
                ex=sum(x['units'] for x in expected if x['origin']==r)
                if (any(type(v) is not int or v<0 for v in row.values()) or row['opening']!=opening or row['capacity']!=cap
                    or row['demand']!=q['regions'][r]['population']*NEED[k] or (im,ex)!=(row['imports'],row['exports'])
                    or row['demand']!=row['consumed']+row['unmet']
                    or opening+row['production']+im!=ex+row['consumed']+row['investment']+row['loss']+row['closing']):
                    raise ValueError('material conservation failure')
                supply=opening+row['production']+im-ex
                if row['consumed']!=min(supply,row['demand']):raise ValueError('material consumption mismatch')
                leftover=supply-row['consumed']-row['investment']
                if leftover<0 or row['closing']!=min(leftover*RETAIN[k]//10000,2*state['initial_population']*NEED[k]):
                    raise ValueError('material storage mismatch')
                # Opaque production can exceed infrastructure baseline by the
                # explicitly bounded continuing and fresh perturbations.
                origin=w.get('causal_opportunities',{}).get('origin')
                if origin is None or p<=origin:
                    if row['production']!=row['baseline']:raise ValueError('unexplained material production')
                elif not max(0,row['baseline']*72//100-2)<=row['production']<=row['baseline']*132//100+2:
                    raise ValueError('opaque production outside envelope')
                if i==len(qs)-1 and (state['stock'][k]!=row['closing'] or state['capacity'][k]!=row['next_capacity']):
                    raise ValueError('material closing state mismatch')
        for r,x in q['regions'].items():
            food=x['commodities']['food'];goods=x['commodities']['goods'];fuel=x['commodities']['fuel']
            remaining=goods['opening']+goods['production']+goods['imports']-goods['exports']-goods['consumed']
            expected_expansion=min(max(0,x['population']*NEED['food']*115//100-food['capacity']),remaining//80)
            if food['next_capacity']-food['capacity']!=expected_expansion or food['next_capacity']-food['capacity']!=goods['investment']//20 or goods['investment']%20 or food['investment'] or fuel['investment'] or any(x['next_capacity']!=x['capacity'] for x in (goods,fuel)):
                raise ValueError('invalid capital conversion')


def detail(w,period):
    if not enabled(w):raise ValueError('material economy not enabled')
    s=w[FIELD];i=period-s['origin']-1
    if not 0<=i<len(s['quarters']):raise ValueError('material quarter not recorded')
    return deepcopy(s['quarters'][i])|{'unit':UNIT,'provenance':'authoritative_material_economy'}
