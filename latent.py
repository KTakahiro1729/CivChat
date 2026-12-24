"""Deferred semantics: immutable causal records, optional narrative annotations."""
import money_units
import math
VERSION=1
def enabled(w): return w.get("latent_version",int(w.get("civil_life_version",0)>=1))>=1
def run(w,api):
    if not enabled(w): return
    state=w.setdefault("latent",{"entities":{},"events":[],"by_actor":{},"annotations":{}})
    period=w["period"]+1
    r=api.rng(w,f"latent:{period}")
    living=sorted(k for k,a in w["actors"].items() if api.live(a))
    if not living:return
    # Rare regional effects share a persistent cause ID. Meaning stays unset.
    waves=state.setdefault('waves',{})
    if r.random()<.08:
        site=r.choice(living);site=w['actors'][site]['location']
        wid=f'W{period:06d}'
        waves[wid]=dict(id=wid,location=site,start=period,end=period+r.randint(1,7),direction=r.choice([-1,1]),strength=r.uniform(.12,.55))
    for wid,wave in waves.items():
        if not wave['start']<=period<=wave['end']:continue
        members=[k for k in w['site_members'].get(wave['location'],[]) if api.live(w['actors'][k])]
        count=min(len(members),max(1,round(len(members)*wave['strength']*.25)))
        for i,k in enumerate(r.sample(members,count)):
            a=w['actors'][k];eid=f'{wid}:{period}:{i}'
            before=a['hours'];after=max(0,min(1800 if a['type']=='organization' else 900,before+wave['direction']*round(120*wave['strength'])))
            a['hours']=after
            row=dict(id=eid,period=period,location=wave['location'],actor=k,peer=None,entity=wid,magnitude=wave['strength'],effects=[dict(channel='hours',actor=k,before=before,after=after)])
            state['by_actor'].setdefault(k,[]).append(len(state['events']));state['events'].append(row)
            api.log(w,'latent_event',actor=k,latent_id=eid)
            if w.get('social_dynamics_version'):
                import phenomena
                phenomena.latent_source(w,row,api)
    # Unresolved actors operate on their own random stream and actual account.
    # Their abstract identity need not be a person, so they are not enrolled in the genius pool.
    for uid,entity in list(state['entities'].items()):
        account='latent:'+uid
        w['money'].setdefault(account,0)
        agency=entity.setdefault('agency',dict(tempo=r.uniform(.08,.4),pressure=r.uniform(-.2,.2),contacts={},acts=0))
        er=api.rng(w,f'latent-agency:{uid}:{period}')
        if er.random()>=agency['tempo']:continue
        local=[k for k in w['site_members'].get(entity['location'],[]) if api.live(w['actors'][k])]
        if not local:continue
        k=er.choice(local);a=w['actors'][k];eid=f'A{uid}:{period}';effects=[]
        agency['contacts'][k]=agency['contacts'].get(k,0)+1
        magnitude=er.uniform(.02,.20);direction=1 if agency['pressure']+er.uniform(-.5,.5)>0 else -1
        if er.random()<.5:
            # B-06: the amount basis is the same in both directions and
            # is not capped by the latent account's balance; only the
            # actor side is capped, by the actor's own balance.
            n=round(money_units.quarterly_cents(a['finances']['annual_expenses'])*magnitude)
            if direction<0:n=min(n,api.amount(w,k))
            payer,payee=(account,k) if direction>0 else (k,account)
            if n and api.pay(w,payer,payee,n,eid):effects.append(dict(channel='cash',payer=payer,payee=payee,cents=n))
        else:
            key=er.choice(sorted(a['preferences']));before=a['preferences'][key];after=api.clamp(before+direction*magnitude)
            a['preferences'][key]=after;effects.append(dict(channel='preference',actor=k,key=key,before=before,after=after))
        agency['pressure']=max(-1,min(1,agency['pressure']+er.uniform(-.05,.05)));agency['acts']+=1
        row=dict(id=eid,period=period,location=entity['location'],actor=k,peer=None,entity=uid,magnitude=magnitude,effects=effects)
        state['by_actor'].setdefault(k,[]).append(len(state['events']));state['events'].append(row);entity['events'].append(eid)
        api.log(w,'latent_event',actor=k,latent_id=eid,entity=uid)
        if w.get('social_dynamics_version'):
            import phenomena
            phenomena.latent_source(w,row,api)
    # Independent random stream; no LLM, no semantic labels.
    for i in range(max(1,round(len(living)*.025))):
        k=r.choice(living); a=w["actors"][k]
        local=[j for j in w["site_members"].get(a["location"],[]) if j!=k and api.live(w["actors"][j])]
        peer=r.choice(local) if local and r.random()<.45 else None
        eid=f"L{period:06d}-{i:04d}"
        entity=None
        if r.random()<.30:
            candidates=[x for x in state["entities"].values() if x["location"]==a["location"]]
            if candidates and r.random()<.65: entity=r.choice(candidates)["id"]
            else:
                entity=f"U{period:06d}-{i:04d}"
                state["entities"][entity]=dict(id=entity,first_period=period,location=a["location"],events=[])
        u=r.random()
        magnitude= r.uniform(.01,.08) if u<.85 else r.uniform(.08,.30) if u<.98 else r.uniform(.30,.90)
        if w.get('adaptive_version'):
            import dynamics
            magnitude=dynamics.magnitude(api.rng(w,'latent-magnitude:'+eid))
        effects=[]
        channel=r.choice(["cash","hours","trust","preference","need"])
        sign=r.choice([-1,1])
        if channel=="cash":
            other=('latent:'+entity) if entity else peer or api.BG
            if entity:w['money'].setdefault(other,0)
            payer,payee=(other,k) if sign>0 else (k,other)
            n=round(money_units.quarterly_cents(a["finances"]["annual_expenses"])*magnitude)
            # B-06: same direction handling as the agency channel --
            # a latent payer is not capped by its balance.
            if payer!=api.BG and not payer.startswith('latent:'):n=min(n,api.amount(w,payer))
            if n and api.pay(w,payer,payee,n,eid):
                effects.append(dict(channel="cash",payer=payer,payee=payee,cents=n))
        elif channel=="hours":
            before=a["hours"];a["hours"]=max(0,min(1800 if a["type"]=="organization" else 900,before+sign*round(120*magnitude)))
            effects.append(dict(channel=channel,actor=k,before=before,after=a["hours"]))
        elif channel=="trust" and peer:
            t=api.relation(w,k,peer);before=t["trust"];t["trust"]=api.clamp(before+sign*magnitude)
            effects.append(dict(channel=channel,actor=k,peer=peer,before=before,after=t["trust"]))
        else:
            channel="need" if channel=="need" and "life" in a else "preference"
            d=a["life"]["needs"] if channel=="need" else a["preferences"]
            if d:
                key=r.choice(sorted(d));before=d[key];d[key]=api.clamp(before+sign*magnitude)
                effects.append(dict(channel=channel,actor=k,key=key,before=before,after=d[key]))
        row=dict(id=eid,period=period,location=a["location"],actor=k,peer=peer,entity=entity,magnitude=magnitude,effects=effects)
        state["events"].append(row)
        for j in sorted({k,peer}-{None}):state["by_actor"].setdefault(j,[]).append(len(state["events"])-1)
        if entity:state["entities"][entity]["events"].append(eid)
        api.log(w,"latent_event",actor=k,peer=peer,latent_id=eid)
        if w.get("social_dynamics_version"):
            import phenomena
            phenomena.latent_source(w,row,api)
def context(w,k,limit=12):
    s=w.get("latent",{})
    return [s["events"][i] for i in s.get("by_actor",{}).get(k,[])[-limit:]]
def annotate(w,id,text):
    """Append once; no retroactive mutation of causal state."""
    s=w["latent"]
    if id not in s["entities"] and id not in s.get("waves",{}) and not any(x["id"]==id for x in s["events"]):raise ValueError("unknown latent id")
    if not isinstance(text,str) or not text.strip():raise ValueError("empty interpretation")
    if id in s["annotations"]:raise ValueError("already interpreted")
    s["annotations"][id]={"text":text,"period":w["period"]}
