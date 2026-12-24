"""Short-horizon ordinary-world rollouts as mineable joint-history resources.

The model commits the *realized* ordinary-world transaction, not the mined
(erased) branch. Long seasonal experiments are not past/future physical cards.
"""
import money_units
from fractions import Fraction as F
from dataclasses import replace
from physics.engine import Branch,Source,Record,Target,Condition,parent_order
import reforms as rf
import sf_mode
def candidates(w,api,site,excluded=()):
    # Deterministic bounded screening, only local public/known contacts.
    members=w['site_members'].get(site,[])
    for k in members:
        a=w['actors'][k]
        if k in excluded or not api.live(a) or a['hours']<2:continue
        for oid in a['known_objects'][-24:]:
            o=w['objects'][oid]
            if o['owner']!=k or o['units']<1 or o['price']<=0:continue
            for j in w['neighbors'].get(k,[])[:32]:
                b=w['actors'][j]
                if j not in excluded and j!=k and b['location']==site and api.live(b) and b['hours']>=2 and rf.willingness(w,j,o)>=o['price']:
                    yield k,j,oid
                    break
def rollouts(w,seller,buyer,oid,api,n=64):
    a=w['actors'][buyer];trust=w['ties'].get(buyer+':'+seller,{}).get('trust',.35)
    prob=api.clamp(.18+.42*a['preferences'].get('trade',.5)+.32*trust)
    # Simulated same contemplated exchange with different ordinary decision draws.
    r=api.rng(w,f'future-rollout:{w["period"]}:{seller}:{buyer}:{oid}')
    outcomes=[r.random()<prob for _ in range(n)]
    yes=sum(outcomes)
    return {'成立':yes,'見送り':n-yes}
def run(w,p,api,spend=None,budget=None,funding_account=None):
    if not sf_mode.enabled(w):return p
    if p is None:return p
    import mining_lab as ml
    lab=w.get('mining_lab',{});owner='09';a=w['actors'][owner]
    if not api.live(a) or not lab:return p
    devices=[d for d in p.devices.values() if d.owner==owner and d.id not in p.needs_repair and p.down_until.get(d.id,0)<=p.now and lab['maintained'].get(d.id)==w['period']//4]
    if not devices:return p
    d=devices[0];k=next((x for x in d.operators if api.live(w['actors'][x]) and w['actors'][x]['location']==a['location'] and w['actors'][x]['hours']>=12),None)
    if not k:return p
    used={(x['seller'],x['buyer'],x['object']) for x in w.get('future_resource_history',[])[-20:] if x['period']==w['period']+1}
    pair=next((x for x in candidates(w,api,a['location'],(owner,k)) if x not in used),None)
    if not pair:
        # Ordinary optional paid assistance when no stocked object is affordable.
        for seller in w['site_members'].get(a['location'],[]):
            person=w['actors'][seller]
            if seller in (owner,k) or person['type']!='person' or person['hours']<2 or not api.live(person):continue
            buyer=next((j for j in w['neighbors'].get(seller,[]) if j not in (seller,owner,k) and api.live(w['actors'][j]) and w['actors'][j]['location']==a['location'] and w['actors'][j]['hours']>=2 and not w['actors'][j]['arrears'] and api.amount(w,j)>money_units.expense_reserve_cents(w['actors'][j]['finances']['annual_expenses'])+100),None)
            if buyer and (seller,buyer,None) not in used:
                pair=(seller,buyer,None);break
    if not pair:return p
    seller,buyer,oid=pair;counts=rollouts(w,seller,buyer,oid or 'service',api)
    if not all(counts.values()):return p
    w.setdefault('future_resource_history',[])
    serial=len(w['future_resource_history'])+1;early=bool(w.get('early_mining_version'));lead=max(2,d.horizon-1) if early else 24
    t=Target(p.now+lead,a['location'],f'ORDINARY-TRADE:{w["period"]}:{serial}')
    fee,h=(d.fee+2,2) if early else ml.quote(d,lab['tech'],lead,3)
    reserve=a.get('due',0)+a['arrears']+money_units.expense_reserve_cents(a['finances']['annual_expenses'],money_units.MINING_RESERVE_FRACTION)
    if (api.amount(w,funding_account)<fee*100 if funding_account else api.amount(w,owner)-fee*100<reserve) or (budget is not None and budget<fee*100) or h+2>w['actors'][k]['hours'] or (d.hours if early else h)>=lead:return p
    ranks=parent_order(p.active)
    def children(parent):
        rows=[]
        for label,n in counts.items():
            sid=f'ORDS:{serial}:{label}';text=('1' if label=='成立' else '0') if early else label+'・受領記録'
            rows.append(Branch(f'ORDB:{serial}:{label}:{ranks[parent.id]}',F(n,sum(counts.values())),{**parent.records,t:Record(text,sid)},{**parent.sources,sid:Source(sid,'experience',t.hour,text)}))
        return rows
    p.transition({b:children(p._branches[b]) for b in sorted(p.active)},reason='ordinary local transaction decision rollouts, no new innovation')
    ml.configure(p,replace(d,fee=fee,hours=d.hours if early else h),'short horizon ordinary trade record')
    p.cash[owner]=api.amount(w,funding_account or owner)//100
    rec=p.observe(d.id,k,owner,Condition(t,1 if early else 2))
    if rec.cost:
        if spend:
            if not spend(rec.cost*100,'ordinary_future'):raise AssertionError('ordinary_future spend failed')
        else:
            if not api.pay(w,owner,api.BG,rec.cost*100,'生活分岐の採掘'):raise AssertionError('ordinary_future payment failed')
            lab['spent']['ordinary_future']=lab['spent'].get('ordinary_future',0)+rec.cost*100
        w['actors'][k]['hours']-=h
        w['physics_meta']['trials']+=1;w['device']['new_experiment_attempts']=w['physics_meta']['trials']
    p.advance(t.hour);actual=p._actual[t].text
    # The reserved transaction is executed only from the surviving realized branch.
    settled=False
    if (actual=='1' if early else actual.startswith('成立')):
        settled=api.sell(w,seller,buyer,api.rng(w,f'future-settlement:{serial}'),only=[oid]) if oid else api.pay(w,buyer,seller,100,'短期の依頼作業')
        if not settled:raise RuntimeError('realized trade failed its reserved feasibility contract')
    w['actors'][seller]['hours']-=2;w['actors'][buyer]['hours']-=2
    if rec.original_id:
        w['physics_meta']['originals']+=1
        w['device']['new_original_records'].append(dict(id=rec.original_id,period=w['period']+1,value=rec.text,realized=actual,owner=owner))
        w['device']['new_removed_classes'].append(dict(target=t.medium,value=rec.text))
        w['actors'][k]['knowledge'].append(f'{rec.original_id} 取引記録の採掘: {rec.text}')
    row=dict(period=w['period']+1,device=d.id,actor=k,seller=seller,buyer=buyer,object=oid,service=oid is None,target=t.medium,horizon_hours=lead/p.ticks_per_hour,horizon_seconds=lead*3600/p.ticks_per_hour,rollouts=counts,observed=rec.text,original=rec.original_id,actual=actual,settled=settled,cost=rec.cost,status=rec.status)
    w['future_resource_history'].append(row)
    if early and rec.cost:lab['trials'].append(dict(period=w['period']+1,actor=k,device=d.id,protocol='ordinary_decision_mark',family='ordinary',target=t.medium,lead_seconds=lead,chars=1,hours=h,status=rec.status,observed=rec.text,realized=actual,original=rec.original_id,cost=rec.cost))
    api.log(w,'mining_ordinary_future',**{key:val for key,val in row.items() if key!='period'})
    return p
