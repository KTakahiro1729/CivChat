"""Experimental local persistence and causal derivation of unnamed material effects."""
import hashlib
import json
from copy import deepcopy
from deferred_probability import keyed_rng

FIELD='opaque_dynamics'
VERSION=1
LIMIT=1000
MIN_BPS=50
MAX_DEPTH=3


def enabled(w):return FIELD in w


def configure(w):
    if enabled(w):raise ValueError('opaque dynamics already enabled')
    if w['period']%4 or w['phase']!='ready':raise ValueError('enable at an annual boundary')
    import causal_opportunities as opaque
    if not opaque.enabled(w):opaque.configure(w)
    w[FIELD]=dict(version=VERSION,origin=w['period'],lineage={},
                   active={r:{} for r in w['regions']})


def _id(*parts):
    return 'OP:'+hashlib.sha256(json.dumps(parts,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def _rng(w,id,period,domain):
    return keyed_rng('opaque-dynamics-v1',w['seed'],id,period,domain)


def shortage(w,region,commodity):
    import material_economy as material
    if material.enabled(w):
        past=w[material.FIELD]['quarters']
        if not past:return 0.
        flow=past[-1]['regions'][region]['commodities'][commodity]
        return flow['unmet']/flow['demand'] if flow['demand'] else 0.
    past=w.get('market_history',[])
    if not past:return 0.
    flow=past[-1].get(region,{}).get('real_flows',{}).get(commodity,{})
    unmet=max(0,flow.get('unmet',0));served=max(0,flow.get('consumed',0))
    return unmet/(unmet+served) if unmet+served else 0.


def _create(w,api,region,commodity,bps,parents,reason,depth,last_delta=0,last_event=None,evidence=None):
    state=w[FIELD];period=w['period']+1
    id=_id(w['seed'],state['origin'],region,period,reason,parents)
    if id in state['lineage']:raise ValueError('duplicate opaque phenomenon')
    source=dict(id=id,region=region,commodity=commodity,created=period,
                parents=list(parents),reason=reason,depth=depth,initial_bps=bps,evidence=evidence or {})
    event=api.log(w,'opaque_phenomenon_created',phenomenon=id,region=region,commodity=commodity,
                  parents=list(parents),reason=reason,depth=depth,bps=bps,evidence=source['evidence'])
    source['event_id']=event['id'];state['lineage'][id]=source
    state['active'][region][id]=dict(bps=bps,uses=int(last_delta!=0),last_delta=last_delta,
        last_event=last_event,spawned=False)
    return id


def seed(w,api,region,record):
    """Only realized root effects become candidates for persistence."""
    if not enabled(w) or not record['delta']:return None
    bps=record['after_bps']-record['before_bps']
    if abs(bps)<MIN_BPS:return None
    return _create(w,api,region,record['commodity'],bps,[record['id']],'root',0,
                   record['delta'],record['event_id'],{'root_event':record['event_id']})


def _descendants(w,api,region,prior):
    """Derive from last season's realized effects, before this season's transitions.

    One descendant per primary parent; two-parent coupling requires a realized,
    same-sign fuel and goods effect. Scarcity response is contingent on unmet
    demand and may reinforce or oppose the parent. Never reads semantic labels.

    Declared split of roles: the *trigger* is the realized effect
    (a parent with last_delta == 0 never derives), but the
    descendant's *magnitude* is computed from the latent bps
    coefficients of the parents, not from the realized deltas.
    A descendant coefficient can therefore exceed the parent's
    realized, cap-suppressed delta; that is the latent-mechanism
    model, stated here so the two quantities are not conflated.
    """
    s=w[FIELD];period=w['period']+1;lineage=s['lineage'];active=s['active'][region]
    # One best eligible fuel cause per sign; no cross-product of active phenomena.
    best_fuel={}
    for key,previous in prior.items():
        src=lineage[key]
        if src['commodity']!='fuel' or src['depth']>=MAX_DEPTH or not previous['last_delta']:continue
        sign=previous['last_delta']>0
        best=best_fuel.get(sign)
        if best is None or (-abs(previous['bps']),key)<(-abs(prior[best]['bps']),best):
            best_fuel[sign]=key
    for id,row in prior.items():
        src=lineage[id];kind=src['commodity'];depth=src['depth']
        if row['spawned'] or not row['last_delta'] or depth>=MAX_DEPTH:continue
        rng=_rng(w,id,period,'derive');pressure=shortage(w,region,kind)
        peer=best_fuel.get(row['last_delta']>0) if kind=='goods' else None
        if peer is not None:
            magnitude=min(abs(row['bps']),abs(prior[peer]['bps']))//2
            if magnitude>=MIN_BPS and rng.random()<.35:
                bps=magnitude if row['bps']>0 else -magnitude
                _create(w,api,region,kind,bps,[id,peer],'input_coupling',
                        1+max(depth,lineage[peer]['depth']),evidence={'parent_events':[row['last_event'],prior[peer]['last_event']]})
                active[id]['spawned']=True
                continue
        if row['last_delta']<0 and pressure>=.05 and rng.random()<.4*pressure:
            magnitude=max(MIN_BPS,abs(row['bps'])//2)
            bps=magnitude if rng.random()<.65 else -magnitude
            _create(w,api,region,kind,bps,[id],'scarcity_response',depth+1,
                    evidence={'parent_events':[row['last_event']],'prior_shortage':pressure,'prior_period':period-1})
            active[id]['spawned']=True


def apply(w,api,region,production):
    """Realize continuing effects in current production before new root effects."""
    if not enabled(w):return production
    state=w[FIELD];active=state['active'][region];lineage=state['lineage'];period=w['period']+1
    # Frozen membership: a newly generated descendant starts next season.
    prior={k:dict(active[k]) for k in sorted(active)}
    _descendants(w,api,region,prior)
    output=dict(production);factors={}
    for id,previous in prior.items():
        src=lineage[id];row=active[id];kind=src['commodity'];bps=previous['bps']
        pressure=shortage(w,region,kind);established=previous['uses']>=3
        # A new descendant receives one trial. Later persistence is contingent
        # on prior realized use and regional scarcity; both signs may persist.
        fresh=src['reason']!='root' and previous['last_event'] is None
        probability=min(.95,(.85 if established else .55)+.20*pressure)
        if previous['last_delta']==0 and not fresh:probability*=.5
        if abs(bps)<MIN_BPS or (not fresh and _rng(w,id,period,'retain').random()>=probability):
            api.log(w,'opaque_phenomenon_ended',phenomenon=id,region=region,commodity=kind,
                    prior_event=previous['last_event'],prior_bps=bps,retention_probability=probability)
            del active[id]
            continue
        old=factors.get(kind,0);new=max(-LIMIT,min(LIMIT,old+bps));base=production[kind]
        before=output[kind];after=(base*(10000+new)+5000)//10000
        factors[kind]=new;output[kind]=after
        event=api.log(w,'opaque_phenomenon_effect',phenomenon=id,region=region,commodity=kind,
                      prior_event=previous['last_event'],baseline=base,before=before,after=after,
                      delta=after-before,requested_bps=bps,before_bps=old,after_bps=new,
                      shortage=pressure,retention_probability=probability,established=established,
                      **({'unit':'commodity_provision_v1'} if 'material_economy' in w else {}))
        row.update(bps=round(bps*(.97 if established else .85)),uses=previous['uses']+int(after!=before),
                   last_delta=after-before,last_event=event['id'])
    return output


def detail(w,id):
    """Return the causal ancestor DAG, with actual root records, not inferred meanings."""
    import causal_opportunities as opaque
    state=w[FIELD];lineage=state['lineage'];records={};stack=[id]
    if id not in lineage:raise ValueError('unknown opaque phenomenon')
    while stack:
        k=stack.pop()
        if k in records:continue
        if k in lineage:
            src=lineage[k];records[k]=deepcopy(src);stack.extend(src['parents'])
        else:
            source=opaque.get(w,k)
            if source is None:raise ValueError('missing root opportunity')
            records[k]=deepcopy(source)
    region=lineage[id]['region']
    return dict(id=id,ancestors=records,active=deepcopy(state['active'][region].get(id)),
                interpretations=deepcopy(w.get('opaque_interpretations',{}).get(id,{})))


def audit(w,full=False):
    """Scope of this audit (declared): for roots, full=True
    cross-checks the originating opportunity record (event_id,
    bps, delta). For descendants (input_coupling /
    scarcity_response) it checks parent existence, region,
    commodity, depth, period ordering and that parent event ids
    fall before the descendant's event; it does NOT verify that a
    parent event is this phenomenon's own event, that the parent's
    realized effect was nonzero or of matching sign at derivation
    time, or replay the derivation's random draws. Genealogy
    claims beyond structural consistency need another audit."""
    if not enabled(w):return
    import causal_opportunities as opaque
    s=w[FIELD];p=w['period'];lineage=s['lineage']
    assert s['version']==VERSION and opaque.enabled(w)
    assert w[opaque.FIELD]['origin']<=s['origin']<=p and s['origin']%4==0
    assert set(s['active'])==set(w['regions'])
    for r,items in s['active'].items():
        for id,row in items.items():
            src=lineage[id]
            assert src['region']==r and src['created']<=p and abs(row['bps'])<=800
            assert row['uses']>=0 and (row['last_event'] is None or 0<row['last_event']<=w['event_seq'])
    if full:
        for id,src in lineage.items():
            assert id==src['id']==_id(w['seed'],s['origin'],src['region'],src['created'],src['reason'],src['parents'])
            assert s['origin']<src['created']<=p and 0<=src['depth']<=MAX_DEPTH and 0<src['event_id']<=w['event_seq']
            assert MIN_BPS<=abs(src['initial_bps'])<=800
            if src['reason']=='root':
                assert src['depth']==0 and len(src['parents'])==1
                r=opaque.get(w,src['parents'][0])
                assert src['evidence']['root_event']==r['event_id'] and src['initial_bps']==r['after_bps']-r['before_bps']
                assert r['period']==src['created'] and r['delta'] and r['region']==src['region'] and r['commodity']==src['commodity']
            else:
                assert src['reason'] in ('input_coupling','scarcity_response')
                assert len(src['parents'])==(2 if src['reason']=='input_coupling' else 1)
                assert len(src['evidence']['parent_events'])==len(src['parents'])
                assert all(0<e<src['event_id'] for e in src['evidence']['parent_events'])
                parents=[lineage[k] for k in src['parents']]
                assert parents[0]['commodity']==src['commodity']
                if src['reason']=='input_coupling':assert src['commodity']=='goods' and parents[1]['commodity']=='fuel'
                else:assert .05<=src['evidence']['prior_shortage']<=1 and src['evidence']['prior_period']==src['created']-1
                assert all(x['created']<src['created'] and x['region']==src['region'] for x in parents)
                assert src['depth']==max(x['depth'] for x in parents)+1
