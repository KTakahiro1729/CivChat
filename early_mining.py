"""An independent second-resolution founding prototype; not a rewrite of old saves."""
from fractions import Fraction as F
import sf_mode
from physics.engine import Engine,Device,Branch,Target,Record,Source,Condition,parent_order
def prototype(owner='09',operators=('01','02')):
    # 5 seconds is an explicit experimental starting assumption.
    # Acquisition takes 1 second; manual setup and readout are external labour.
    return Device('D001',owner,operators,B=.8,horizon=5,max_chars=1,fee=8,hours=1,yearly_limit=300)
def example(seed=40001):
    d=prototype();t=Target(4,'リュセ市','回転試験器の目盛')
    bs=[Branch('early:'+v,F(1,2),{t:Record(v,v)},{v:Source(v,'experience',t.hour,v)}) for v in ('0','1')]
    p=Engine(bs,[d],{'09':100},seed,ticks_per_hour=3600)
    r=p.observe(d.id,'01','09',Condition(t,1));p.advance(t.hour)
    return p,r,t
if __name__=='__main__':
    p,r,t=example()
    print(dict(timebase='seconds',horizon=p.devices['D001'].horizon,acquisition=p.devices['D001'].hours,status=r.status,observed=r.text,actual=p._actual[t].text,audit=p.audit()))

def choose_axis(lab,season,budget):
    tech=lab['tech'];recent=lab['trials'][-24:]
    failed=sum(x['status']!='observed' for x in recent)/max(1,len(recent))
    demand={'reach':1.2,'resolution':1.0,'efficiency':1.0+min(1,12000/max(1,budget)),
            'capacity':1.0+failed,'reliability':1.0+2*failed}
    for row in lab.get('research_priorities',{}).items():
        if row[0] in demand:demand[row[0]]+=max(-.5,min(2,float(row[1])))
    def score(axis):
        last=max((x['period'] for x in lab['upgrades'] if x['axis']==axis),default=0)
        n=sum(x['period']>last and x['status']=='observed' for x in lab['trials'])
        need=4+2*tech[axis];cost=12000*(1+tech[axis])**2
        return demand[axis]*(min(1,n/need)+.15)*(.5+min(1,max(0,season-last)/8))/(1+tech[axis])*(1 if cost<=budget else .3)
    return max(sorted(tech),key=score)

def benchmark_chars(device,resolution,session):
    # Explicit bounded computation, not an apparatus or physical limit.
    maximum=min(device.max_chars,1+resolution,6)
    return maximum if session==0 else max(1,maximum-1)

def fund_replica(w,p,api,lab,d,operators,owner,a,budget,spend):
    """Actual paid same-site construction; called only in v5.9."""
    from dataclasses import replace
    import mining_lab as ml
    season=w['period']
    # A production bottleneck can motivate an ordinary capacity investment:
    # cost is actual segregated research funds, labour is paid from time budget.
    # The targeted project resumes until built; it cannot bypass physical limits.
    demand=(len(operators)>=4 or (len(operators)>=2 and lab['research_priorities'].get('replication',0)>.65)) and sum(x['status']=='observed' for x in lab['trials'][-24:])>=12
    if demand and len(p.devices)<max(2 if lab['research_priorities'].get('replication',0)>.65 else 1,len(operators)//3) and a['hours']>=40 and budget>180000:
        project=lab.setdefault('replica_paid',0);cost=600000
        installment=min(cost-project,150000,max(0,budget-180000))
        if installment>0 and spend(installment,'replica'):
            a['hours']-=40;lab['replica_paid']+=installment
            api.log(w,'mining_replica_progress',actor=owner,paid_cents=lab['replica_paid'],required_cents=cost)
            if lab['replica_paid']>=cost:
                did=f'D{len(p.devices)+1:03}'
                # Build a copy of the existing tested design, not a new device
                # with free performance. It still requires annual maintenance.
                ml.configure(p,replace(d,id=did,operators=tuple(lab.get('qualified',operators))),'paid seconds-scale same-site replica')
                lab['maintained'][did]=season//4;lab['replica_paid']=0
                api.log(w,'mining_replica_complete',actor=owner,device=did)

def run(w,p,api,study):
    """Bench events are scheduled inside seasonal ticks; society is not stepped per second."""
    if not sf_mode.enabled(w):return p
    from dataclasses import replace
    from math import ceil
    import mining_lab as ml
    season=w['period'];owner='09';a=w['actors'][owner];modern=bool(w.get('social_dynamics_version'))
    lab=w.setdefault('mining_lab',dict(tech=dict(reach=0,resolution=0,efficiency=0,capacity=0,reliability=0),trials=[],upgrades=[],training={},maintained={},spent={},last_period=-1,replica_paid=0))
    if lab['last_period']==season:return p
    lab['last_period']=season
    if not api.live(a):return p
    tech=lab['tech'];site=a['location'];now=(season*365*24//4+24)*3600
    import research_finance as finance,research_graph as graph
    account=finance.begin(w,api,lab);budget=api.amount(w,account)
    def spend(n,kind):
        nonlocal budget
        ok=finance.spend(w,api,lab,n,kind)
        budget=api.amount(w,account)
        return ok
    if budget<60000 and lab['maintained'].get('D001')!=season//4:
        api.log(w,'research_blocked',actor=owner,reason='maintenance funding',available=budget)
    if lab['maintained'].get('D001')!=season//4:
        if not spend(60000,'maintenance'):return p
        lab['maintained']['D001']=season//4
    qualified=lab.setdefault('qualified',['01','02'])
    operators=[k for k in qualified if api.live(w['actors'][k]) and w['actors'][k]['location']==site]
    w['mining_authorized']=operators
    if not operators:return p
    d=p.devices['D001'] if p else prototype(operators=tuple(operators))
    usable=['D001']
    if p and modern:
        p.advance(max(now,p.now+1));now=p.now
        usable=[]
        for did,dev in sorted(p.devices.items()):
            if dev.owner!=owner:continue
            if lab['maintained'].get(did)!=season//4:
                if not spend(60000,'maintenance:'+did):continue
                lab['maintained'][did]=season//4
            if dev.operators!=tuple(qualified):
                dev=replace(dev,operators=tuple(qualified));ml.configure(p,dev,'shared certified operators')
            if did in p.needs_repair:
                k=operators[0]
                if w['actors'][k]['hours']>=12 and budget>=8000:
                    p.cash[owner]=api.amount(w,account)//100
                    if p.repair(did,k,owner,w['actors'][k]['hours']):
                        paid=spend(8000,'repair')
                        if not paid:raise AssertionError('repair spend failed')
                        w['actors'][k]['hours']-=12
                continue
            if p.down_until.get(did,0)<=p.now:usable.append(did)
        if not usable:return p
        d=p.devices[usable[0]]
    elif p:
        p.advance(max(now,p.now+1));now=p.now
        if d.id in p.needs_repair:
            k=operators[0]
            if w['actors'][k]['hours']>=12 and budget>=8000:
                p.cash[owner]=api.amount(w,account)//100
                if p.repair(d.id,k,owner,w['actors'][k]['hours']):
                    paid=spend(8000,'repair')
                    if not paid:raise AssertionError('repair spend failed')
                    w['actors'][k]['hours']-=12
            return p
        if p.down_until.get(d.id,0)>p.now:return p
    # Train qualified candidates using actual evidence, money and staff time.
    trainer=max(operators,key=lambda k:w['actors'][k]['skills']['research'])
    candidates=[k for k,b in w['actors'].items() if k not in qualified and api.live(b) and b['type']=='person' and b['location']==site and b.get('evidence') and b['skills']['research']>=.45 and b['preferences']['research']>=.4]
    if candidates and w['actors'][trainer]['hours']>=12:
        k=max(candidates,key=lambda k:(lab['training'].get(k,0),w['actors'][k]['skills']['research'],k));b=w['actors'][k]
        if b['hours']>=24 and spend(3000,'training'):
            b['hours']-=24;w['actors'][trainer]['hours']-=12
            ok=api.rng(w,f'early-training:{season}:{k}').random()<.4+.5*b['skills']['research']
            lab['training'][k]=lab['training'].get(k,0)+int(ok)
            api.log(w,'mining_training',actor=k,peer=trainer,success=ok,completed=lab['training'][k])
            if lab['training'][k]>=2:
                qualified.append(k);operators.append(k);d=replace(d,operators=tuple(qualified));w['mining_authorized']=operators[:]
                if p:
                    if modern:
                        for dev in list(p.devices.values()):
                            if dev.owner==owner:ml.configure(p,replace(dev,operators=tuple(qualified)),'supervised operational qualification')
                        d=p.devices[d.id]
                    else:ml.configure(p,d,'supervised operational qualification')
                api.log(w,'mining_operator_qualified',actor=k,owner=owner)
    # Observational work (one second) is separate from the two person-hours
    # of assembly, calibration and reading. The economic clock stays seasonal.
    if modern:graph.update_agenda(w,api,lab,season)
    axis=graph.select(lab,season,budget,api.rng(w,f'research-agenda:{season}'))
    if axis is None:return p
    level=tech[axis]
    earmark=graph.cost(lab,axis) if graph.evidence(lab,axis)>=graph.need(lab,axis) else 0
    api.log(w,'research_agenda',actor=owner,axis=axis,level=level,budget=budget,evidence=graph.evidence(lab,axis))
    n=min(12,max(2,2+tech['efficiency']+len(operators)),max(0,(budget-earmark)//1200))
    if modern:n=min(12*len(usable),max(2,2+tech['efficiency']+len(operators)+3*(len(usable)-1)),max(0,(budget-earmark)//1200))
    custom=[(rid,s) for rid,s in sorted(w.get('mining_protocols',{}).items()) if s['origin']=='09' or s['origin'] in operators]
    if modern:
        counts=lab.setdefault('protocol_usage',{})
        # Partial fulfillment can continue; evidence saturation leads to retirement.
        eligible=[(rid,s) for rid,s in custom if s['family'] in ('calibration','repeat') and d.hours<s['lead']<=d.horizon and 1<=s['chars']<=min(d.max_chars,6) and counts.get(rid,0)<8+2*level]
        tasks=[(rid,s) for rid,s in eligible for _ in range(s.get('repeats',1))][:max(0,n//3)]
    else:tasks=[(rid,s) for rid,s in custom for _ in range(s.get('repeats',1))][:n]
    for session in range(n):
        if modern and p:
            candidates=[did for did in usable if did not in p.needs_repair and p.down_until.get(did,0)<=p.now]
            if not candidates:break
            d=p.devices[candidates[session%len(candidates)]]
        k=operators[session%len(operators)];b=w['actors'][k]
        quality=b['skills']['research']
        lead,chars,person_hours=graph.setup(lab,axis,d,session)
        protocol='phase_stability'
        if session<len(tasks):
            rid,spec=tasks[session]
            if (spec['family'] not in ('calibration','repeat') if modern else spec['family']!='calibration') or not (d.hours<spec['lead']<=d.horizon and 1<=spec['chars']<=min(d.max_chars,6)):
                api.log(w,'mining_protocol_blocked',actor=k,protocol=rid,reason='bench limits')
                if not modern:continue
            else:
                protocol=rid;lead=spec['lead'];chars=spec['chars']
        # Test only physical marks the apparatus can actually resolve.
        material=100+40*tech['reach'];fee=max(2,ceil((8+material/100)*(1+.20*tech['reach']+.12*chars)*(.9**tech['efficiency'])))
        if b['hours']<person_hours or budget-earmark<material+fee*100:break
        if not spend(material,'bench_material'):break
        b['hours']-=person_hours;serial=len(lab['trials'])+1
        now=max(now+(session>0)*3600,p.now+1 if p else now)
        t=Target(now+lead,site,f'秒距離試験:{season}:{serial}')
        ranks=parent_order(p.active) if p else {}
        def branches(parent=None):
            # Two physically distinct test marks; no prediction of abstract events.
            count=2**chars
            for i in range(count):
                sid=f'EARLYS:{season}:{serial}:{i}';v=format(i,'0'+str(chars)+'b')
                yield Branch(f'EARLYB:{season}:{serial}:{i}'+(':'+ranks[parent.id] if parent else ''),F(1,count),
                    {**(parent.records if parent else {}),t:Record(v,sid)},
                    {**(parent.sources if parent else {}),sid:Source(sid,'experience',t.hour,v)})
        d=replace(d,fee=fee)
        if p is None:p=Engine(list(branches()),[d],{owner:api.amount(w,account)//100},w['seed'],now=now,ticks_per_hour=3600)
        else:
            p.advance(now)
            p.transition({i:list(branches(p._branches[i])) for i in p.active},reason='paid apparatus mark experiment')
            ml.configure(p,d,'seconds-scale experimental setup')
        p.cash[owner]=api.amount(w,account)//100
        r=p.observe(d.id,k,owner,Condition(t,chars));p.advance(t.hour);actual=p._actual[t].text
        if r.cost:
            if not spend(r.cost*100,'observation'):raise AssertionError('observation spend failed')
            w['physics_meta']['trials']+=1;w['device']['new_experiment_attempts']=w['physics_meta']['trials']
        row=dict(period=season+1,actor=k,device=d.id,protocol=protocol,family='calibration',target=t.medium,lead_seconds=lead,chars=chars,branch_candidates=2**chars,hours=person_hours,research_axis=(axis if protocol=='phase_stability' else None),status=r.status,observed=r.text,realized=actual,original=r.original_id,cost=r.cost)
        import learning_mining;learning_mining.annotate(w,row,api.rng)
        if protocol=='phase_stability':graph.record(lab,axis,r.status)
        elif modern:
            counts[protocol]=counts.get(protocol,0)+1
            # Calibration data only informs a project when design matched its planned dimensions.
            expected_lead,expected_chars,_=graph.setup(lab,axis,d,session)
            if lead==expected_lead and chars==expected_chars:
                graph.record(lab,axis,r.status);row['research_axis']=axis
        lab['trials'].append(row);api.log(w,'mining',**{x:y for x,y in row.items() if x!='period'})
        if r.original_id:
            w['physics_meta']['originals']+=1
            w['device']['new_original_records'].append(dict(id=r.original_id,period=season+1,value=r.text,realized=actual,owner=owner))
            w['device']['new_removed_classes'].append(dict(target=t.medium,value=r.text))
            b['knowledge'].append(f'{r.original_id} 秒距離試験 取得{r.text} 実現{actual}')
            oid=api.make(w,k,'research_report',f'{r.original_id} 位相試験 {lead}秒',1,200)
            w['objects'][oid]['experiment']=dict(trial=r.original_id,observed=r.text,realized=actual,device=d.id)
            study(w,k,oid,api.log)
        if d.id in p.needs_repair and not modern:break
    if p is None:return p
    # Different technical axes consume distinct evidence windows and funded prototype work.
    # No cap on the physical reach; higher levels require increasingly costly prototypes.
    level=tech[axis];required=graph.need(lab,axis)
    evidence=graph.evidence(lab,axis)
    cost=graph.cost(lab,axis)
    if evidence>=required and a['hours']>=24 and spend(cost,'prototype:'+axis):
        graph.consume(lab,axis)
        a['hours']-=24;ok=api.rng(w,f'early-upgrade:{season}:{axis}:{level}').random()<.25+.5*max(w['actors'][k]['skills']['research'] for k in operators)
        if ok:
            tech[axis]+=1
            if axis=='reach':d=replace(d,horizon=max(d.horizon+1,ceil(d.horizon*1.6)))
            elif axis=='resolution':d=replace(d,max_chars=d.max_chars+1)
            elif axis=='capacity':d=replace(d,B=d.B+.15/(1+level*.25))
            elif axis=='reliability':d=replace(d,pre_fault=max(d.serious_fault,d.pre_fault-F(1,100)))
            elif axis in ('workflow','efficiency'):pass # actual preparation hours in research_graph.setup
            elif w.get('social_dynamics_version') and lab.get('research_nodes',{}).get(axis,{}).get('effect')=='preparation':pass
            elif w.get('social_dynamics_version') and lab.get('research_nodes',{}).get(axis,{}).get('effect')=='inspection':
                d=replace(d,reader_fault=max(F(0),d.reader_fault-F(1,200)))
            else:raise ValueError('new research axis needs a device or process effect')
            ml.configure(p,d,'paid observed prototype')
        lab['upgrades'].append(dict(period=season+1,axis=axis,level=tech[axis],success=ok,evidence=evidence))
        api.log(w,'mining_upgrade',actor=owner,axis=axis,level=tech[axis],success=ok,evidence=evidence)
    if modern:
        fund_replica(w,p,api,lab,d,operators,owner,a,budget,spend)
        primary=p.devices['D001']
        w['device'].update(horizon_seconds=primary.horizon,max_chars=primary.max_chars,work_limit_K=primary.B,acquisition_seconds=primary.hours)
    else:w['device'].update(horizon_seconds=d.horizon,max_chars=d.max_chars,work_limit_K=d.B,acquisition_seconds=d.hours)
    # A prepared buyer/seller may record a one-bit decision on a local test marker.
    import future_resources
    application=round(2*lab['research_priorities'].get('application',0)) if modern else 0
    for _ in range(max(0,min(6 if modern else 4,1+tech['efficiency']//2+tech['capacity']//3+application))):
        prev=len(w.get('future_resource_history',[]))
        p=future_resources.run(w,p,api,spend=spend,budget=budget,funding_account=account)
        if len(w.get('future_resource_history',[]))==prev:break
    return p
