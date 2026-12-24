"""Ordinary life, bounded social learning and consistent longitudinal observations.
Structured beliefs record when they were acquired and how they changed.
"""
import money_units
from collections import Counter
import names,goal_inertia
import affect_dynamics as affect
import axiom_records
def active(w):return w.get('civil_life_version',0)>=1
def _note(belief,period,kind,source):
    belief.setdefault('since',period)
    belief['updated']=period
    h=belief.setdefault('history',[])
    h.append(dict(period=period,kind=kind,source=source))
    del h[:-8]

def belief_history(a,claim):
    b=a.get('life',{}).get('beliefs',{}).get(claim)
    return list(b.get('history',[])) if b else []

def ensure(w,k,api):
    a=w['actors'][k]
    if a['type']!='person':
        region=api.site_region(w,a['location']);a.setdefault('public_culture',{x:dict(confidence=.6,origin=region) for x in w.get('culture',{}).get(region,[])})
        return
    names.ensure_actor(w,k,api)
    if 'life' in a:return
    r=api.rng(w,'life:'+k)
    preferences=a['preferences']
    region=a['identity']['culture']
    norms=w.get('culture',{}).get(region,[])
    p=w['period']+1
    a['life']=dict(values={x:round(.65*preferences.get(y,.5)+.35*r.random(),4) for x,y in [('security','work'),('belonging','family'),('curiosity','learn'),('expression','create'),('rest','rest')]},needs={x:.4 for x in ('security','belonging','curiosity','expression','rest')},beliefs={x:dict(confidence=round(r.uniform(.35,.8),3),source='local upbringing',origin=region,since=p,updated=p,history=[dict(period=p,kind='acquired',source='local upbringing')]) for x in norms},knowledge={},memory=[],ties={},hobbies={},actions={},goal=None)
    if w.get('emergence_version') and a.get('parents'):
        import emergence
        emergence.inherit_culture(w,api,k)
        if w.get('affective_culture'):
            import affective_culture
            affective_culture.inherit(w,api,k)
def start(w,api):
    for k,a in w['actors'].items():
        if api.live(a):ensure(w,k,api)
    for cid,c in w['children'].items():
        if not c.get('adult'):names.child_name(w,cid,api)
    if 'life_cohort' not in w:
        pool=[k for k,a in w['actors'].items() if api.live(a) and a['type']=='person' and not a.get('genius')]
        w['life_cohort']=api.rng(w,'ordinary-life-cohort').sample(sorted(pool),min(20,len(pool)))
    for k,a in w['actors'].items():
        if not api.live(a) or 'life' not in a:continue
        s=a['life'];n=s['needs']
        for x in n:n[x]=api.clamp(n[x]+(.20+.16*s['values'][x] if x=='belonging' else .12))
        # Weakly held norms can fade, while high-confidence beliefs survive.
        # Decay ticks are not recorded as history.
        for claim,belief in list(s['beliefs'].items()):
            belief['confidence']*=.99
            if belief['confidence']<.04:del s['beliefs'][claim]
        n['security']=api.clamp(.25+(.4 if a['arrears'] else 0)+.35*(api.amount(w,k)<money_units.quarterly_cents(a['finances']['annual_expenses'])))
def remember(w,a,kind,**detail):
    s=a['life'];s['memory'].append(dict(period=w['period']+1,kind=kind,**detail));s['memory']=s['memory'][-24:]
def contact(w,k,j,api):
    a,b=w['actors'][k],w['actors'][j]
    names.contact(w,k,j,api)
    if w.get('affective_culture'):
        import affective_culture
        affective_culture.contact(w,api,k,j)
    r=api.rng(w,api.stream_key(w,'life-contact',k,j))
    for x,y in ((a,b),(b,a)):
        if 'life' not in x:continue
        s=x['life'];peer=y['id'];old=s['ties'].get(peer,0);s['ties'][peer]=old+1
        t=w['ties'][x['id']+':'+peer];s['needs']['belonging']=api.clamp(s['needs']['belonging']-(.012+.012*t['affinity'])*s['needs']['belonging'])
        if old==0 or old in (3,9):
            remember(w,x,'relationship',peer=peer,contacts=old+1)
            api.log(w,'life_relationship',actor=x['id'],peer=peer,contacts=old+1)
        beliefs=y['life']['beliefs'] if 'life' in y else y.get('public_culture',{})
        if beliefs and r.random()<.30*t['trust']:
            claim=r.choice(list(beliefs));source=beliefs[claim];prior=s['beliefs'].get(claim)
            p=w['period']+1
            if prior is None:
                s['beliefs'][claim]=dict(confidence=round(source['confidence']*t['trust'],3),source=peer,origin=source['origin'],stance=source.get('stance',1.0),since=p,updated=p,history=[dict(period=p,kind='transmitted',source=peer)])
                api.log(w,'culture_transmission',actor=x['id'],peer=peer,claim=claim,origin=source['origin'])
                if len(s['beliefs'])>32:del s['beliefs'][min(s['beliefs'],key=lambda c:s['beliefs'][c]['confidence'])]
            else:
                before=prior['confidence']
                prior['confidence']=api.clamp(prior['confidence']+.08*t['trust']*(source['confidence']-prior['confidence']))
                old_stance=prior.get('stance',1.0);src_stance=source.get('stance',1.0)
                new_stance=max(-1.,min(1.,old_stance+.12*t['trust']*(src_stance-old_stance)+(r.uniform(-.45,.25) if r.random()<.03 else 0)))
                prior['stance']=round(new_stance,4)
                _note(prior,p,'challenged' if prior['confidence']<before else 'reinforced',peer)
                if abs(new_stance-old_stance)>.10:api.log(w,'culture_variant',actor=x['id'],peer=peer,claim=claim,before=old_stance,after=new_stance)
                api.log(w,'culture_reinforcement',actor=x['id'],peer=peer,claim=claim)
        # Only knowledge the actual interlocutor possesses.
        known=y.get('knowledge',[])
        if known and r.random()<.35*t['trust']:
            claim=r.choice(known)
            if isinstance(claim,str) and claim not in s['knowledge']:
                s['knowledge'][claim]=dict(source=peer,period=w['period']+1)
                if claim not in x['knowledge']:x['knowledge'].append(claim)
                if len(s['knowledge'])>48:del s['knowledge'][next(iter(s['knowledge']))]
                api.log(w,'life_knowledge',actor=x['id'],peer=peer,claim=claim)
def agreement(a,b):
    aa=a.get('life',{}).get('beliefs',{});bb=b.get('life',{}).get('beliefs',{})
    common=aa.keys() & bb.keys()
    if not common:return 0.
    return .05*sum((1-abs(aa[c].get('stance',1)-bb[c].get('stance',1)))*min(aa[c]['confidence'],bb[c]['confidence']) for c in common)/len(common)

def act(w,k,api):
    a=w['actors'][k]
    if 'life' not in a or a['hours']<6:return
    s=a['life'];n=s['needs'];v=s['values'];r=api.rng(w,f'life-choice:{w["period"]}:{k}')
    scores={x:n[x]*v[x]+r.uniform(0,.2) for x in n}
    baseline=max(scores,key=scores.get)
    activities={'belonging':'social','curiosity':'learn','expression':'create','security':'work','rest':'rest'}
    snapshots=dict(zip(scores,affect.decision_snapshots(w,k,[activities[x] for x in scores])))
    inert=goal_inertia.bonus(w,k,s,api)
    goal=max(scores,key=lambda x:scores[x]+affect.goal_bias(snapshots[x],x)+(inert if x==s['goal'] else 0))
    if axiom_records.enabled(w):
        axiom_records.record_choice(w,k,'life_goal',[
            dict(key=x,feasible=True,
                 evaluation=scores[x]+affect.goal_bias(snapshots[x],x)
                 +(inert if x==s['goal'] else 0))
            for x in scores],goal)
    affect.record(w,k,'life_goal',baseline,goal)
    affect.consume(w,k)
    detail={}
    if w.get('emergence_version'):
        detail=dict(previous_goal=s['goal'],baseline=baseline,decision_scores={x:round(scores[x]+affect.goal_bias(snapshots[x],x),4) for x in scores},needs_before=n.copy(),values_before=v.copy(),cash_before=api.amount(w,k),arrears=a['arrears'])
    changed=goal!=s['goal']
    if changed:
        s['goal']=goal;remember(w,a,'goal',goal=goal)
    h=6 if goal=='security' else 8
    if a['hours']<h:return
    a['hours']-=h;success=False
    if goal=='belonging':
        success=bool(api.exchange(w,k,'family' if a.get('spouse') and r.random()<.6 else 'social',r))
    elif goal=='curiosity':
        if a['known_objects']:
            oid=r.choice(a['known_objects']);o=w['objects'][oid]
            # A known title is not proof of possession or expertise.
            if o['owner']==k or a.get('inventory',{}).get(oid,0)>0:
                success=True;remember(w,a,'reading_or_inspection',object=oid)
        if not success:success=bool(api.exchange(w,k,'social',r))
    elif goal=='expression':
        region=api.site_region(w,a['location']);options=w.get('culture',{}).get(region,[])
        hobby=options[-1] if options else '身近な娯楽'
        cost=20
        if not a['arrears'] and api.amount(w,k)>cost and api.pay(w,k,api.BG,cost,'余暇材料'):
            s['hobbies'][hobby]=s['hobbies'].get(hobby,0)+1;success=True
    elif goal=='security':
        # Budget planning uses time but creates no fictitious earnings.
        success=not a['arrears'] and api.amount(w,k)>=money_units.quarterly_cents(a['finances']['annual_expenses'])
    else:success=True
    goal_inertia.after(s,changed,success)
    n[goal]=api.clamp(n[goal]-(.30 if success else .04))
    a['mood']=api.clamp(a['mood']+(.02 if success else -.01))
    s['actions'][goal]=s['actions'].get(goal,0)+1
    v[goal]=api.clamp(v[goal]+(.004 if success else -.003))
    if detail:detail.update(needs_after=n.copy(),cash_after=api.amount(w,k))
    api.log(w,'life_choice',actor=k,goal=goal,success=success,hours=h,**detail)
def annual(w,api):
    names.decay(w)
    cohort=[]
    for k in w['life_cohort']:
        a=w['actors'][k];s=a['life']
        cohort.append(dict(id=k,name=a['name'],age=a['age'],alive=api.live(a),occupation=a['occupation'],location=a['location'],cash=api.amount(w,k)/100,arrears=a['arrears']/100,spouse=a.get('spouse'),children=sum(k in c['parents'] for c in w['children'].values()),mood=round(a['mood'],3),goal=s['goal'],values={x:round(y,3) for x,y in s['values'].items()},faith=a['identity']['faith'],beliefs=len(s['beliefs']),contacts=len(s['ties']),memory=s['memory'][-6:]))
    adults=[a for a in w['actors'].values() if api.live(a) and 'life' in a]
    count=Counter()
    for a in adults:count.update(a['life']['actions'])
    return dict(cohort=cohort,adults=len(adults),mean_beliefs=round(sum(len(a['life']['beliefs']) for a in adults)/max(1,len(adults)),3),mean_contacts=round(sum(len(a['life']['ties']) for a in adults)/max(1,len(adults)),3),cumulative_choices=dict(count),naming=names.summary(w,api))
