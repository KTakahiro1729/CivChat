"""Sparse, optional affective concept evolution. Raw emotion rows remain facts."""
from copy import deepcopy
from hashlib import sha256

MAX_KNOWN=16
MAX_INDEX=32
RATES={'emotion':.0001,'norm':.00001}

def enabled(w):
    return w.get('affective_culture',{}).get('version')==1

def configure(w, rates=None):
    if not w.get('emergence_version'):raise ValueError('requires cumulative emergence')
    if enabled(w):return
    rates=dict(RATES,**(rates or {}))
    if set(rates)!=set(RATES) or any(type(v) not in (int,float) or not 0<=v<=1 for v in rates.values()) or sum(rates.values())>1:
        raise ValueError('invalid concept rates')
    w['affective_culture']=dict(version=1,rates=rates,definitions={},people={},memory={})
    # One-time migration on a new branch; no historical draws or new events.
    # Streaming form (U19-i I3): actors are indexed one at a time and
    # released again when the records object supports it (the lazy
    # store). The index is built from (actor, row position) only, so
    # the result is identical to the conventional full scan.
    records=w.get('emotion_records',{})
    release=getattr(records,'release',None)
    for k,rows in records.items():
        for i,row in enumerate(rows):index(w,k,i,row)
        if release is not None:release(k)

def index(w,k,i,row):
    if row.get('context',{}).get('awareness')=='unverified':return
    by=w['affective_culture']['memory'].setdefault(k,{})
    tag=row['emotion'];old=by.get(tag)
    if old is None or row['intensity']>=old[0]:
        by[tag]=[row['intensity'],i]
    if len(by)>MAX_INDEX:
        del by[min(by,key=lambda x:(by[x][0],x))]

def recall(w,k,api,ident):
    """Bounded indexed recall; no scan over a person's historic rows."""
    rows=w.get('emotion_records',{}).get(k,[])
    if not rows:return []
    by=w['affective_culture']['memory'].get(k,{})
    picked=[]
    def add(indices,n):
        for i in indices:
            if 0<=i<len(rows) and i not in picked and rows[i].get('context',{}).get('awareness')!='unverified':
                picked.append(i);n-=1
                if n<=0:break
    add(range(len(rows)-1,max(-1,len(rows)-5),-1),4)
    ranked=[i for _,i in sorted(by.values(),reverse=True)]
    add(ranked,3)
    from emotions import POS,NEG
    last=rows[-1]['emotion']
    same=POS if last in POS else NEG if last in NEG else (last,)
    opposite=NEG if last in POS else POS if last in NEG else ()
    add([i for tag,(_,i) in by.items() if tag in same],2)
    add([i for tag,(_,i) in by.items() if tag in opposite],1)
    r=api.rng(w,'affective-recall:'+ident)
    add(r.sample(range(len(rows)),min(8,len(rows))),2)
    add(range(len(rows)-1,max(-1,len(rows)-25),-1),max(1,12-len(picked)))
    return deepcopy([rows[i] for i in picked[:12]])

def people(w,k):
    return w['affective_culture']['people'].setdefault(k,{})

def learn(w,k,cid,commitment,expectation=0.):
    known=people(w,k)
    if cid in known:return False
    if len(known)>=MAX_KNOWN:return False
    known[cid]=dict(experiences=0,commitment=commitment,expectation=expectation,last=w['period'])
    return True

def view(w,k):
    s=w['affective_culture'];known=s['people'].get(k,{})
    out=[]
    for cid,v in known.items():
        d=s['definitions'][cid]
        public={f:d[f] for f in ('kind','name','channel','parents')}
        if d['origin']==k:public['evidence']=d['evidence'][:]
        if d['kind']=='norm':public.update(practice=d['practice'],stance=d['stance'])
        out.append(dict(id=cid,**public,personal=deepcopy(v)))
    return out

def label(w,api,k,cid,r,period):
    import names,naming,naming_rules
    d=w['affective_culture']['definitions'][cid]
    if d.get('name'):return
    region=w['actors'][k].get('identity',{}).get('culture')
    if region not in names.LIB['regions']:return
    table=naming.table(w,region,names.LIB['regions'][region])
    d['name']=naming_rules.coin(names.LIB,region,r,table)
    d['named_period']=period
    api.log(w,'concept_named',actor=k,concept=cid,name=d['name'],region=region,_period=period)

def observe(w,api,row):
    """New concept candidates come from experienced events, never invented history."""
    if row.get('context',{}).get('awareness')=='unverified':return
    k=row['actor'];s=w['affective_culture'];ctx=row['context'];channel=ctx.get('activity',ctx['kind'])
    tag=row['emotion'];known=s['people'].get(k,{})
    # Recognition is local, conditional on actual experience, not an omniscient global lookup.
    # Order dependence (known behaviour, not an oversight): concepts are
    # scanned in acquisition order (insertion order of `known`), each gets
    # an independent 20% trial, and the loop returns at the first success,
    # so the n-th concept's recognition probability is 0.2 * 0.8**(n-1).
    # Recognition feeds experiences, naming and vector conversion, so the
    # acquisition order leaves a mark on the causal state, not only on
    # the records. Changing this would change trajectories and is a
    # separate design decision, not part of a records fix.
    from affect_dynamics import VECTORS
    for cid,personal in known.items():
        d=s['definitions'][cid]
        if d['channel']!=channel or tag not in d['parents']:continue
        # One match per event, deterministic independent stream.
        key='concept-experience:'+row.get('draw_key',row['id'])+':'+cid
        first=getattr(api,'first_random',None)
        if (first(w,key) if first else api.rng(w,key).random())>=.2:continue
        personal['experiences']+=1
        personal['last']=w['period']
        row['concept_id']=cid
        if d['kind']=='norm':
            # Emotional salience can reinforce or weaken commitment; it is not
            # a truth judgment or guarantee of welfare.
            r=api.rng(w,key+':norm')
            delta=.04 if r.random()<.5 else -.04
            personal['commitment']=max(0.,min(1.,personal['commitment']+delta))
        if not d.get('name') and personal['experiences']>=2:
            label(w,api,k,cid,api.rng(w,key+':name'),row['period'])
        return
    if len(known)>=MAX_KNOWN:return
    # New-concept candidates are built from s['memory'], the per-tag
    # index that keeps only the strongest experience per tag; recall()
    # is not used here. Concept formation therefore sees the single
    # strongest experience per tag, not frequency or recency.
    # Cheap first draw; construct a definition only on an exceptionally rare event.
    key='concept-origin:'+row.get('draw_key',row['id']);first=getattr(api,'first_random',None)
    draw=first(w,key) if first else api.rng(w,key).random()
    rates=s['rates']
    if draw>=rates['emotion']+rates['norm']:return
    candidates=[(t,i) for t,(_,i) in s['memory'].get(k,{}).items() if t!=tag and t in VECTORS]
    if not candidates:return
    r=api.rng(w,key+':detail');other,i=r.choice(candidates)
    # Premise (U19-i design 3.3): actor k's rows were just appended by
    # emotions.observe for this very event, so under the lazy store the
    # actor is already materialized; this indexing never triggers a
    # history-wide load.
    previous=w['emotion_records'][k][i]
    kind='norm' if draw<rates['norm'] else 'emotion'
    if kind=='norm':
        # A norm is grounded in an already held practice belief. No arbitrary
        # ethics/category or positive moral valence is injected.
        beliefs=w['actors'][k].get('life',{}).get('beliefs',{})
        ordinary=w.get('ordinary_norms',{})
        options=[(n,b) for n,b in beliefs.items() if n in ordinary and channel in ordinary[n].get('activities',[ordinary[n].get('activity')])]
        if not options:return
        norm,b=r.choice(options)
    else:norm=None
    cid='C'+sha256(row.get('draw_key',row['id']).encode()).hexdigest()[:24]
    if cid in s['definitions']:return
    d=dict(kind=kind,parents=[tag,other],evidence=[row['id'],previous['id']],
           origin=k,period=row['period'],channel=channel,name=None)
    if kind=='emotion':
        mix=r.uniform(.25,.75)
        d['vector']=[max(-1.,min(1.,mix*x+(1-mix)*y+r.uniform(-.12,.12))) for x,y in zip(VECTORS[tag],VECTORS[other])]
    else:d.update(practice=norm,stance=b.get('stance',1.))
    s['definitions'][cid]=d
    learn(w,k,cid,.3)
    people(w,k)[cid]['experiences']=1
    row['concept_id']=cid
    api.log(w,'concept_created',actor=k,concept=cid,concept_kind=kind,evidence=d['evidence'],_period=row['period'])

def vector(w,row,base):
    cid=row.get('concept_id')
    if not cid or not enabled(w):return base
    return w['affective_culture']['definitions'][cid].get('vector',base)

def contact(w,api,k,j):
    """Only actual accepted contacts transmit named knowledge, not private feeling.

    Two known behaviours to keep in mind when reading transmission
    counts: (1) each direction draws one concept uniformly from the
    holder's whole set, and an unnamed draw ends that direction, so
    unnamed holdings consume transmission bandwidth (with trust 1.0
    the success rate is .15 with one named concept, .15/4 with three
    additional unnamed ones); (2) the two directions are processed
    sequentially without a pre-contact freeze, unlike affect
    contagion, so what the first direction teaches can shift the
    second direction's draw and updates within the same encounter.
    """
    s=w['affective_culture']
    for a,b in ((k,j),(j,k)):
        if not s['people'].get(b):continue
        r=api.rng(w,api.stream_key(w,'concept-contact',a,b))
        cid=r.choice(sorted(s['people'][b]));d=s['definitions'][cid]
        if not d.get('name'):continue
        t=w['ties'].get(a+':'+b,{})
        if r.random()>=.15*t.get('trust',0):continue
        source=s['people'][b][cid]
        if learn(w,a,cid,.1,source['commitment']*.4):
            api.log(w,'concept_learned',actor=a,peer=b,concept=cid)
        elif cid in s['people'].get(a,{}):
            current=s['people'][a][cid]
            current['expectation']+=.1*(source['commitment']-current['expectation'])
            current['last']=w['period']

def inherit(w,api,k):
    s=w['affective_culture']
    for parent in sorted(w['actors'][k].get('parents',[])):
        for cid,v in sorted(s['people'].get(parent,{}).items()):
            if not s['definitions'][cid].get('name'):continue
            key=f'concept-inherit:{k}:{parent}:{cid}'
            if api.rng(w,key).random()<.3 and learn(w,k,cid,.5*v['commitment'],.5*v['expectation']):
                api.log(w,'concept_inherited',actor=k,peer=parent,concept=cid)

def norm_bias(w,k,activity):
    s=w['affective_culture'];known=s['people'].get(k,{})
    if not known:return 0.
    v=sum(.06*d['stance']*(p['commitment']+.5*p['expectation'])
          for cid,p in known.items() if (d:=s['definitions'][cid])['kind']=='norm' and d['channel']==activity)
    return max(-.12,min(.12,v))

def season(w,api):
    # Only holders of concepts are evaluated. Definitions survive even without
    # holders, so historical records remain interpretable.
    s=w['affective_culture']
    for k,known in list(s['people'].items()):
        if not api.live(w['actors'][k]):
            del s['people'][k]
            continue
        for cid,v in list(known.items()):
            if w['period']-v['last']<4:continue
            v['commitment']*=.97;v['expectation']*=.97
            if max(v['commitment'],v['expectation'])<.04:
                del known[cid]
                api.log(w,'concept_forgotten',actor=k,concept=cid)
        if not known:del s['people'][k]
