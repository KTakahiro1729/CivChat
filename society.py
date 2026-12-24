"""Regional accounts in base-price cents, and transferable production methods."""
import money_units
import appellations
import sectors
import political_history as politics
import diplomacy
import copy
import econ_base
import axiom_records

def region(w,site):
    s=w['sites'][site]
    return s['region'] if isinstance(s,dict) else s

def start(w,living):
    if 'markets' not in w:
        w.update(markets={},methods={},licenses=[],market_history=[],guilds={})
        for k in living:
            a=w['actors'][k]
            r=region(w,a['location'])
            m=w['markets'].setdefault(r,dict(capacity=0,expenses=0,price=1.,sales=1.,
                population=w['regions'][r]['population'],base=w['regions'][r]['cost_index']))
            if k in ("11","12","13"):continue
            m['capacity']+=round(money_units.quarterly_cents(a['finances']['annual_receipts']))
            m['expenses']+=round(money_units.quarterly_cents(a['finances']['annual_expenses']))
    for m in w['markets'].values():
        m.update(output=0,spent=0,earnings=0,exports=0,imports=0,capacity=0,expenses=0,household_spent=0)
    for k in living:
        a=w['actors'][k]
        r=region(w,a['location'])
        if r not in w['markets']:
            reg=w['regions'][r]
            w['markets'][r]=dict(capacity=0,
                expenses=0,price=1.,sales=1.,
                population=reg['population'],base=reg['cost_index'],output=0,spent=0,earnings=0,exports=0,imports=0)
        a['market']=r
        if k not in ('11','12','13'):
            w['markets'][r]['capacity']+=round(money_units.quarterly_cents(a['finances']['annual_receipts']))
            w['markets'][r]['expenses']+=round(money_units.quarterly_cents(a['finances']['annual_expenses']))
    sectors.begin(w,living)

def income(w,a,base):
    m=w['markets'][a['market']]
    industry=a['industry']
    row=m['industries'][industry]
    method=w['methods'].get(a.get('method'),{})
    efficiency=method.get('saving',0)
    burden=sectors.costs(m,industry)
    if burden>0:burden*=.8**efficiency
    volume=round(base*(1+.035*method.get('output',0)+.015*efficiency))
    if 'law_id' in w:
        # Q6 (b): per-actor actual production of this period, rotated
        # into q6_prod_prev by engine.begin; the distribution basis
        # for internal-market living-cost payments. Recorded only in
        # law-identification worlds.
        cur=w.setdefault('q6_prod_current',{});cur[a['id']]=cur.get(a['id'],0)+volume
    row['output']+=volume
    m['output']+=volume
    revenue=round(volume*m['sales']*m['price']*max(.25,row['price']-burden))
    m['earnings']+=revenue
    return revenue

def price_sales(m,balance):
    """(sales, price) implied by a balance, before any side effects.

    The price blends from the market's current price, so a caller
    recomputing from a different balance must first restore the
    price the blend started from (see 'price_pre_trade')."""
    excess=balance/max(m['capacity'],1)
    sales=round(max(.5,1-max(0,balance)/max(1,m['output'])),6)
    price=round(max(.65,min(1.65,.8*m['price']+.2-.18*excess)),6)
    return sales,price

def apply_price(w,r,m):
    m['sales'],m['price']=price_sales(m,m['balance'])
    sectors.update(w,r,m)
    reg=w['regions'][r]
    reg['cost_index']=round(m['base']*m['price']*m['basket'],3)
    reg['price_change_from_initial']=round(100*(m['price']*m['basket']-1),3)

def clear(w,log):
    markets=w['markets']
    for r,m in markets.items():
        population=w['regions'][r]['population']/m['population']
        consumption=m['spent']/m['price']/m.get('basket',1)/max(1,m['expenses'])
        m['demand']=round(m['capacity']*(.8*population+.2*min(2,consumption)))
        m['balance']=m['output']-m['demand']
        # Pre-trade basis of this period's price formation. The trade
        # flows below are planned volumes: they move the balance (and
        # provisionally the price) before any stock has moved, and
        # real_economy.clear later corrects balance/price/sales to
        # the realized volumes using these two recorded values
        # (review package 3 #11: planned volume must not settle into
        # the price uncorrected).
        m['balance_pre_trade']=m['balance']
        m['price_pre_trade']=m['price']
    w['season_trade_flows']=[]
    for t in politics.routes(w):
        x,y=[region(w,t[i]) for i in ('a','b')]
        if x==y or x not in markets or y not in markets:continue
        if markets[x]['balance']<0:x,y=y,x
        a,b=markets[x],markets[y]
        size=int(min(a['balance'],-b['balance'],.12*min(a['capacity'],b['capacity'])*t.get('capacity_factor',1.)*diplomacy.factor(w,x,y))/(1+t['days']/10))
        if size<=0:continue
        a['exports']+=size;b['imports']+=size
        a['balance']-=size;b['balance']+=size
        w['season_trade_flows'].append(dict(origin=x,destination=y,volume=size))
        log(w,'regional_trade',origin=x,destination=y,volume=size)
    snap={}
    for r,m in markets.items():
        # Transient pre-update sector state, recorded so that
        # real_economy.clear can re-run apply_price exactly once
        # from the same starting point when it corrects the price
        # to realized trade volumes (sectors.update blends industry
        # prices from their current values, so it is not idempotent).
        # real_economy.clear removes these keys again in the same
        # finish() pass.
        m['sector_prices_pre_trade']={k:row['price'] for k,row in m['industries'].items()}
        m['basket_pre_trade']=m.get('basket',1)
        apply_price(w,r,m)
        snap[r]=copy.deepcopy(m)
    w['market_history'].append(snap)

def level(w,a):
    return w['methods'][a['method']]['level'] if a.get('method') else 0

def study(w,k,oid,log):
    a=w['actors'][k];o=w['objects'][oid]
    if 'experiment' in o and oid not in a.setdefault('evidence',[]):
        a['evidence'].append(oid)
        # Independent trial records, never a physically impossible match.
        trials={w['objects'][i]['experiment'].get('trial',i) for i in a['evidence']}
        a['research_focus']='apply' if len(trials)>=2 else 'replicate'
        log(w,'evidence_read',actor=k,object=oid,focus=a['research_focus'])

def research(w,k,oid,log):
    a=w['actors'][k]
    a['studies']=a.get('studies',0)+1
    n=level(w,a)
    if a['studies']<2+n or a['skills']['research']<.35:return
    # A colliding method id is not a failed study: the accumulated
    # studies are consumed only when a method is actually formed
    # (large-review pointer 62).
    if oid in w['methods']:return
    a['studies']=0
    parent=w['methods'].get(a.get('method'),{})
    burden=sectors.costs(w['markets'][a['market']],a['industry'])
    saving=burden>.025 or (burden>0 and a['preferences'].get('save',0)>.65)
    w['methods'][oid]=dict(branch='saving' if saving else 'output',
        output=parent.get('output',0)+int(not saving),saving=parent.get('saving',0)+int(saving),parent=a.get('method'),level=n+1,holder=k,creator=k)
    appellations.record_formation(w,'method',oid,dict(creator=k,holder=k,parent=a.get('method'),branch=w['methods'][oid]['branch'],level=n+1,formed=w['period']+1))
    a.setdefault('rights',[]).append(oid)
    a['method']=oid
    log(w,'invention',actor=k,object=oid,level=n+1,branch=w['methods'][oid]['branch'],parent=w['methods'][oid]['parent'])

def bargain(w,k,j,r,pay,log):
    a,b=w['actors'][k],w['actors'][j]
    if not (a.get('rights') or b.get('rights')):return
    offers=[]
    for seller,buyer in ((k,j),(j,k)):
        owner=w['actors'][seller];user=w['actors'][buyer]
        if w['ties'].get(seller+':'+buyer,{}).get('trust',0)<.4 or user['hours']<4:continue
        burden=sectors.costs(w['markets'][user['market']],user['industry'])
        def value(tech):
            return (1+.035*tech.get('output',0)+.015*tech.get('saving',0))*(1-max(0,burden)*.8**tech.get('saving',0))
        for oid in owner.get('rights',[]):
            method=w['methods'][oid]
            if method['holder']!=seller or method['level']<=level(w,user):continue
            guild=w['guilds'].get(oid,dict(members=[seller],fee=100))
            fee=guild['fee']
            gain=(value(method)-value(w['methods'].get(user.get('method'),{})))*money_units.quarterly_cents(user['finances']['annual_receipts'])
            if gain>=fee and w['money'][buyer]>=fee and buyer not in guild['members']:
                offers.append((gain-fee,oid,seller,buyer,fee))
    if not offers:return
    _,oid,k,j,fee=max(offers)
    b=w['actors'][j]
    guild=w['guilds'].setdefault(oid,dict(members=[k],fee=100))
    if not pay(w,j,k,fee,'技術利用許諾'):return
    b['hours']-=4
    b['method']=oid
    if oid not in b['known_objects']:b['known_objects'].append(oid)
    w['licenses'].append(dict(period=w['period']+1,holder=k,user=j,method=oid,fee=fee))
    guild['members'].append(j)
    log(w,'license',actor=k,peer=j,object=oid,cents=fee)
    if len(guild['members'])==3:
        votes=[w['actors'][u]['preferences'].get('social',.5)>.5 for u in guild['members']]
        guild['fee']=50 if sum(votes)>=2 else 150
        log(w,'fee_vote',actor=k,object=oid,electorate=guild['members'][:],votes=votes,fee=guild['fee'])

def inherit(w,k,pay,log,live):
    a=w['actors'][k]
    candidates=[j for j in w['neighbors'].get(k,[]) if live(w['actors'][j]) and w['actors'][j]['type']=='person']
    for guild in w['guilds'].values():
        if k in guild['members']:guild['members'].remove(k)
    children=[i for i,c in w.get('children',{}).items() if k in c['parents'] and not c.get('adult')]
    if children:
        portion=w['money'][k]//(len(children)+1)
        for child in children:
            if pay(w,k,child,portion,'未成年相続信託'):
                log(w,'child_bequest',actor=k,child=child,cents=portion)
    if not candidates:
        for oid in a.pop('rights',[]):
            if w['methods'][oid]['holder']==k:w['methods'][oid]['holder']=None
        for oid in a['known_objects']:
            if w['objects'][oid]['owner']==k:
                if w['objects'][oid]['units']:
                    axiom_records.record_holding(
                        w,oid,'owner_stock',k,
                        -w['objects'][oid]['units'],'other')
                    axiom_records.record_holding(
                        w,oid,'owner_stock','BACKGROUND',
                        w['objects'][oid]['units'],'other')
                w['objects'][oid]['owner']='BACKGROUND'
        stock=w.setdefault('background_inventory',{})
        for oid,n in a.pop('inventory',{}).items():
            stock[oid]=stock.get(oid,0)+n
            axiom_records.record_holding(
                w,oid,'inventory',k,-n,'other')
        pay(w,k,'BACKGROUND',w['money'][k],'遺産の背景世帯移管')
        return
    def rank(j):
        import bereavement
        return (bereavement.depth(w,k,j),j)
    j=max(candidates,key=rank);b=w['actors'][j]
    cash=w['money'][k];pay(w,k,j,cash,'遺産相続')
    for oid in a['known_objects']:
        if w['objects'][oid]['owner']==k:
            if w['objects'][oid]['units']:
                axiom_records.record_holding(
                    w,oid,'owner_stock',k,
                    -w['objects'][oid]['units'],'other')
                axiom_records.record_holding(
                    w,oid,'owner_stock',j,
                    w['objects'][oid]['units'],'other')
            w['objects'][oid]['owner']=j
            if oid not in b['known_objects']:b['known_objects'].append(oid)
    for oid,n in list(a.get('inventory',{}).items()):
        if n:
            moved=econ_base.transfer_inventory(w,k,j,oid,n);assert moved
        if oid not in b['known_objects']:b['known_objects'].append(oid)
    a.pop('inventory',None)
    for oid in a.pop('rights',[]):
        if w['methods'][oid]['holder']!=k:continue
        w['methods'][oid]['holder']=j
        b.setdefault('rights',[]).append(oid)
        if oid in w['guilds']:
            g=w['guilds'][oid]
            g['members']=list(dict.fromkeys([j]+g['members']))
    if level(w,a)>level(w,b):b['method']=a['method']
    for ext in a['known_extensions']:
        if ext not in b['known_extensions']:b['known_extensions'].append(ext)
    log(w,'inherit',actor=k,peer=j,cents=cash,relation=w['ties'][k+':'+j]['kind'])
