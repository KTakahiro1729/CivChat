"""Bounded, non-narrative affective mechanics with quarterly and opportunity decay.
Optional traces link major affect updates to their triggering emotion events.
"""
from collections import Counter
from copy import deepcopy

VERSION=1
# Coordinates: outward engagement, activation, exploration, concentration,
# caution, withdrawal/rest, interpersonal friction. Engineering assumptions.
DIMS=('social','drive','explore','focus','caution','rest','friction')
VECTORS={
 '喜び':(.65,.55,.35,.10,-.15,-.25,-.20),
 '安堵':(.35,-.15,.05,.40,-.25,.25,-.35),
 '誇らしさ':(.25,.75,.20,.35,-.10,-.25,.10),
 '期待':(.25,.65,.60,.15,-.15,-.25,0),
 '感謝':(.80,.30,.10,.15,.05,-.10,-.30),
 '愛おしさ':(.85,.25,.05,.15,.10,.10,-.40),
 '興奮':(.35,.90,.60,-.35,-.30,-.45,.10),
 '満足':(.30,-.10,.05,.25,.05,.30,-.25),
 '好奇心':(.15,.35,.90,.35,-.10,-.15,0),
 '悲しみ':(-.30,-.65,-.25,-.25,.15,.70,.05),
 '不安':(-.25,.05,-.25,-.40,.85,.35,.15),
 '怒り':(-.35,.65,-.15,-.25,-.20,-.20,.90),
 '悔しさ':(-.10,.40,.25,-.10,.20,.05,.45),
 '恥':(-.65,-.20,-.15,-.25,.55,.55,.10),
 '嫉妬':(-.25,.35,.05,-.20,.25,.10,.55),
 '嫌悪':(-.60,-.10,-.35,.05,.35,.30,.60),
 '孤独':(.45,-.25,-.10,-.25,.10,.40,.10),
 '罪悪感':(.10,-.15,-.10,-.20,.50,.30,-.10),
 '恐れ':(-.55,-.15,-.45,-.35,.90,.55,.20),
 '焦り':(-.10,.65,.15,-.65,-.10,-.45,.30),
 '驚き':(.10,.30,.60,-.35,.20,-.10,.05),
 '困惑':(-.10,-.15,.20,-.50,.45,.25,.10),
 '懐かしさ':(.35,-.15,.10,.10,.05,.35,-.10),
 '虚しさ':(-.40,-.70,-.20,-.30,.10,.55,.10),
 '退屈':(-.10,-.35,.55,-.30,-.05,.25,.10),
 '戸惑い':(-.20,-.15,.20,-.40,.45,.30,.05),
 '切なさ':(.10,-.30,.05,-.20,.15,.40,.05),
 '無関心':(-.50,-.55,-.35,-.25,0,.35,0),
 '親しみ':(.75,.15,.15,.10,-.10,.05,-.30),
 '寂しさ':(.45,-.25,-.10,-.25,.10,.40,.10),
}
ZERO={x:0. for x in DIMS}
def enabled(w):
    return w.get('affect_dynamics_version',0)>=1 and w.get('emotion_version',int(w.get('civil_life_version',0)>=1))>=1
def limit(x,b):return max(-b,min(b,x))
def prob(x):return max(0.,min(1.,x))
def initialize(w):
    if w.get('emotion_version',0)>=1:
        w.setdefault('affect_dynamics_version',VERSION)
        if enabled(w):
            w.setdefault('affect_state',{});w.setdefault('affect_effects',{})
def snapshot(w,k):
    v=own(w,k)
    if w.get('mourning',{}).get(k):
        import bereavement
        m=bereavement.vector(w,k)
        if m:v={d:limit(v[d]+m[d],1.) for d in DIMS}
    return v
def own(w,k):
    if not enabled(w):return ZERO.copy()
    x=w.get('affect_state',{}).get(k)
    if not x:return ZERO.copy()
    decay=x.get('decay',.48)**max(0,w['period']-x['last_period'])
    return {d:x['vector'][d]*decay for d in DIMS}
def sources(w,k):
    return list(w.get('affect_state',{}).get(k,{}).get('recent',[])) if enabled(w) else []
def ingest(w,row):
    if not enabled(w) or row.get('context',{}).get('awareness')=='unverified':return
    k=row['actor'];v=own(w,k);old=w.setdefault('affect_state',{}).get(k,{})
    # Pre-update vector, kept only for the change trace below. The causal
    # update keeps using v (which the rapid-suppression branch may rewrite);
    # the trace must diff against this pre-update value so that suppression
    # itself is recorded as part of the change instead of dropping out.
    v_before=v
    # No semantic link to the triggering event or its participants. Opposite
    # feelings can cancel; intensity scales influence, not certainty.
    # M2 readout connection (2026-12-20): in a world carrying the
    # emotion_m2_readout switch, the bearer's evolved M2 row (as
    # written by inheritance / hybridization in emotion_evolution)
    # replaces the species vector below as the base coefficient.
    # The readout is a pure read (no RNG, no row creation); bearers
    # without a row, labels the row does not carry, and malformed
    # row vectors keep the species vector. The concept correction
    # further below applies on top of the readout base exactly as
    # it applied on top of the species vector. Without the switch
    # key this branch is never entered and the readout function is
    # never called. The lazy import mirrors emotions.observe: the
    # evolution module already imports this one at its top level.
    coeff=None
    if w.get('emotion_m2_readout'):
        import emotion_evolution as _ee
        coeff=_ee.m2_vector(w,k,row['emotion'])
    if coeff is None:coeff=VECTORS[row['emotion']]
    gain=.60*row['intensity']
    if row.get('concept_id'):
        import affective_culture
        coeff=affective_culture.vector(w,row,coeff)
    if w.get('attribution_version',1):
        import attribution
        attribution.ingest(w,row,coeff)
    decay=.48
    if w.get('social_dynamics_version'):
        import engine,phenomena
        r=engine.rng(w,'personal-affect:'+str(row.get('draw_key',row['id'])))
        alignment=sum(v[d]*c for d,c in zip(DIMS,coeff))/max(1.,sum(abs(c) for c in coeff))
        # Similar experiences reinforce attention, contradictory ones may
        # rapidly suppress it. Count distinct events, not arbitrary loop ticks.
        gain*=max(.35,1.+.85*alignment)
        if r.random()<.035:
            v={d:x*r.uniform(.03,.30) for d,x in v.items()}
        decay=max(.14,min(.93,.48+.24*alignment+r.uniform(-.18,.18)))
        if w.get('adaptive_version'):
            import dynamics
            rr=engine.rng(w,'affect-nonlinear:'+str(row.get('draw_key',row['id'])))
            peak=max(abs(x) for x in v.values())
            strength=dynamics.response(rr,peak,gain,0.15,alignment*.04)
            gain=min(1.5,gain*(.65+strength))
    w['affect_state'][k]=dict(vector={d:limit(v[d]+gain*c,1.) for d,c in zip(DIMS,coeff)},last_period=w['period'],recent=(old.get('recent',[])+[row['id']])[-8:])
    if w.get('social_dynamics_version'):
        w['affect_state'][k]['decay']=decay
        phenomena.affect_source(w,row,coeff,engine)
    if w.get('affect_trace_version',0)>=1:
        new=w['affect_state'][k]['vector']
        diffs=[abs(new[d]-v_before[d]) for d in DIMS]
        delta=max(diffs)
        cfg=w.get('affect_trace')
        threshold=cfg.get('threshold',0.2) if isinstance(cfg,dict) else 0.2
        if delta>=threshold:
            w.setdefault('affect_traces',{}).setdefault(str(w['period']+1),[]).append(
                dict(actor=k,row=row['id'],event_id=row.get('event_id'),emotion=row['emotion'],
                     intensity=row['intensity'],delta=round(delta,4),dim=DIMS[diffs.index(delta)]))
def actor_traces(w,k):
    """Chronological major-update traces for one actor (read-only reconstruction)."""
    out=[]
    traces=w.get('affect_traces',{})
    for p in sorted(traces,key=int):
        for rec in traces[p]:
            if rec.get('actor')==k:out.append((int(p),rec))
    return out
def consume(w,k):
    # Once per actual decision opportunity, not once per candidate considered.
    if not enabled(w) or k not in w.get('affect_state',{}):return
    s=w['affect_state'][k];v=own(w,k)
    retention=(.82+.15*s.get('decay',.48)) if w.get('social_dynamics_version') else .91
    s['vector']={d:retention*v[d] for d in DIMS};s['last_period']=w['period']
    if max(abs(x) for x in s['vector'].values())<.005:w['affect_state'].pop(k,None)
def activity_bias(v,name):
    if name in ('social','family','care','aid','civic','negotiation'):
        f=.12*v['social']+.035*v['drive']-.05*v['caution']-.035*v['friction']
    elif name in ('research','learn','create','publication','training'):
        f=.10*v['explore']+.075*v['drive']+.025*v['focus']-.035*v['rest']
    elif name in ('travel','trade','investment'):
        f=.08*v['explore']+.05*v['drive']-.09*v['caution']
    elif name=='rest':f=.15*v['rest']-.06*v['drive']
    else:f=.075*v['drive']+.025*v['focus']-.045*v['rest']
    return limit(f,.18)
def goal_bias(v,goal):
    if goal=='security':f=.12*v['caution']+.045*v['drive']
    elif goal=='belonging':f=.14*v['social']-.035*v['friction']
    elif goal=='curiosity':f=.13*v['explore']+.035*v['drive']
    elif goal=='expression':f=.075*v['explore']+.085*v['drive']
    elif goal=='rest':f=.14*v['rest']-.05*v['drive']
    else:f=0
    return limit(f,.18)
def acceptance_bias(v):
    return limit(.13*v['social']-.085*v['caution']-.09*v['friction'],.18)
def performance_bias(v,name):
    # A small temporary execution effect; no intrinsic learning-rate change.
    return limit(.055*v['focus']+.025*v['drive']-.018*v['rest'],.08)
def _sample_draw(w,kind,n):
    # Deterministic draw for sample retention, keyed off the world seed
    # in its own key space: it consumes none of the causal RNG streams.
    import hashlib
    key=f"{w.get('seed')}:affect-sample:{w['period']}:{kind}:{n}"
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:8],'big')/2**64
def record(w,k,kind,before,after,source_ids=None,**detail):
    """Record one affect effect under kind.

    counts[kind] counts record() calls, i.e. field updates, not
    encounters or cases: a single encounter can record several kinds
    or fields (see relationship()). Read counts as update counts.
    samples[kind] keeps up to 8 cases per period by reservoir
    sampling over the period's call sequence, so the kept cases are
    not fixed to the first callers of the period.
    """
    if not enabled(w) or before==after:return
    p=str(w['period']+1);b=w.setdefault('affect_effects',{}).setdefault(p,dict(counts={},samples={}))
    b['counts'][kind]=b['counts'].get(kind,0)+1
    samples=b['samples'].setdefault(kind,[])
    row=dict(actor=k,kind=kind,before=before,after=after,affect=list(sources(w,k) if source_ids is None else source_ids),**detail)
    if len(samples)<8:samples.append(row)
    else:
        j=int(_sample_draw(w,kind,b['counts'][kind])*b['counts'][kind])
        if j<8:samples[j]=row
def relationship(w,k,j,other,source_ids,accepted,api):
    # Directed reactions to displayed conduct during a real encounter, never
    # retroactively assigning an emotion's motive or target.
    if not enabled(w):return
    t=w['ties'][k+':'+j]
    factor=1 if accepted else .35
    for field,delta in (
        ('affinity',factor*(.024*other['social']-.021*other['friction'])),
        ('conflict',factor*(.025*other['friction']-.014*other['social'])),
    ):
        old=t[field];new=api.clamp(old+delta)
        if abs(new-old)<.0001:continue
        t[field]=new;record(w,j,'relationship',round(old,5),round(new,5),peer=k,field=field,accepted=accepted,source_ids=source_ids)
def _thin(rows,cap=8):
    # Evenly spaced thinning: keeps cases from across the whole span
    # instead of the first callers of the first periods.
    if len(rows)<=cap:return rows
    step=len(rows)/cap
    return [rows[int(i*step)] for i in range(cap)]
def report(w,period,span=1):
    counts=Counter();samples={}
    for p in range(max(1,period-span+1),period+1):
        b=w.get('affect_effects',{}).get(str(p),{})
        counts.update(b.get('counts',{}))
        for k,rows in b.get('samples',{}).items():samples.setdefault(k,[]).extend(rows)
    # Active subjects are counted over the union of affect_state and
    # mourning keys: snapshot() adds the mourning vector even when the
    # personal state was consumed away, so a subject carried only by
    # mourning is still affectively active and must be counted.
    subjects=set(w.get('affect_state',{}))|set(w.get('mourning',{}))
    return dict(counts=dict(counts),samples=deepcopy({k:_thin(v) for k,v in samples.items()}),active_subjects=sum(max(abs(x) for x in snapshot(w,k).values())>=.005 for k in subjects if w['actors'].get(k,{}).get('alive',False)))

def decision_snapshots(w,k,activities):
    """Read once during a single decision; never cache across mutations."""
    v=snapshot(w,k)
    if not enabled(w):return [v.copy() for _ in activities]
    import attribution
    bs=attribution.activity_biases(w,k,activities,w['actors'][k]['location'])
    if w.get('social_dynamics_version'):
        import phenomena
        social=phenomena.bias(w,k)
        return [{d:limit(v[d]+b[d]+social[d],1.) for d in DIMS} for b in bs]
    return [{d:limit(v[d]+b[d],1.) for d in DIMS} for b in bs]

def decision_snapshot(w,k,**context):
    v=snapshot(w,k)
    if not enabled(w):return v
    import attribution
    b=attribution.bias(w,k,place=w["actors"][k]["location"],**context)
    if w.get('social_dynamics_version'):
        import phenomena
        social=phenomena.bias(w,k)
        return {d:limit(v[d]+b[d]+social[d],1.) for d in DIMS}
    return {d:limit(v[d]+b[d],1.) for d in DIMS}

def record_snapshots(w):
    """Call at period end before incrementing w['period'] to match season events at w['period']+1.

    This records the observation snapshot (own state plus mourning)
    on purpose. It deliberately differs from decision_snapshot(),
    which additionally folds in attribution and social-phenomena
    biases: the recorded series measures the person's persistent
    affect, not the full input to any single decision. Do not read
    the recorded snapshots as a complete explanation of behaviour.
    """
    if not enabled(w):return
    season=w['period']+1
    rows={}
    for k,a in w['actors'].items():
        if a['type']=='person' and a.get('alive',a.get('active',True)):
            v=snapshot(w,k)
            rows[k]=[round(v[d],4) for d in DIMS]
    w.setdefault('affect_snapshots',{})[str(season)]=rows

def trajectory(w,k):
    history=w.get('affect_snapshots',{})
    return [(int(p),dict(zip(DIMS,history[p][k]))) for p in sorted(history,key=int) if k in history[p]]
