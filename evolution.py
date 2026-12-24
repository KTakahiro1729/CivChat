"""Free-form innovation and explicit, versioned simulator evolution."""
import hashlib,importlib.util,json
from types import SimpleNamespace
import innovation_runtime, causal_rules
import functional_culture as fc

import sf_mode
import innovation_selection as selection
import emotions
import latent
import affect_dynamics as affect
_CACHE={}
from pathlib import Path
ROOT=Path(__file__).resolve().parent/'evolution_rules'
HOOKS=('on_start','before_actor','after_actor','on_end')
def active(w):return w.get('evolution_version',0)>=1
def draw(w,k,rng):
    a=w['actors'][k]
    return rng(w,f'free-innovation:{w["period"]}:{k}').random()<(.30 if a.get('genius') else .004)
def outstanding(w):
    return [x['id'] for x in w.get('innovations',[]) if x['status']=='awaiting_engine']
def accept(w,req,row):
    # No list of allowable ideas, skills, costs, or benefit threshold.
    if not isinstance(row,dict) or set(row)!={'name','idea','circumstances'} or not all(isinstance(v,str) and v.strip() for v in row.values()):
        raise ValueError('innovation requires name, idea and circumstances as free text')
    rid=req['subject']['id'];actor=rid.split(':',1)[1]
    q=next(q for q in w['requests'] if q['id']==rid and q['status']=='pending')
    rec=dict(id=rid,actor=actor,period=w['period'],origin=req['subject'].get('origin','individual'),**row,status='awaiting_engine')
    w.setdefault('innovations',[]).append(rec)
    q['status']='innovation';w['pending_actors'].pop(actor)
    return rec
def path_for(rid):
    a,b=rid.split(':',1)
    if not a.isdecimal() or not b.isalnum():raise ValueError('invalid innovation id')
    return ROOT/f'i_{a}_{b}.py'
def _migrate_saved_schema2(data):
    """Bring a saved schema-2 rule set up to the current
    settlement-subject form (large review 2026-12-21, finding
    103). Before the labour-action removal, a labour settlement
    subject was {'hours', 'action'}; the 'action' field was
    validated but never read by settlement, and the current form
    is {'hours'} only, so a rule file saved under schema 2 with
    the old subject is rejected by causal_rules.validate as it
    stands. The migration drops 'action' from labour subjects in
    the loaded copy only: the file itself (and with it the
    recorded sha256, which is over the file bytes) is untouched,
    and the hours -- the part settlement actually uses -- are
    preserved exactly. Any other subject shape is left alone and
    still fails validation as before."""
    import copy
    data=copy.deepcopy(data)
    for rule in data.get('rules',[]) if isinstance(data,dict) else []:
        if not isinstance(rule,dict):continue
        for ef in rule.get('effects',[]) or []:
            if not isinstance(ef,dict):continue
            subject=ef.get('subject')
            if ef.get('denomination')=='labor' and isinstance(subject,dict) \
                    and set(subject)=={'hours','action'}:
                ef['subject']={'hours':subject['hours']}
    return data
def load_rule(rec):
    py=path_for(rec['id']);js=py.with_suffix('.json')
    path=py if rec.get('module')==py.name else js if rec.get('module')==js.name or (not py.exists() and js.exists()) else py
    if not path.is_file():raise ValueError(f'engine rule missing: {path}')
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    if rec.get('sha256') and rec['sha256']!=digest:raise ValueError(f'changed rule without versioning: {rec["id"]}')
    key=(str(path),digest)
    if key in _CACHE:return _CACHE[key],digest
    if path.suffix=='.json':
        data=json.loads(path.read_text())
        if data.get('schema')==2:
            data=_migrate_saved_schema2(data)
            causal_rules.validate(data)
            def run(w,p,rec,state,api,actor,contact_index=None):return causal_rules.run(w,p,rec,state,api,data,contact_index)
            run._civchat_schema2=True
            mod=SimpleNamespace(self_test=lambda:causal_rules.validate(data),on_start=run,filename=path.name,requires=data.get('requires',[]),schema=2,artifact_inputs=fc.requirements(data))
        else:
            innovation_runtime.validate(data)
            def run(w,p,rec,state,api,actor):return innovation_runtime.run(w,p,rec,state,api,actor,data)
            mod=SimpleNamespace(self_test=lambda:innovation_runtime.validate(data),on_start=run,filename=path.name)
    else:
        spec=importlib.util.spec_from_file_location(path.stem,path);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
        mod.filename=path.name
    if not callable(getattr(mod,'self_test',None)) or not any(callable(getattr(mod,k,None)) for k in HOOKS):raise ValueError('rule must provide self_test and at least one simulation hook')
    _CACHE[key]=mod
    return mod,digest
def install(w,rid):
    rec=next((x for x in w.get('innovations',[]) if x['id']==rid and x['status']=='awaiting_engine'),None)
    if rec is None:raise ValueError('not an outstanding innovation')
    mod,digest=load_rule(rec)
    if mod.self_test() is not True:raise ValueError('self_test must return True')
    inputs=getattr(mod,'artifact_inputs',[])
    if inputs:fc.validate_origin(w,next((q for q in w['requests'] if q['id']==rid),None),inputs)
    deps=getattr(mod,'requires',[])
    if any(not any(x['id']==dep and x['status']=='implemented' for x in w['innovations']) for dep in deps):raise ValueError('missing installed dependency')
    rec.update(status='implemented',sha256=digest,module=mod.filename,implemented_period=w['period'])
    if getattr(mod,'schema',None)==2:rec.update(schema=2,requires=deps[:])
    return rec
def modules(w):
    rows=[(rec,load_rule(rec)[0]) for rec in w.get('innovations',[]) if rec['status']=='implemented']
    return {hook:[(rec,getattr(mod,hook)) for rec,mod in rows if callable(getattr(mod,hook,None))] for hook in HOOKS}
def dispatch(w,physics,mods,hook,api,actor=None):
    contact_index=None
    for rec,fn in (mods.get(hook,[]) if isinstance(mods,dict) else [(rec,getattr(mod,hook,None)) for rec,mod in mods]):
        if fn:
            state=rec.setdefault('state',{})
            if getattr(fn,'_civchat_schema2',False):
                if contact_index is None:contact_index=causal_rules.ContactIndex(w,api)
                ret=fn(w,physics,rec,state,api,actor,contact_index=contact_index)
            else:
                contact_index=None
                ret=fn(w,physics,rec,state,api,actor)
            if ret is not None:physics=ret
    return physics
def verify(w):
    for rec in w.get('innovations',[]):
        if rec['status']=='implemented':load_rule(rec)

def pool_requests(w,api):
    """Process annual quota after seasonal mortality; no skill or wealth gate."""
    import talent,trends
    import emergence
    p=w['period'];year=(p-1)//4+1;quarter=(p-1)%4
    living=[k for k,a in w['actors'].items() if api.live(a)]
    if emergence.enabled(w):
        for k,ev in emergence.opportunities(w,api,living):
            pool_request(w,api,k,p,api.rng(w,f'innovation-origin:{p}:{k}'),ev)
        return
    talent.initialize_pool(w,living,api.rng)
    pool=w['genius_pool']
    annual=w.setdefault('genius_allocation',{})
    budget=int(w.get('annual_innovation_quota',22))
    if str(year) not in annual:
        r=api.rng(w,f'genius-annual-quota:{year}')
        schedule=[0]*4
        for i in range(budget):
            avail=[q for q in range(4) if schedule[q]<len(pool)]
            if not avail:raise ValueError('annual quota exceeds possible slots')
            schedule[r.choice(avail)]+=1
        annual[str(year)]=dict(quota=budget,schedule=schedule,assigned=[])
    row=annual[str(year)]
    n=row['schedule'][quarter]
    r=api.rng(w,f'genius-assignment:{p}')
    eligible=[k for k in pool if k not in w['pending_actors']]
    for k in r.sample(eligible,n):
        req=pool_request(w,api,k,p,r)
        row['assigned'].append(req['id'])
    if quarter==3:assert len(row['assigned'])==row['quota']

def pool_request(w,api,k,p,r,ev=None):
    import talent,trends
    a=w['actors'][k];collective=bool(trends.signals(w,k) and r.random()<.35)
    origin='collective_practice' if collective else 'organization' if a['type']=='organization' else 'individual'
    view=dict(profile=a['profile'],occupation=a.get('occupation'),type=a['type'],location=a['location'],cash=api.amount(w,k)/100,skills=a['skills'].copy(),preferences=a['preferences'].copy(),knowledge=a['knowledge'][-8:],memories=a['memories'][-5:],known_extensions=a['known_extensions'][:],collective_context=trends.context(w,k),genius=bool(a.get('genius')) if ev is not None else True,genius_domain=a.get('genius_domain'),genius_initiative=bool(a.get('genius')) if ev is not None else True,mining_authorized=sf_mode.enabled(w) and (k=='09' or k in w.get('mining_authorized',[])),origin=origin,name=a['name'],arrears=a.get('arrears',0)/100,age=a.get('age'),known_objects=[dict(id=j,topic=w['objects'][j]['topic']) for j in a['known_objects'][-8:]])
    if 'life' in a:view['life']=dict(goal=a['life']['goal'],values=a['life']['values'].copy(),recent=a['life']['memory'][-5:],beliefs=list(a['life']['beliefs'])[:8],faith=a['identity']['faith'])
    if emotions.enabled(w) and a['type']=='person':
        if w.get('affective_culture'):
            import affective_culture as ac
            view['affect_records']=ac.recall(w,k,api,f'{p}:{k}')
            view['known_concepts']=ac.view(w,k)
        else:view['affect_records']=emotions.history(w,k,12)
        if affect.enabled(w):view['affect_state']=affect.snapshot(w,k)
    view['latent_events']=latent.context(w,k)
    if w.get('social_dynamics_version'):
        import phenomena
        view['phenomena']=phenomena.context(w,k)
        view['institutions']=[dict(id=rid,kind=g['kind'],dues=g['dues'],members=len(g['members']),status=g.get('status','active'),governance=g.get('governance',{})) for rid,g in w.get('institutions',{}).items() if k in g['members'] and g.get('status','active')=='active']
        if view['mining_authorized']:
            lab=w.get('mining_lab',{})
            view['research_context']={'tech':lab.get('tech',{}),'priorities':lab.get('research_priorities',{}),'projects':lab.get('projects',{}),'recent_trials':lab.get('trials',[])[-8:]}
    import world_laws
    if world_laws.enabled(w):view['law_perception']=world_laws.perception(w,k)
    req=dict(id=f'{p}:{k}',actor=k,period=p,status='pending',view=view)
    if ev is not None: req['view']['opportunity_evidence']=ev
    if fc.enabled(w):view['functional_artifacts']=fc.view(w,k)
    if selection.enabled(w):
        if 'life' in view:
            view['life']['belief_details']=[dict(claim=c,stance=b.get('stance',1.),confidence=b['confidence'])
                for c,b in list(a['life']['beliefs'].items())[:8]]
        rid=req['id']
        view['engine_materials']=dict(items=selection.materials(w,api,rid,view),
            randomness=w['innovation_selection']['randomness'],
            selection_key=selection.key(w,'selection',rid))
    w['requests'].append(req);w['pending_actors'][k]=req['id']
    api.log(w,'novelty_request',actor=k,request=req['id'],_period=p)
    return req
