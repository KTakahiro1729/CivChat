"""Version 2: composable state, predicates, effects, and observed outcome checks.
No eval, arbitrary world writes or new money. Python plug-ins remain the escape hatch.

N7 effect vocabulary (next package design section 3.4): resource-denominated
transfers, obligation issuance with a chosen settlement denomination,
claim assignment, and the non-market pool vocabulary. Every N7 form is
gated on the generalized substrate (econ_base, N3): with the substrate
off, the new effects validate but execute as no-ops (magnitude 0). The
world is not unchanged, though: emergence.run still charges the trial
cost (cents to the background sector) and the actor's hours before the
effects run, and still counts attempts/successes/failures and records a
mechanism_outcome event afterwards. Only the effects themselves are
inert without the substrate.
"""
import math
import functional_culture as fc
from copy import deepcopy
import world_laws
import sf_mode
import econ_base
import axiom_records

OPS={'add_state','set_state','adjust_preference','adjust_need','transfer','adjust_trust','research_priority','produce','loan','credit_sale','publish_norm','institution_motion','seed_phenomenon','enable_activity','research_node','cash_loan','define_criterion','adjust_value','adjust_marriage','adjust_naming','set_naming_rule','transfer_resource','transfer_time','assign_claim','pool_contribute','pool_distribute'}
SELECTORS={'origin','members','contacts','site'}
CMP={'>=':lambda x,y:x>=y,'<=':lambda x,y:x<=y,'==':lambda x,y:x==y,'>':lambda x,y:x>y,'<':lambda x,y:x<y}
def number(x):
    return type(x) in (int,float) and math.isfinite(x)
def require(ok,message):
    if not ok:raise ValueError(message)
def validate_settlement_choice(ef):
    """World-independent shape of an N7 denomination choice carried by an
    obligation-issuing effect. Mirrors the contracts layer's choice
    validation; what depends on the world (the in-kind subject object
    existing, the substrate being on) is checked at execution time."""
    import econ_records
    denomination=ef.get('denomination');subject=ef.get('subject')
    if denomination is None:
        require(subject is None,'settlement subject requires a denomination')
        return
    require(denomination in econ_records.DENOMINATIONS,'unknown settlement denomination')
    if denomination=='in_kind':
        require(isinstance(subject,dict) and set(subject)=={'object','units'} and isinstance(subject['object'],str) and bool(subject['object']) and type(subject['units']) is int and subject['units']>=1,'invalid in-kind settlement subject')
    elif denomination=='labor':
        # {hours} alone, or {hours, sector} designating work in one
        # of the five sectors (sectors.SECTORS). The sector names
        # are world-independent, so a saved rule carrying one stays
        # portable; rules saved before the sector existed carry
        # {hours} and validate unchanged.
        import sectors
        require(isinstance(subject,dict) and set(subject) in ({'hours'},{'hours','sector'}) and number(subject['hours']) and subject['hours']>0 and subject.get('sector','services') in sectors.SECTORS,'invalid labor settlement subject')
    else:
        require(subject is None,'currency/medium denominations take no subject')
def validate_pool_item(item):
    """A pool contribution/distribution names a typed quantity: currency
    cents, labour hours, or units of an object kind. Object kinds, not
    object ids, so a specification stays portable across worlds."""
    require(isinstance(item,dict),'pool item required')
    kind=item.get('type')
    if kind=='currency':
        require(set(item)=={'type','cents'} and type(item['cents']) is int and item['cents']>0,'invalid pool currency item')
    elif kind=='time':
        require(set(item)=={'type','hours'} and number(item['hours']) and item['hours']>0,'invalid pool time item')
    elif kind=='object':
        require(set(item)=={'type','kind','units'} and isinstance(item['kind'],str) and bool(item['kind']) and type(item['units']) is int and 1<=item['units']<=10,'invalid pool object item')
    else:
        require(False,'unknown pool item type')
def validate(spec):
    require(isinstance(spec,dict) and spec.get('schema')==2,'schema 2 required')
    require(set(spec)<={'schema','state','rules','requires'},'unknown spec key')
    fields=spec.get('state',{})
    require(isinstance(fields,dict),'state mapping required')
    for k,f in fields.items():
        require(isinstance(k,str) and k.isidentifier() and isinstance(f,dict),'invalid state field')
        require(set(f)=={'initial','min','max','scope'} and f['scope'] in ('rule','actor'),'invalid state scope')
        require(all(number(f[x]) for x in ('initial','min','max')) and f['min']<=f['initial']<=f['max'],'invalid state bounds')
    deps=spec.get('requires',[])
    require(isinstance(deps,list) and len(set(deps))==len(deps) and all(isinstance(x,str) and ':' in x for x in deps),'invalid dependencies')
    rules=spec.get('rules')
    require(isinstance(rules,list) and bool(rules),'rules missing')
    ids=set()
    for r in rules:
        require(set(r)<={'id','selector','period','probability','hours','cents','conditions','effects','outcome','limit','adoption','description','artifact_inputs','atomic','required_effects'},'unknown rule field')
        if 'atomic' in r:require(type(r['atomic']) is bool,'invalid atomic flag')
        if 'required_effects' in r:require(isinstance(r['required_effects'],list) and all(type(i) is int for i in r['required_effects']),'invalid required effects')
        require(isinstance(r.get('id'),str) and r['id'] not in ids,'duplicate rule id')
        ids.add(r['id'])
        require(r.get('selector') in SELECTORS,'invalid selector')
        require(type(r.get('period',1)) is int and r.get('period',1)>=1,'invalid interval')
        require(number(r.get('probability',1)) and 0<=r.get('probability',1)<=1,'invalid probability')
        require(type(r.get('limit',1)) is int and 1<=r.get('limit',1)<=500,'invalid limit')
        require(type(r.get('hours',0)) is int and r.get('hours',0)>=0 and type(r.get('cents',0)) is int and r.get('cents',0)>=0,'invalid costs')
        if 'adoption' in r:require(number(r['adoption']) and 0<=r['adoption']<=1,'invalid adoption')
        fc.validate_inputs(r.get('artifact_inputs',[]))
        for c in r.get('conditions',[]):
            require(set(c)=={'field','op','value'} and c['op'] in CMP and number(c['value']),'invalid predicate')
            ref=c['field'];require(isinstance(ref,str) and (ref in ('cash','hours','arrears','age','period')+world_laws.FIELDS or ref.startswith(('preference:','need:','skill:','state:','dependency:','artifact:','belief:'))),'invalid predicate field')
            if ref.startswith('state:'):require(ref[6:] in fields,'unknown field')
            if ref.startswith('dependency:'):
                parts=ref.split(':');require(len(parts)==4 and bool(parts[3]) and ':'.join(parts[1:3]) in deps,'dependency must be declared')
            if ref.startswith('artifact:'):
                parts=ref.split(':');require(len(parts)==3 and ':'.join(parts[1:]) in deps,'artifact dependency must be declared')
        effects=r.get('effects')
        require(isinstance(effects,list) and bool(effects),'empty effects')
        for ef in effects:
            op=ef.get('op');require(op in OPS,'unknown effect')
            if op in ('add_state','set_state'):
                require(set(ef)=={'op','field','value'} and ef['field'] in fields and number(ef['value']),'invalid state effect')
            elif op in ('adjust_preference','adjust_need'):
                require(set(ef)=={'op','field','value'} and isinstance(ef['field'],str) and number(ef['value']) and abs(ef['value'])<=1,'invalid adjustment')
            elif op=='define_criterion':
                import structural
                structural.validate(ef)
            elif op=='adjust_value':
                require(set(ef)=={'op','field','value'} and ef['field'] in ('security','belonging','curiosity','expression','rest') and number(ef['value']) and abs(ef['value'])<=1,'invalid value adjustment')
            elif op=='adjust_trust':
                require(set(ef)=={'op','value'} and number(ef['value']) and abs(ef['value'])<=1,'invalid trust')
            elif op=='adjust_marriage':
                require(set(ef)=={'op','field','value'} and ef['field'] in ('trust','rate') and number(ef['value']) and abs(ef['value'])<=.1,'invalid marriage adjustment')
            elif op=='adjust_naming':
                require(set(ef)=={'op','field','value'} and ef['field'] in ('kin','fashion','faith','inherit','coin','drift','house') and number(ef['value']) and abs(ef['value'])<=.2,'invalid naming adjustment')
            elif op=='set_naming_rule':
                import naming
                require(set(ef)=={'op','rule'} and ef['rule'] in naming.RULES,'invalid naming rule')
            elif op=='transfer':
                require(set(ef)=={'op','cents'} and type(ef['cents']) is int and ef['cents']>0,'invalid transfer')
            elif op=='research_priority':
                require(set(ef)=={'op','axis','value'} and isinstance(ef['axis'],str) and number(ef['value']) and -0.5<=ef['value']<=2,'invalid research priority')
            elif op=='publish_norm':
                require(set(ef)=={'op','claim','confidence','stance'} and isinstance(ef['claim'],str) and bool(ef['claim'].strip()) and number(ef['confidence']) and 0<ef['confidence']<=1 and number(ef['stance']) and -1<=ef['stance']<=1,'invalid cultural claim')
            elif op=='produce':
                require(set(ef)=={'op','kind','topic','units','price'} and isinstance(ef['topic'],str) and type(ef['units']) is int and 1<=ef['units']<=10 and type(ef['price']) is int and ef['price']>=0,'invalid production')
                import reforms
                require(ef['kind'] in reforms.RECIPES,'unknown recipe')
            elif op=='institution_motion':
                require(set(ef)=={'op','group','field','value'} and isinstance(ef['group'],str) and ef['field'] in ('dues','join_trust','vote_threshold','mandate','practice'),'invalid motion')
                require(type(ef['value']) in (str,int,float) and (type(ef['value']) is str or number(ef['value'])),'invalid motion value')
            elif op=='seed_phenomenon':
                import phenomena
                require(set(ef)=={'op','vector','amplitude'} and isinstance(ef['vector'],dict) and bool(ef['vector']) and set(ef['vector'])<=set(phenomena.DIMS),'invalid phenomenon vector')
                require(all(number(x) and abs(x)<=1 for x in ef['vector'].values()) and number(ef['amplitude']) and 0<ef['amplitude']<=.25,'invalid amplitude')
            elif op=='enable_activity':
                import engine
                require(set(ef)=={'op','activity'} and ef['activity'] in engine.LIB and ef['activity'] not in ('production','work'),'unknown optional activity')
            elif op=='research_node':
                import research_graph
                research_graph.validate_node(ef)
            elif op=='transfer_resource':
                require(set(ef)=={'op','kind','units'} and isinstance(ef['kind'],str) and bool(ef['kind']) and type(ef['units']) is int and 1<=ef['units']<=10,'invalid resource transfer')
            elif op=='transfer_time':
                require(set(ef)=={'op','hours'} and number(ef['hours']) and ef['hours']>0,'invalid time transfer')
            elif op=='assign_claim':
                require(set(ef)<={'op','kind'} and ef.get('kind') in (None,'loan','credit_sale','cash_loan'),'invalid claim assignment')
            elif op in ('pool_contribute','pool_distribute'):
                require(set(ef)<={'op','item','mode'},'invalid pool effect')
                if op=='pool_contribute':require('mode' not in ef,'pool contribution has no mode')
                else:require(ef.get('mode','self') in ('self','rotation'),'invalid pool distribution mode')
                validate_pool_item(ef.get('item'))
            elif op=='cash_loan':
                require(set(ef)<={'op','cents','term','denomination','subject'} and type(ef['cents']) is int and ef['cents']>0 and type(ef['term']) is int and 1<=ef['term']<=40,'invalid cash loan')
                validate_settlement_choice(ef)
            else:
                require(set(ef)<={'op','term','denomination','subject'} and type(ef['term']) is int and 1<=ef['term']<=40,'invalid contract')
                if op=='loan':require('denomination' not in ef and 'subject' not in ef,'loans settle in kind; denomination is not a choice')
                else:validate_settlement_choice(ef)
        if 'required_effects' in r:require(all(0<=i<len(effects) for i in r['required_effects']),'required effect out of range')
        oc=r.get('outcome')
        # Outcome must reference a concrete effect; cannot call an attempted action a success.
        require(isinstance(oc,dict) and set(oc)=={'effect','minimum'} and type(oc['effect']) is int and 0<=oc['effect']<len(effects) and number(oc['minimum']) and oc['minimum']>0,'observable outcome required')
    return True

def state_bucket(state,fields,field,k):
    f=fields[field]
    bucket=state.setdefault('values',{}) if f['scope']=='rule' else state.setdefault('actor_values',{}).setdefault(k,{})
    bucket.setdefault(field,f['initial'])
    return bucket

def possessed_artifacts(w,k,innovation):
    """Actual stock, purchased inventory or borrowed equipment, not hearsay.

    Distinct object IDs, not units. No inference from a title or an installed
    rule. Objects created before provenance was enabled remain unclassified.
    """
    a=w['actors'][k];objects=w['objects']
    return sorted({oid for oid in a.get('known_objects',[]) if oid in objects
                   and objects[oid].get('produced_by')==innovation
                   and econ_base.has_holding(w,k,oid)})


def read(w,rec,state,fields,api,k,ref,dependencies=None):
    a=w['actors'][k]
    if ref=='cash':return api.amount(w,k)
    if ref in ('hours','arrears','age'):return a.get(ref,0)
    if ref=='period':return w['period']+1
    if ref in world_laws.FIELDS:return world_laws.read(w,k,ref)
    if ref.startswith('state:'):
        # Reading a condition must not create state (review 209):
        # an uninitialised field reads as its declared initial value
        # without materialising a bucket in the stored state.
        f=ref[6:];spec_f=fields[f]
        if spec_f['scope']=='rule':
            return state.get('values',{}).get(f,spec_f['initial'])
        return state.get('actor_values',{}).get(k,{}).get(f,spec_f['initial'])
    if ref.startswith('dependency:'):
        _,p,actor,f=ref.split(':');key=p+':'+actor
        dep=dependencies.get(key) if dependencies is not None else next((x for x in w.get('innovations',[]) if x['id']==key and x['status']=='implemented'),None)
        if not dep:return None
        dep_state=dep.get('state',{})
        value=dep_state.get('values',{}).get(f)
        if value is None:
            # Actor-scoped dependency state lives under actor_values
            # (review 207): fall back to the referenced actor's
            # bucket, then the reading actor's bucket.
            actor_values=dep_state.get('actor_values',{})
            value=actor_values.get(actor,{}).get(f)
            if value is None:value=actor_values.get(k,{}).get(f)
        return value
    if ref.startswith('artifact:'):
        return len(possessed_artifacts(w,k,ref[9:])) if w.get('artifact_dependency_version') else None
    if ref.startswith('belief:'):
        b=a.get('life',{}).get('beliefs',{}).get(ref[7:])
        return b['confidence']*b.get('stance',1) if b else None
    group,field=ref.split(':',1)
    return (a.get('life',{}).get('needs',{}) if group=='need' else a.get('preferences' if group=='preference' else 'skills',{})).get(field)

def eligible(w,api,k):
    return k in w['actors'] and api.live(w['actors'][k])

def _pool_bucket(state):
    return state.setdefault('pool',{'currency':0,'time':0,'objects':{}})

def _pool_object(w,rec,kind):
    """The pool's stock object for `kind`: an ordinary object under a
    pool topic, so object units in the pool stay inside the object
    ledger (an owner, a nonnegative count) instead of leaving the
    world. The search covers every object, not only the originator's
    holdings (review 212): if the originator dies or the stock is
    transferred, the pool's units stay reachable under their pool
    topic instead of becoming unreachable while the internal pool
    balance still counts them."""
    topic='pool:'+rec['id']
    for oid,o in w['objects'].items():
        if o['kind']==kind and o.get('topic')==topic:return oid
    return None

def _is_pool_object(o):
    return str(o.get('topic','')).startswith('pool:')

def pool_effect(w,rec,state,api,k,ef):
    """Shared-pool vocabulary (design section 3.4, non-market forms).

    The pool is the mechanism's own, kept in its persistent state.
    Currency contributed to the pool sits in a money account named for
    the innovation, exactly like an institution account, so the money
    ledger's conservation is untouched; labour hours are a stored
    credit (a time bank: contributed hours may be drawn in a later
    period); object units sit in a stock object held by the originator.
    Distribution pays the executing actor; with mode 'rotation' only
    the member whose turn it is receives, and the turn advances on a
    successful distribution (rationing by rotation).
    """
    pool=_pool_bucket(state);item=ef['item'];kind=item['type']
    if ef['op']=='pool_contribute':
        if kind=='currency':
            account='pool:'+rec['id'];w['money'].setdefault(account,0)
            if not api.pay(w,k,account,item['cents'],'因果規則プール拠出:'+rec['id']):return 0
            pool['currency']+=item['cents'];return item['cents']
        if kind=='time':
            a=w['actors'][k]
            if a['hours']<item['hours']:return 0
            a['hours']-=item['hours'];pool['time']+=item['hours'];return item['hours']
        a=w['actors'][k];units=item['units']
        # Pool stock itself is never a contribution source (review
        # 211): re-contributing the pool's own object would shrink and
        # re-add the same units while the internal balance grows.
        oid=next((i for i in a['known_objects'] if w['objects'][i]['owner']==k and w['objects'][i]['kind']==item['kind'] and w['objects'][i]['units']>=units and not _is_pool_object(w['objects'][i])),None)
        from_stock=oid is not None
        if oid is None:
            oid=next((i for i in a.get('inventory',{}) if a['inventory'].get(i,0)>=units and w['objects'][i]['kind']==item['kind'] and not _is_pool_object(w['objects'][i])),None)
            if oid is None:return 0
        pid=_pool_object(w,rec,item['kind'])
        if pid is None:pid=api.make(w,rec['actor'],item['kind'],'pool:'+rec['id'],0,0)
        econ_base.record_object_moved(w,oid,pid,units)
        if from_stock:
            w['objects'][oid]['units']-=units
            axiom_records.record_holding(
                w,oid,'owner_stock',k,-units,'other')
        else:
            a['inventory'][oid]-=units
            axiom_records.record_holding(
                w,oid,'inventory',k,-units,'other')
        w['objects'][pid]['units']+=units
        axiom_records.record_holding(
            w,pid,'owner_stock',w['objects'][pid]['owner'],units,'other')
        pool['objects'][item['kind']]=pool['objects'].get(item['kind'],0)+units
        return units
    # Distribution is for pool members (review 213): when the
    # rule's member list is known, a non-member executor receives
    # nothing, in both distribution modes. Direct effect calls
    # without a member list keep the previous behaviour.
    known_members=state.get('members')
    if isinstance(known_members,list) and known_members and k not in known_members:return 0
    if ef.get('mode','self')=='rotation':
        members=state.get('members',[])
        if not members or members[state.get('pool_turn',0)%len(members)]!=k:return 0
    if kind=='currency':
        account='pool:'+rec['id'];cents=item['cents']
        if pool['currency']<cents or w['money'].get(account,0)<cents:return 0
        if not api.pay(w,account,k,cents,'因果規則プール配分:'+rec['id']):return 0
        pool['currency']-=cents;amount=cents
    elif kind=='time':
        if pool['time']<item['hours']:return 0
        pool['time']-=item['hours'];w['actors'][k]['hours']+=item['hours'];amount=item['hours']
    else:
        pid=_pool_object(w,rec,item['kind']);units=item['units']
        if pid is None or pool['objects'].get(item['kind'],0)<units or w['objects'][pid]['units']<units:return 0
        moved=econ_base.transfer_object(w,w['objects'][pid]['owner'],k,pid,units)
        assert moved  # pool stock was checked above
        pool['objects'][item['kind']]-=units;amount=units
    if ef.get('mode','self')=='rotation':state['pool_turn']=state.get('pool_turn',0)+1
    return amount
def effect(w,rec,state,fields,api,k,peer,ef,inputs=()):
    a=w['actors'][k];op=ef['op'];v=ef.get('value')
    if op in ('set_state','add_state'):
        f=ef['field'];bucket=state_bucket(state,fields,f,k);before=bucket[f]
        bucket[f]=max(fields[f]['min'],min(fields[f]['max'],v if op=='set_state' else before+v))
        return abs(bucket[f]-before)
    if op in ('adjust_preference','adjust_need'):
        d=a.get('preferences',{}) if op=='adjust_preference' else a.get('life',{}).get('needs',{})
        f=ef['field']
        if f not in d:return 0
        before=d[f];d[f]=api.clamp(before+v);return abs(d[f]-before)
    if op=='define_criterion':
        import structural
        return structural.adopt(w,api,k,ef,rec['id'])
    if op=='adjust_value':
        import structural
        return structural.adjust_value(w,api,k,ef['field'],v)
    if op=='adjust_trust' and peer:
        t=api.relation(w,k,peer);before=t['trust'];t['trust']=api.clamp(before+v);return abs(t['trust']-before)
    if op=='adjust_marriage':
        import marriage
        return marriage.adjust(w,a['market'],ef['field'],v)
    if op=='adjust_naming':
        import naming,names
        region=a['market'];return naming.adjust(w,region,ef['field'],v,names.LIB['regions'][region])
    if op=='set_naming_rule':
        import naming,names
        region=a['market'];return naming.set_rule(w,region,ef['rule'],names.LIB['regions'][region])
    if op=='transfer' and peer:
        return ef['cents'] if api.pay(w,k,peer,ef['cents'],'因果規則:'+rec['id']) else 0
    if op=='research_priority':
        if not sf_mode.enabled(w):return 0
        lab=w.get('mining_lab',{});axis=ef['axis']
        if k!='09' and k not in w.get('mining_authorized',[]):return 0
        if w.get('social_dynamics_version'):
            import research_graph
            return research_graph.advocate(w,api,k,axis,v)
        if axis not in lab.get('tech',{}):return 0
        d=lab.setdefault('research_priorities',{});old=d.get(axis,0);d[axis]=v;return abs(v-old)
    if op=='publish_norm':
        life=a.get('life')
        if life is None:return 0
        claim=ef['claim'];beliefs=life['beliefs'];old=beliefs.get(claim)
        before=old['confidence'] if old else 0
        if old and old.get('stance',0)*ef['stance']<0 and before>=ef['confidence']:
            # An opposing claim is counter-evidence even when it is
            # weaker than the held belief (review 216): it lowers the
            # held confidence by its own confidence (removing the
            # belief at zero) instead of being discarded outright.
            reduced=max(0.0,before-ef['confidence'])
            if reduced<=0:del beliefs[claim]
            else:beliefs[claim]=dict(old,confidence=reduced)
            return before-reduced
        if before>=ef['confidence']:return 0
        beliefs[claim]=dict(confidence=ef['confidence'],stance=ef['stance'],source=rec['id'],origin=a['identity']['culture'])
        if len(beliefs)>32:del beliefs[min(beliefs,key=lambda c:beliefs[c]['confidence'])]
        if claim not in beliefs:return 0
        if w.get('norm_claims_version',0)>=1:
            # T5: make the claim's causal binding explicit on the
            # record itself. Unbound claims get binding=None -- the
            # visible form of "a record with no effect" (norm_claims).
            import norm_claims
            binding=norm_claims.binding_for(w,claim,ef['stance'])
            beliefs[claim]['binding']=binding
            api.log(w,'culture_norm_created',actor=k,innovation=rec['id'],claim=claim,linked=binding is not None)
        else:
            api.log(w,'culture_norm_created',actor=k,innovation=rec['id'],claim=claim)
        return ef['confidence']-before
    if op=='produce':
        import reforms
        h,c,_=reforms.RECIPES[ef['kind']];n=ef['units']
        if a['hours']<h*n or api.amount(w,k)<c*n:return 0
        if not api.pay(w,k,api.BG,c*n,'因果規則材料:'+rec['id']):return 0
        a['hours']-=h*n
        if w.get('artifact_dependency_version'):
            oid=api.make(w,k,ef['kind'],ef['topic'],n,ef['price'],produced_by=rec['id'])
        else:
            oid=api.make(w,k,ef['kind'],ef['topic'],n,ef['price'])
        fc.produced(w,api,k,oid,rec['id'],inputs)
        return n
    if op=='institution_motion':
        import governance
        return int(governance.propose(w,api,k,ef['group'],ef['field'],ef['value'],rec['id']))
    if op=='seed_phenomenon':
        import phenomena
        token=rec['id']+':'+k
        if not phenomena.enabled(w):return 0
        existing='P'+__import__('hashlib').sha256(('innovation:'+k+':'+token).encode()).hexdigest()[:20]
        if existing in phenomena.state(w)['items']:return 0
        fid=phenomena.seed(w,k,'innovation',token,ef['vector'],ef['amplitude'])
        if fid:api.log(w,'phenomenon_seed',actor=k,phenomenon=fid,source=token,origin='innovation')
        return int(bool(fid))
    if op=='enable_activity':
        if not w.get('social_dynamics_version'):return 0
        activity=ef['activity'];choices=a.setdefault('optional_activities',[])
        if activity in choices or activity in a['special']:return 0
        choices.append(activity);api.log(w,'activity_rule_adopted',actor=k,activity=activity,innovation=rec['id'])
        return 1
    if op=='research_node':
        import research_graph
        return int(research_graph.register_node(w,api,k,ef,rec['id']))
    if op=='transfer_resource' and peer:
        import econ_base
        if not econ_base.enabled(w):return 0
        oid=next((i for i in a['known_objects'] if w['objects'][i]['owner']==k and w['objects'][i]['kind']==ef['kind'] and w['objects'][i]['units']>=ef['units'] and not _is_pool_object(w['objects'][i])),None)
        if oid is None:return 0
        return ef['units'] if econ_base.transfer(w,api,k,peer,{'type':'object','object':oid,'units':ef['units']},'因果規則:'+rec['id']) else 0
    if op=='transfer_time' and peer:
        import econ_base
        if not econ_base.enabled(w):return 0
        return ef['hours'] if econ_base.transfer(w,api,k,peer,econ_base.time_item(ef['hours']),'因果規則:'+rec['id']) else 0
    if op=='assign_claim' and peer:
        import contracts,econ_base
        if not econ_base.enabled(w):return 0
        cid=next((cid for cid,row in w.get('contracts',{}).items() if row['status']=='open' and row['lender']==k and ('kind' not in ef or row['kind']==ef['kind'])),None)
        return int(cid is not None and contracts.assign(w,api,k,peer,cid))
    if op in ('pool_contribute','pool_distribute'):
        import econ_base
        if not econ_base.enabled(w):return 0
        return pool_effect(w,rec,state,api,k,ef)
    if op=='cash_loan' and peer:
        import contracts
        if 'denomination' in ef or 'subject' in ef:
            import econ_base
            if not econ_base.enabled(w):return 0
            if ef.get('denomination')=='in_kind' and ef['subject']['object'] not in w['objects']:return 0
            return int(contracts.cash_loan(w,api,k,peer,ef['cents'],ef['term'],ef.get('denomination'),ef.get('subject')))
        return int(contracts.cash_loan(w,api,k,peer,ef['cents'],ef['term']))
    if op in ('loan','credit_sale') and peer:
        import contracts
        # Pool stock is not the holder's personal asset (review
        # 210): it is never lent or sold on credit as their own.
        goods=[i for i in a['known_objects'] if w['objects'][i]['owner']==k and w['objects'][i]['units']>0 and not _is_pool_object(w['objects'][i]) and (op!='loan' or w['objects'][i]['kind']=='equipment')]
        if not goods:return 0
        if op=='credit_sale' and ('denomination' in ef or 'subject' in ef):
            import econ_base
            if not econ_base.enabled(w):return 0
            if ef.get('denomination')=='in_kind' and ef['subject']['object'] not in w['objects']:return 0
            return int(contracts.issue(w,api,k,peer,goods[0],op,ef['term'],ef.get('denomination'),ef.get('subject')))
        return int(contracts.issue(w,api,k,peer,goods[0],op,ef['term']))
    return 0

class ContactIndex:
    """Dispatch-local bitsets; sorted actor IDs are the bit positions.

    Schema-2 effects do not change actor liveness or location. New relations
    append to the neighbor list, so a changed list length refreshes that row.
    Arbitrary Python hooks must discard this index before reusing it.
    """
    def __init__(self,w,api):
        self.w=w
        self.api=api
        self.ids=sorted(w['actors'])
        self.bits={k:1<<i for i,k in enumerate(self.ids)}
        self.rows={}
        self._dependencies=None

    def dependencies(self):
        if self._dependencies is None:
            self._dependencies={}
            for rec in self.w.get('innovations',[]):
                if rec['status']=='implemented':self._dependencies.setdefault(rec['id'],rec)
        return self._dependencies

    def contacts(self,members):
        actors=self.w['actors'];neighbors=self.w['neighbors'];mask=0
        for k in members:
            adjacent=neighbors.get(k,())
            cached=self.rows.get(k)
            if cached is None or cached[0] is not adjacent or cached[1]!=len(adjacent):
                row=0
                location=actors[k]['location']
                for j in adjacent:
                    if j in actors and self.api.live(actors[j]) and actors[j]['location']==location:
                        row|=self.bits[j]
                cached=(adjacent,len(adjacent),row)
                self.rows[k]=cached
            mask|=cached[2]
        out=[]
        while mask:
            bit=mask&-mask
            out.append(self.ids[bit.bit_length()-1])
            mask^=bit
        return out


def run(w,p,rec,state,api,spec,contact_index=None):
    fields=spec.get('state',{});origin=rec['actor'];period=w['period']+1
    deps=spec.get('requires',[])
    dependencies=contact_index.dependencies() if deps and contact_index is not None else None
    if any((dep not in dependencies if dependencies is not None else not any(x['id']==dep and x['status']=='implemented' for x in w['innovations'])) for dep in deps):return p
    members=state.setdefault('members',[origin] if eligible(w,api,origin) else [])
    members[:]=[k for k in members if eligible(w,api,k)]
    for f,x in fields.items():
        if x['scope']=='rule':state_bucket(state,fields,f,origin)
    for r in spec['rules']:
        # A procedure depending on mining is not attempted or charged in SF-off.
        if not sf_mode.enabled(w) and any(ef['op'] in ('research_priority','research_node') for ef in r['effects']):continue
        if (period-rec['period']-1)%r.get('period',1):continue
        # Declared randomness design (G10): one stream per rule and
        # period, shared by the adoption draws, the pool shuffle,
        # the activation draws and peer choice below. It is
        # separate from daily-life randomness and reproducible,
        # but consumption-position dependent: changing the adoption
        # set shifts the values activation draws see. Comparisons
        # must not assume per-purpose common random numbers here.
        rng=api.rng(w,f"causal:{rec['id']}:{r['id']}:{period}")
        # Contact candidates are needed only for adoption or a contact selector.
        # Keep the original sorted traversal and per-candidate RNG draw order.
        contacts=[]
        if r.get('adoption',0) or r['selector']=='contacts':
            actors=w['actors'];neighbors=w['neighbors']
            contacts=(contact_index.contacts(members) if contact_index is not None else
                      sorted({j for k in members for j in neighbors.get(k,[]) if j in actors and api.live(actors[j]) and actors[j]['location']==actors[k]['location']}))
        if r.get('adoption',0):
            member_set=set(members);ties=w['ties'];neighbors=w['neighbors']
            for j in contacts:
                if j in member_set:continue
                draw=rng.random()
                # Directed tie keys are indexed by engine.relation in neighbors.
                # Include new members immediately, as in the original ordered loop.
                # Non-neighbors contribute zero to the previous max expression.
                trust=max((ties.get(j+':'+k,{}).get('trust',0) for k in neighbors.get(j,[]) if k in member_set),default=0)
                if draw<r['adoption']*trust:
                    members.append(j);member_set.add(j);api.log(w,'innovation_join',actor=j,innovation=rec['id'])
        selector=r['selector']
        pool=([origin] if eligible(w,api,origin) else []) if selector=='origin' else members[:] if selector=='members' else contacts if selector=='contacts' else (w['site_members'].get(w['actors'][origin]['location'],[]) if eligible(w,api,origin) else [])
        pool=sorted(set(k for k in pool if eligible(w,api,k)));rng.shuffle(pool)
        metric=state.setdefault('outcomes',{}).setdefault(r['id'],dict(attempts=0,achieved=0,failed=0,magnitude=0.0))
        # Declared limit semantics (G8): 'limit' caps the shuffled
        # candidate pool taken into the per-candidate checks, not
        # the number of candidates that pass them. Probability,
        # conditions, artifacts, hours and cost are judged inside
        # the loop, so realized attempts are <= limit and
        # candidates that fail a check dilute the rule's firing
        # rate for that period. Read limit as a candidate budget,
        # not as a quota of eligible trials.
        for k in pool[:r.get('limit',1)]:
            a=w['actors'][k]
            if rng.random()>=r.get('probability',1):continue
            values=[(read(w,rec,state,fields,api,k,c['field'],dependencies),c) for c in r.get('conditions',[])]
            if any(v is None or not CMP[c['op']](v,c['value']) for v,c in values):
                if any(c['field'].startswith('artifact:') and (v is None or not CMP[c['op']](v,c['value'])) for v,c in values):
                    metric['artifact_blocked']=metric.get('artifact_blocked',0)+1
                if any(c['field'].startswith('dependency:') and v is None for v,c in values):
                    # A dependency read that came back empty is a
                    # wiring problem (missing dependency or missing
                    # state field, review 208), not an ordinary
                    # unmet condition: count it separately so the
                    # two are distinguishable in the record.
                    metric['dependency_blocked']=metric.get('dependency_blocked',0)+1
                continue
            inputs=()
            if r.get('artifact_inputs'):
                if not fc.enabled(w):continue
                inputs=fc.resolve(w,k,r['artifact_inputs'])
                if inputs is None:
                    metric['blocked_artifact']=metric.get('blocked_artifact',0)+1
                    continue
            hours=r.get('hours',0);cents=r.get('cents',0)
            if a['hours']<hours or api.amount(w,k)<cents:continue
            if cents and not api.pay(w,k,api.BG,cents,'因果規則試行:'+rec['id']):continue
            a['hours']-=hours
            peers=[j for j in w['neighbors'].get(k,[]) if j!=k and eligible(w,api,j) and w['actors'][j]['location']==a['location'] and w['ties'].get(j+':'+k,{}).get('trust',0)>=.4]
            peer=rng.choice(peers) if peers else None
            evidence={c['field'][9:]:possessed_artifacts(w,k,c['field'][9:]) for _,c in values if c['field'].startswith('artifact:')}
            provenance=list(dict.fromkeys([*inputs,*(oid for ids in evidence.values() for oid in ids)]))
            snapshot=None
            if r.get('atomic'):
                snapshot=(deepcopy(w),deepcopy(state))
            magnitude=[effect(w,rec,state,fields,api,k,peer,ef,provenance) for ef in r['effects']]
            # Declared success semantics (G9): the rule's outcome
            # designates ONE effect as its success criterion; only
            # that effect's magnitude is compared with the minimum.
            # The other effects still execute and their state
            # changes stand even when the criterion fails -- they
            # are side effects of the attempt, not conditions of
            # its success. All magnitudes are recorded on the
            # causal_outcome event, so a stricter all-effects
            # judgment can be recomputed from the record.
            # Two declared strengthenings (reviews 214/215): a rule
            # may list 'required_effects' -- effects that must each
            # have produced something for the rule to succeed, so a
            # required effect's failure can no longer be masked by
            # the designated outcome effect -- and may set 'atomic',
            # in which case a failed attempt rolls the world and
            # the rule state back to the snapshot taken above, so
            # one side of an exchange cannot stay committed alone.
            chosen=magnitude[r['outcome']['effect']];ok=chosen>=r['outcome']['minimum']-1e-9
            if ok and r.get('required_effects'):
                ok=all(magnitude[i]>0 for i in r['required_effects'])
            if snapshot is not None and not ok:
                saved_w,saved_state=snapshot
                w.clear();w.update(saved_w)
                state.clear();state.update(saved_state)
                metric=state.setdefault('outcomes',{}).setdefault(r['id'],dict(attempts=0,achieved=0,failed=0,magnitude=0.0))
            metric['attempts']+=1;metric['achieved']+=int(ok);metric['failed']+=int(not ok);metric['magnitude']+=chosen
            state['attempts']=state.get('attempts',0)+1;state['successes']=state.get('successes',0)+int(ok);state['failures']=state.get('failures',0)+int(not ok)
            api.log(w,'causal_outcome',actor=k,innovation=rec['id'],rule=r['id'],peer=peer,magnitudes=magnitude,achieved=ok,**({'dependency_artifacts':evidence} if evidence else {}))
            if inputs:api.log(w,'innovation_artifact_used',actor=k,innovation=rec['id'],rule=r['id'],inputs=list(inputs),achieved=ok)
    return p
