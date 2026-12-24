"""Versioned endogenous opportunities and portable, reviewed causal mechanisms.

No historical subject, membership, outcome or RNG state is imported from a
previous world. The catalog describes executable opportunities, not events.
"""
from copy import deepcopy
from hashlib import sha256
import json
import re
import causal_rules

def enabled(w):
    return w.get('emergence_version',0)==1

def empty_catalog():
    return {'version':1,'mechanisms':[]}

def catalog_for(mechanisms_arg,base):
    """Resolve the catalog for a new world (T6, plan section 1.9).

    The default is the empty catalog: the reviewed 5-mechanism catalog
    (mechanism_catalog_v1.json) is an experiment condition and is only
    loaded when it is chosen explicitly via --mechanisms.  The choice
    itself is recorded as ledger entry #29 in
    docs/assumptions_ledger.json.
    """
    if mechanisms_arg:
        from pathlib import Path
        path=Path(mechanisms_arg)
        if not path.is_absolute():path=Path(base)/path
        return json.loads(path.read_text())
    return empty_catalog()

def configure(w,catalog=None):
    if not w.get('adaptive_version'):
        raise ValueError('cumulative emergence requires adaptive engine')
    w['emergence_version']=1
    w['mechanism_catalog']=validate_catalog(catalog or empty_catalog())
    w['mechanism_stats']={}

def digest(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()

def evidence(a,period,w=None,actor=None):
    """Only experienced rewards, actual evidence and experienced debt; no omniscience."""
    recent=[m for m in a.get('memories',[])[-8:] if m.get('period',period)>=period-2]
    salient=max(recent,key=lambda m:abs(m.get('reward',.5)-.5),default=None)
    out=dict(experience=deepcopy(salient),arrears=a.get('arrears',0),
             dissatisfaction=a.get('dissatisfaction',0),
             evidence=a.get('evidence',[])[-3:])
    if w is not None and actor is not None and w.get('rule_outcome_feedback_version'):
        # Q6 #4 connection: the latest causal_outcome in the actor's
        # experience field, as its own field. a['evidence'] is the
        # mining evidence store and is not written here.
        rows=[e for e in w.get('rule_experience',{}).get(actor,[])
              if e.get('kind')=='causal_outcome']
        if rows:
            last=rows[-1]
            out['rule_outcome']={'achieved':bool(last['detail'].get('achieved')),
                                 'count':len(rows),'period':last['period']}
    return out

def opportunities(w,api,living):
    """Independent deterministic draws, not a per-year quota or genius filter."""
    import innovation_selection as selection
    salt=w.get('innovation_selection',{}).get('salts',{}).get('opportunity',0)
    first=getattr(api,'first_random',None) or (lambda w,key:api.rng(w,key).random())
    result=[]
    for k in sorted(living):
        a=w['actors'][k];ev=evidence(a,w['period'],w,k)
        m=ev['experience'] or {}
        novelty=abs(m.get('reward',.5)-.5)*2
        pressure=min(1,ev['dissatisfaction']/8+bool(ev['arrears'])*.25)
        # Base chance permits accidental, idle and inconsequential ideas.
        rate=.0015+.003*novelty+.003*pressure+.002*bool(ev['evidence'])
        if a.get('genius'):rate*=2.5
        key=f'opportunity:{w["period"]}:{k}'
        # Default salt preserves the original opportunity stream exactly.
        if salt:key=selection.key(w,'opportunity',key)
        draw=first(w,key)
        if k not in w['pending_actors'] and draw<min(.05,rate):
            result.append((k,ev))
    return result

def vector(ev):
    """A pre-semantic impulse grounded in observed experience, not invented content."""
    m=ev.get('experience') or {};activity=m.get('activity')
    direction=(m.get('reward',.5)-.5)*2
    dim={'learn':'explore','research':'explore','create':'explore','social':'social',
         'family':'social','trade':'caution','negotiation':'social',
         'rest':'rest','maintenance':'focus','work':'drive','production':'drive'}.get(activity)
    out={dim:direction} if dim else {}
    if ev.get('arrears'):out['caution']=max(out.get('caution',0),.4)
    # Q6 #4: a latest failed rule outcome puts the same caution
    # floor as arrears (value reused, assumptions ledger #93). The
    # opportunity rate in opportunities() is deliberately unchanged.
    rule_outcome=ev.get('rule_outcome') or {}
    if rule_outcome.get('achieved') is False:out['caution']=max(out.get('caution',0),.4)
    if ev.get('evidence'):out['explore']=max(out.get('explore',0),.25)
    return out

# Only primitives with portable meanings. An author must explicitly generalize
# the conditions, costs and effect from an observed innovation.
PORTABLE={'adjust_preference','adjust_need','adjust_value','adjust_trust','adjust_marriage','adjust_naming','set_naming_rule',
          'define_criterion','publish_norm','enable_activity','produce',
          'loan','credit_sale','cash_loan','transfer','seed_phenomenon',
          # N7 (design section 3.4): resource-denominated transfer, labour
          # transfer and claim assignment are local actor-to-peer acts with
          # portable meanings, like the contract issues above. The pool
          # vocabulary is not portable: a pool lives in a mechanism's own
          # persistent state, which portable mechanisms cannot carry.
          'transfer_resource','transfer_time','assign_claim'}

def validate_mechanism(row):
    if not isinstance(row,dict) or set(row)!={'id','source','spec'}:
        raise ValueError('mechanism requires id, source and spec')
    if not isinstance(row['id'],str) or not re.fullmatch(r'[a-z][a-z0-9_]{1,63}',row['id']):
        raise ValueError('invalid mechanism id')
    source=row['source']
    if not isinstance(source,dict) or set(source)!={'innovation','sha256','attempts','successes'}:
        raise ValueError('source provenance required')
    if not isinstance(source['innovation'],str) or not isinstance(source['sha256'],str) or not re.fullmatch(r'[0-9a-f]{64}',source['sha256']):
        raise ValueError('invalid source')
    if type(source['attempts']) is not int or type(source['successes']) is not int or not 0<source['attempts'] or not 0<=source['successes']<=source['attempts']:
        raise ValueError('source must have observed attempts (including failures)')
    spec=row['spec'];causal_rules.validate(spec)
    if spec.get('state') or spec.get('requires'):
        raise ValueError('portable mechanisms cannot carry historical state or dependencies')
    for rule in spec['rules']:
        if rule.get('artifact_inputs'):raise ValueError('portable mechanisms cannot depend on historical artifacts')
        if rule['selector']!='origin' or rule.get('adoption',0) or rule.get('limit',1)!=1:
            raise ValueError('portable mechanism evaluates each local actor independently')
        conditions=rule.get('conditions',[])
        if not conditions or not any(c['field'] not in ('period','hours') for c in conditions):
            raise ValueError('portable mechanism requires a concrete actor condition')
        if any(c['field'].startswith(('state:','dependency:')) or c['field']=='period' for c in conditions):
            raise ValueError('portable mechanism cannot depend on historical dates or state')
        if any(e['op'] not in PORTABLE for e in rule['effects']):
            raise ValueError('nonportable effect requires a reviewed engine extension')
    return row

def validate_catalog(catalog):
    if not isinstance(catalog,dict) or set(catalog)!={'version','mechanisms'} or catalog['version']!=1 or not isinstance(catalog['mechanisms'],list):
        raise ValueError('invalid catalog')
    ids=set()
    for row in catalog['mechanisms']:
        validate_mechanism(row)
        if row['id'] in ids:raise ValueError('duplicate mechanism')
        ids.add(row['id'])
    return deepcopy(catalog)

def generalize(w,rid,mid,spec):
    """Explicit review: derive a portable specification from an observed trial."""
    rec=next((r for r in w.get('innovations',[]) if r['id']==rid and r['status']=='implemented'),None)
    if not rec:raise ValueError('implemented innovation required')
    state=rec.get('state',{})
    return validate_mechanism(dict(id=mid,source=dict(innovation=rid,sha256=rec['sha256'],
        attempts=state.get('attempts',0),successes=state.get('successes',0)),spec=spec))

def run(w,api):
    """All actors have access to the opportunity, not to the historical result.
    Actual costs, local peers, eligibility and outcomes use existing primitives.
    Runs even with external creation disabled.
    """
    if not enabled(w):return
    period=w['period']+1
    for entry in w['mechanism_catalog']['mechanisms']:
        mid=entry['id'];spec=entry['spec']
        # Statistics are not used as actor knowledge or transported to new worlds.
        stats=w['mechanism_stats'].setdefault(mid,dict(attempts=0,successes=0,failures=0))
        for rule in spec['rules']:
            if (period-1)%rule.get('period',1):continue
            rec={'id':'mechanism:'+mid,'period':w['period']}
            for k,a in sorted(w['actors'].items()):
                if not api.live(a):continue
                # Separate RNG stream per actor/rule: skipping ineligible actors
                # doesn't change unrelated actors' draws.
                if a['hours']<rule.get('hours',0) or api.amount(w,k)<rule.get('cents',0):continue
                vals=[(causal_rules.read(w,rec,{}, {},api,k,c['field']),c) for c in rule['conditions']]
                if any(v is None or not causal_rules.CMP[c['op']](v,c['value']) for v,c in vals):continue
                rng=api.rng(w,f'mechanism:{mid}:{rule["id"]}:{period}:{k}')
                if rng.random()>=rule.get('probability',1):continue
                peers=[j for j in w['neighbors'].get(k,[]) if j!=k and api.live(w['actors'][j]) and
                       w['actors'][j]['location']==a['location'] and w['ties'].get(j+':'+k,{}).get('trust',0)>=.4]
                peer=rng.choice(sorted(peers)) if peers else None
                cents=rule.get('cents',0);hours=rule.get('hours',0)
                if cents and not api.pay(w,k,api.BG,cents,'機構試行:'+mid):continue
                a['hours']-=hours
                mags=[causal_rules.effect(w,rec,{}, {},api,k,peer,ef) for ef in rule['effects']]
                ok=mags[rule['outcome']['effect']]>=rule['outcome']['minimum']-1e-9
                stats['attempts']+=1;stats['successes']+=int(ok);stats['failures']+=int(not ok)
                api.log(w,'mechanism_outcome',actor=k,peer=peer,mechanism=mid,rule=rule['id'],
                        source_innovation=entry['source']['innovation'],conditions=[dict(field=c['field'],value=v) for v,c in vals],
                        hours=hours,cents=cents,magnitudes=mags,achieved=ok)

def observe_event(w,api,event):
    """Rare real outcomes can seed social pressure without external authorship."""
    import dynamics,phenomena,event_identity
    kind=event['kind'];k=event.get('actor')
    actors=w['actors'];a=actors.get(k,{})
    if kind=='death':
        k=a.get('spouse')
        if k not in actors or not api.live(actors[k]):return
    elif not a or not api.live(a):
        return
    if kind=='mining_upgrade' and not event.get('success'):return
    rate,vec={
        'death':(.20,{'rest':.4,'social':.3,'drive':-.3}),
        'contract_defaulted':(.20,{'caution':.6,'friction':.4}),
        'mining_upgrade':(.50,{'explore':.7,'drive':.3}),
        'sale':(.001,{'drive':.3,'social':.1}),
    }[kind]
    source=event_identity.key(event)
    r=api.rng(w,f'experienced-event:{source}:{kind}')
    if r.random()>=rate:return
    amplitude=dynamics.magnitude(r)
    fid=phenomena.seed(w,k,'experienced_event',event['id'],vec,amplitude,channel=kind,identity=source)
    if fid:api.log(w,'phenomenon_seed',actor=k,source=event['id'],source_kind=kind,phenomenon=fid,origin='experienced_event',amplitude=amplitude,_period=event['period'])

def inherit_culture(w,api,k):
    """Partial learning from actual parents, not a copy of a parent's mind."""
    import structural
    a=w['actors'][k];s=a['life'];criteria=structural.state(w)
    for parent in sorted(a.get('parents',[])):
        b=w['actors'].get(parent,{})
        if not b.get('life'):continue
        r=api.rng(w,f'family-learning:{k}:{parent}')
        for claim,belief in sorted(b['life']['beliefs'].items()):
            confidence=belief['confidence']*.55
            if r.random()>=belief['confidence']*.65 or confidence<=s['beliefs'].get(claim,{}).get('confidence',0):continue
            s['beliefs'][claim]=dict(confidence=confidence,source=parent,origin=belief['origin'],stance=belief.get('stance',1.))
            if len(s['beliefs'])>32:del s['beliefs'][min(s['beliefs'],key=lambda c:s['beliefs'][c]['confidence'])]
            if claim in s['beliefs']:api.log(w,'culture_family',actor=k,peer=parent,claim=claim,confidence=confidence)
        for key,value in sorted(criteria['actors'].get(parent,{}).items()):
            if r.random()>=.25:continue
            d=criteria['definitions'][key]
            if structural.adopt(w,api,k,dict(op='define_criterion',key=key,**{f:d[f] for f in ('activity','weight','initial','label')}),'family:'+parent):
                criteria['actors'][k][key]=.5+.55*(value-.5)
                api.log(w,'criterion_family',actor=k,peer=parent,criterion=key,value=criteria['actors'][k][key])
