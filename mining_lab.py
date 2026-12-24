"""Local controlled mining research programme. No changes to the eight laws."""
import money_units
from dataclasses import replace, asdict
from copy import deepcopy
from fractions import Fraction as F
from math import ceil,isfinite
from collections import Counter
import json
import sf_mode
from pathlib import Path
AXES=json.loads(Path(__file__).with_name("technology_axes.json").read_text())
from physics.engine import Branch,Source,Record,Target,Condition,Device,parent_order

# Plausible experimental engineering assumptions, not facts of the setting.
# Each future measurement is from a newly scheduled, funded workshop trial.
PROTOCOLS={
 'calibration':(8,12,8,'校正用目盛の偏差'),
 'thermal':(24,1,12,'温度負荷後の安定度'),
 'load':(48,32,16,'負荷試験後の保持精度'),
 'repeat':(60,24,18,'反復測定の一致度'),
}
def active(w):return w.get('mining_program_version') in (1,2)


def validate_protocol(w,k,op):
    if not sf_mode.enabled(w):raise ValueError("future mining disabled")
    if set(op)!={'op','family','lead','chars','repeats'} or op['family'] not in PROTOCOLS:raise ValueError('unsupported protocol')
    if any(type(op[x]) is not int for x in ('lead','chars','repeats')) or not ((2 if w.get('early_mining_version') else 12)<=op['lead'] and 1<=op['chars'] and 1<=op['repeats']<=3):raise ValueError('invalid protocol settings')
    if not w.get('civil_life_version') and (op['lead']>72 or op['chars']>40):raise ValueError('legacy protocol specification')
    # Only already authorized researchers or the owner may propose operational experiments.
    if k!='09' and k not in w.get('mining_authorized',w['device']['users']):raise ValueError('no operational authorization')
    if k!='09' and not w['actors'][k].get('evidence'):raise ValueError('no experiment experience')

def register_protocol(w,k,rid,op,log):
    validate_protocol(w,k,op)
    rows=w.setdefault('mining_protocols',{})
    if rid not in rows:
        rows[rid]={**op,'origin':k,'name':w['extensions'][rid]['name']}
        log(w,'mining_protocol_registered',actor=k,protocol=rid)

def quote(d,tech,lead,chars):
    # Reserve all result classes; price depends only on declared settings.
    # Beyond the original design distance, phase stabilization is increasingly expensive.
    distance=max(0,lead/72-1);resolution=max(0,chars/40-1)
    burden=1+distance**1.4+resolution**1.3
    fee=max(2,ceil((3+lead/12+chars/12+2*d.B)*(.84**tech['efficiency'])*burden))
    hours=max(1,ceil((1+lead/36+chars/20)*(.82**tech['efficiency'])*burden))
    return fee,hours

def configure(p,d,reason):
    previous=p.devices.get(d.id)
    if previous and previous.owner!=d.owner:raise ValueError('owner transfer not implemented')
    if not (0<d.B and isfinite(d.B) and type(d.horizon) is int and d.horizon>0 and type(d.max_chars) is int and d.max_chars>0 and d.fee>=0 and d.hours>0 and 0<=d.serious_fault<=d.pre_fault and d.pre_fault+d.reader_fault<=1):raise ValueError('invalid device')
    p.devices[d.id]=d;p._event('device_configuration',before=asdict(previous) if previous else None,after=asdict(d),reason=reason)

def settings(d,tech):
    return replace(d,B=round(.8+.20*tech['capacity'],2),horizon=max(d.horizon,round(72*1.5**tech.get('reach',0))),
        pre_fault=F(max(3,8-tech['reliability']),100),
        reader_fault=F(max(1,2-tech['reliability']//2),100),
        serious_fault=F(1,100))

def summary(w,p):
    lab=w.get('mining_lab',{})
    return dict(tech=deepcopy(lab.get('tech',{})),devices=[dict(id=d.id,owner=d.owner,operators=list(d.operators),capacity=d.B,horizon_hours=d.horizon/p.ticks_per_hour,horizon_seconds=d.horizon*3600/p.ticks_per_hour,max_chars=d.max_chars,
        benchmark_fee=d.fee if w.get('early_mining_version') else quote(d,lab['tech'],24,12)[0] if lab else d.fee,
        benchmark_hours=2 if w.get('early_mining_version') else quote(d,lab['tech'],24,12)[1] if lab else d.hours,
        pre_fault=float(d.pre_fault),reader_fault=float(d.reader_fault),needs_repair=d.id in p.needs_repair,
        maintained=lab.get('maintained',{}).get(d.id)==(w['period']-1)//4) for d in p.devices.values()] if p else [],
        expenditures=deepcopy(lab.get('spent',{})),replica_paid_cents=lab.get('replica_paid',0),
        protocol_counts=dict(Counter(r['protocol'] for r in lab.get('trials',[]))),upgrades=deepcopy(lab.get('upgrades',[])),training=deepcopy(lab.get('training',{})))

def run(w,p,*,pay,log,rng,live,make,study,api=None):
    if not sf_mode.enabled(w):return p
    if w.get('early_mining_version'):
        import early_mining
        return early_mining.run(w,p,api,study)
    if p is None:return p
    lab=w.setdefault('mining_lab',dict(tech=dict(efficiency=0,capacity=0,reliability=0),trials=[],upgrades=[],training={},maintained={},spent={},replica_paid=0,last_period=-1))
    season=w['period']
    if lab['last_period']==season:return p
    lab['last_period']=season
    owner='09';a=w['actors'][owner]
    if not live(a):return p
    tech=lab['tech'];site=a['location']
    evolved=w['period']>=48
    if evolved:
        tech.setdefault('workflow',0);tech.setdefault('inspection',0)
        lab.setdefault('lineage',{'workflow':['39:02','44:02','47:01'],'inspection':['29:02','41:02','42:02'],'public_review':['24:01','32:01','33:01','40:01']})
    def realized_idea(axis):
        ids=lab.get('lineage',{}).get(axis,[])
        return any(i['id'] in ids and i.get('state',{}).get('successes',0)>0 for i in w.get('innovations',[]))

    # Preserve working capital and upcoming ordinary costs. Research budget is an
    # explicit fraction of own receipts and investment preference, not a subsidy.
    reserve=a.get('due',0)+a.get('arrears',0)+money_units.expense_reserve_cents(a['finances']['annual_expenses'],money_units.MINING_RESERVE_FRACTION)
    budget=max(0,min(w['money'][owner]-reserve,round(money_units.quarterly_cents(a['finances']['annual_receipts'])*(.12+.15*a['preferences']['investment']))))
    def spend(n,category):
        nonlocal budget
        if n>budget or w['money'][owner]-n<reserve:return False
        if not pay(w,owner,'BACKGROUND',n,'採掘研究:'+category):return False
        budget-=n;lab['spent'][category]=lab['spent'].get(category,0)+n
        return True
    # Per-device annual maintenance; do not spend twice for the old scheduler.
    for did,d in sorted(p.devices.items()):
        if d.owner!=owner:continue
        if lab['maintained'].get(did)!=season//4 and spend(60000,'maintenance'):
            lab['maintained'][did]=season//4
            if did=='D001':w['maintenance_year']=season//4
    operators=list(dict.fromkeys(k for d in p.devices.values() if d.owner==owner for k in d.operators if live(w['actors'][k])))
    operators=[k for k in operators if w['actors'][k]['location']==site]
    # Owner may supervise its own employees who already know an experiment; no external permit is invented.
    if operators:
        trainer=max(operators,key=lambda k:w['actors'][k]['skills']['research'])
        for k,b in sorted(w['actors'].items()):
            if k in operators or not live(b) or b['type']!='person' or b['location']!=site or not b.get('evidence') or b['skills']['research']<.5:continue
            if w['ties'].get(owner+':'+k,{}).get('kind')!='employment' and w['ties'].get(k+':'+owner,{}).get('kind')!='employment':continue
            if b['hours']<24 or w['actors'][trainer]['hours']<12 or not spend(3000,'training'):break
            b['hours']-=24;w['actors'][trainer]['hours']-=12
            success=rng(w,f'lab-train:{season}:{k}').random()<.4+.5*b['skills']['research']
            lab['training'][k]=lab['training'].get(k,0)+int(success)
            log(w,'mining_training',actor=k,peer=trainer,success=success,completed=lab['training'][k])
            if lab['training'][k]>=2:
                operators.append(k)
                for did,d in sorted(p.devices.items()):
                    if d.owner==owner:configure(p,replace(d,operators=tuple(dict.fromkeys((*d.operators,k)))),'owner internal supervised qualification')
                log(w,'mining_operator_qualified',actor=k,owner=owner)
            break
    w['mining_authorized']=operators[:]
    # Each apparatus has a limited local research schedule; not a one-trial calendar gate.
    now=max(p.now+1,season*365*24//4+24)
    p.advance(now)
    if api is not None and w.get('civil_life_version'):
        import future_resources
        p=future_resources.run(w,p,api,spend=spend,budget=budget)
    season_counts=Counter()
    shared={k:min(int(48+96*w['actors'][k]['preferences']['research']),max(0,w['actors'][k]['hours']-520)) for k in operators} if evolved else None
    if evolved:lab.setdefault('labor_history',[]).append(dict(period=season+1,initial=dict(shared),used=0))

    for did,d0 in sorted(list(p.devices.items())):
        if d0.owner!=owner or lab['maintained'].get(did)!=season//4:continue
        d=settings(d0,tech)
        if evolved and tech['inspection'] and not did in p.needs_repair and operators:
            inspector=next((k for k in operators if k in d.operators and shared[k]>=4),None)
            if inspector and spend(2500,'preventive_inspection'):
                w['actors'][inspector]['hours']-=4;shared[inspector]-=4;lab['labor_history'][-1]['used']+=4
                d=replace(d,pre_fault=max(d.serious_fault,F(max(1,8-tech['reliability']-tech['inspection']),100)))
                log(w,'mining_preventive_inspection',actor=inspector,device=did)
        configure(p,d,'verified engineering parameters')
        if did in p.needs_repair:
            available=[k for k in operators if k in d.operators and w['actors'][k]['hours']>=12]
            if available and budget>=8000 and w['money'][owner]-8000>=reserve:
                k=available[0];p.cash[owner]=w['money'][owner]//100
                if p.repair(did,k,owner,w['actors'][k]['hours']):
                    paid=spend(8000,'repair')
                    if not paid:raise AssertionError('repair spend failed')
                    w['actors'][k]['hours']-=12
                    log(w,'mining_repair',actor=k,device=did)
            continue
        if p.down_until.get(did,0)>p.now:continue
        # Up to six bench sessions/device from willingness, operator time and finance.
        available=[k for k in operators if k in d.operators]
        if not available:continue
        allowance=shared if evolved else {k:min(54,int(12+48*w['actors'][k]['preferences']['research']),max(0,w['actors'][k]['hours']-440-80)) for k in available}
        previous=Counter(x['protocol'] for x in lab['trials'])
        for session in range(6):
            possible=[k for k in available if allowance[k]>=8 and w['actors'][k]['hours']>=8]
            if not possible or did in p.needs_repair:break
            pair_id='50:02'
            pair_op=w.get('mining_protocols',{}).get(pair_id)
            planned=bool(season>=52 and pair_op and did in sorted(p.devices)[:2] and session==0 and pair_op['origin'] in possible)
            k=pair_op['origin'] if planned else max(possible,key=lambda k:(allowance[k],w['actors'][k]['skills']['research'],k))
            actor=w['actors'][k]
            protocol=min(PROTOCOLS,key=lambda t:(previous[t]+season_counts[t],t))
            custom={rid:op for rid,op in w.get('mining_protocols',{}).items() if op['origin'] in (k,owner) and previous[rid]+season_counts[rid]<2 and op['lead']<=d.horizon and op['chars']<=d.max_chars}
            if planned or custom:
                protocol=pair_id if planned else min(custom,key=lambda t:(previous[t]+season_counts[t],t))
                op=pair_op if planned else custom[protocol];family=op['family'];lead,chars=op['lead'],op['chars']
                prep,label=PROTOCOLS[family][2:];repeats=op['repeats']
            else:
                family=protocol;lead,chars,prep,label=PROTOCOLS[protocol];repeats=2 if protocol=='repeat' else 1
            if season>=56 and session==1 and not planned and not custom:
                protocol='reach_probe';lead=min(d.horizon,round(60*1.5**tech.get('reach',0)));family='calibration';chars=8;prep=16;label='遠距離位相安定度';repeats=1
            material=prep
            if evolved:prep=max(6,prep-2*tech['workflow'])
            fee,h=quote(d,tech,lead,chars)
            if allowance[k]<prep+h or actor['hours']<prep+h or budget<(fee*100+material*100):break
            if not spend(material*100,'bench_material'):break
            actor['hours']-=prep;allowance[k]-=prep
            if evolved:lab['labor_history'][-1]['used']+=prep
            lab['serial']=lab.get('serial',0)+1;sidnum=lab['serial']
            target=Target(p.now+lead,site,f'LAB:{season}:{did}:{sidnum}:{protocol}')
            # Four physically distinct possible readings, with weights based on
            # known bench design and skills, rather than a uniform fictional card.
            quality=round(5*actor['skills']['research'])
            weights={'calibration':[2,3,3,2],'thermal':[3,2,2,3],'load':[4,3,2,1],'repeat':[2,2,3,3]}[family][:]
            weights[0]=max(1,weights[0]+3-quality);weights[3]+=max(0,quality-2)
            desc=[('低' if g in 'DC' else '高')+f'{g}級:{label}:測定記録' for g in 'DCBA']
            ranks=parent_order(p.active)
            def children(parent):
                return [Branch(f'LABB:{season}:{did}:{sidnum}:{i}:{ranks[parent.id]}',F(n,sum(weights)),
                    {**parent.records,target:Record(desc[i],f'LABS:{season}:{did}:{sidnum}:{i}')},
                    {**parent.sources,f'LABS:{season}:{did}:{sidnum}:{i}':Source(f'LABS:{season}:{did}:{sidnum}:{i}','experience',target.hour,desc[i])}) for i,n in enumerate(weights)]
            p.transition({b:children(p._branches[b]) for b in sorted(p.active)},reason=f'funded local bench test {protocol}; conditional independent measurement assumption')
            d=replace(d,fee=fee,hours=h);configure(p,d,'declared test distance and resolution')
            # In repeat protocol, the second observation is of precisely the same
            # future record: no reset/independent replacement of erased classes.
            receipts=[]
            for repeat in range(repeats):
                if actor['hours']<h or allowance[k]<h or budget<fee*100 or w['money'][owner]-fee*100<reserve:break
                p.cash[owner]=w['money'][owner]//100
                start_events=len(p.events)
                rec=p.observe(did,k,owner,Condition(target,chars))
                if not rec.cost:break
                if not spend(rec.cost*100,'observation'):raise AssertionError('observation spend failed')
                actor['hours']-=h;allowance[k]-=h
                w['physics_meta']['trials']+=1;w['device']['new_experiment_attempts']=w['physics_meta']['trials']
                if evolved:lab['labor_history'][-1]['used']+=h
                diagnostic={}
                if evolved:
                    for event in p.events[start_events:]:
                        if event['kind']=='observation':diagnostic.update(removed_probability=event['d'],work_over_K=event['work_over_K'])
                        if event['kind']=='preflight':diagnostic['all_classes_fit']=event['permitted']
                        if event['kind']=='attempt_no_observation':diagnostic['audit_failure_reason']=event['reason']
                receipts.append((rec,diagnostic))
                if rec.status!='observed':break
            p.advance(target.hour);actual=p._actual[target].text
            for rec,diagnostic in receipts:
                row=dict(period=season+1,actor=k,device=did,protocol=protocol,family=family,target=target.medium,lead=lead,chars=chars,hours=h,status=rec.status,original=rec.original_id,observed=rec.text,realized=actual,realized_read=Condition(target,chars).read(actual),cost=rec.cost)
                if evolved:row.update(audit_diagnostic=diagnostic,preparation_hours=prep)
                if planned:row['paired_comparison']=f'{season+1}:{pair_id}'
                lab['trials'].append(row);log(w,'mining',**{x:y for x,y in row.items() if x!='period'})
                if rec.original_id:
                    w['physics_meta']['originals']+=1
                    w['device']['new_original_records'].append(dict(id=rec.original_id,period=season+1,value=rec.text,realized=actual,owner=owner))
                    w['device']['new_removed_classes'].append(dict(target=target.medium,value=rec.text))
                    actor['knowledge'].append(f'{rec.original_id}:{protocol} 取得{rec.text}、実現{actual}')
                    a['knowledge'].append(f'{rec.original_id}:{protocol} 取得{rec.text}、実現{actual}')
                    oid=make(w,k,'research_report',f'{label} {rec.original_id} 取得{rec.text} 実現{actual}',1,200)
                    w['objects'][oid]['experiment']=dict(trial=rec.original_id,observed=rec.text,realized=actual,protocol=protocol,device=did)
                    study(w,k,oid,log)
            season_counts[protocol]+=1
    # Distinct empirical results and paid prototype work lead to engineering
    # upgrades, not annual automatic growth. Attempts can fail.
    axes=[x for x in AXES if season>=x.get('from_period',0)
          and all(tech.get(k,0)>=v for k,v in x.get('requires',{}).items())
          and (not x.get('innovation_required') or realized_idea(x['id']))]
    for node in axes:
        axis=node['id'];types=set(node['families']);cost=node['cost'];tech.setdefault(axis,0)
        recent=[x for x in lab['trials'] if x.get('family',x['protocol']) in types and x['status']=='observed' and x['period']>max([u['period'] for u in lab['upgrades'] if u['axis']==axis]+[0])]
        if node.get('min_lead'):recent=[x for x in recent if x['lead']>=node['min_lead']*1.5**tech[axis]]
        distinct={x['target']:x for x in recent}
        if tech[axis]>=node['ceiling'] or len(distinct)<3 or not operators or a['hours']<40:continue
        # Eligibility is decided before any payment or time is spent:
        # workflow/inspection upgrades need a trial from period 49 on
        # (new review B-11; this check used to run after spend(), so a
        # failed condition left a paid, unrecorded attempt).
        if axis in ('workflow','inspection') and not any(x['period']>=49 for x in distinct.values()):continue
        if not spend(cost*(1+tech[axis]),'prototype'):continue
        a['hours']-=40
        k=max(operators,key=lambda k:w['actors'][k]['skills']['research'])
        good=sum(x['realized'][0]=='高' for x in distinct.values())/len(distinct)
        ok=rng(w,f'lab-upgrade:{season}:{axis}:{tech[axis]}').random()<.25+.35*w['actors'][k]['skills']['research']+.25*good
        if ok:tech[axis]+=1
        lab['upgrades'].append(dict(period=season+1,axis=axis,level=tech[axis],success=ok,evidence=len(distinct)))
        log(w,'mining_upgrade',actor=k,owner=owner,axis=axis,level=tech[axis],success=ok,evidence=len(distinct))
    for did,d in sorted(p.devices.items()):
        if d.owner==owner:configure(p,settings(d,tech),'paid and validated prototype')
    if evolved and realized_idea('public_review'):
        # Voluntary in-person explanation of actual reports. Access is mediated by
        # real local links; no hidden observations leave the physics audit log.
        for k in operators:
            holder=w['actors'][k]
            if not holder.get('evidence') or shared[k]<4:continue
            candidates=[j for j in w['neighbors'].get(k,[]) if live(w['actors'][j]) and w['actors'][j]['location']==site and not w['actors'][j].get('evidence') and w['actors'][j]['hours']>=4 and w['ties'].get(j+':'+k,{}).get('trust',0)>=.45]
            if not candidates:continue
            j=rng(w,f'public-review:{season}:{k}').choice(candidates)
            if rng(w,f'public-interest:{season}:{j}').random()>=w['actors'][j]['preferences']['learn']:continue
            oid=holder['evidence'][-1];other=w['actors'][j]
            if oid not in other['known_objects']:other['known_objects'].append(oid)
            other['hours']-=4;holder['hours']-=4;shared[k]-=4;lab['labor_history'][-1]['used']+=4
            study(w,j,oid,log);log(w,'mining_public_review',actor=k,peer=j,object=oid)
    # Replication is a multi-season capital project, not free copying of a device.
    if len(operators)>=2 and sum(tech.values())>=2 and len({x['protocol'] for x in lab['trials'] if x['status']=='observed'})>=3 and len(p.devices)<1+sum(tech.values())//2 and (not evolved or len(p.devices)<len(operators)+1):
        n=min(600000-lab['replica_paid'],budget,150000)
        if n>0 and a['hours']>=40 and spend(n,'replica'):
            a['hours']-=40;lab['replica_paid']+=n
            log(w,'mining_replica_progress',actor=owner,paid_cents=lab['replica_paid'])
            if lab['replica_paid']==600000:
                did=f'D{len(p.devices)+1:03}'
                d=settings(Device(did,owner,tuple(operators)),tech)
                configure(p,d,'paid same-site replica, not external permit')
                lab['replica_paid']=0
                log(w,'mining_replica_complete',actor=owner,device=did)
    return p
