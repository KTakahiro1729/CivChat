"""Opt-in, opaque population opportunities with immutable realized material effects.

A candidate's meaning is NOT part of the execution rule. The first mechanism
is a bounded, signed perturbation of physical food/fuel/goods output at clearing.

Immutability is enforced at the read boundary: get() returns a deep
copy, so a caller cannot rewrite a realized effect through the
returned record (details() likewise copies).

Activation vs. effect: row['activated'] lists every opportunity
whose plan fired, including ones whose realized delta is 0
(baseline 0, rounding, or the cumulative cap already reached).
The effective set -- activations that actually changed output --
is effective_ids() below; counts of 'activated' must not be read
as counts of effects.
"""
from copy import deepcopy
import hashlib
import json
import conditional_history as history
import opaque_dynamics
from deferred_probability import Allocation, keyed_rng, sparse_binomial

FIELD='causal_opportunities'
VERSION=1
ACTIVATION=.02
COMMODITIES=('food','fuel','goods')
LIMIT=2000  # basis points, cumulative in a region/commodity/season


def enabled(w):return FIELD in w


def configure(w):
    if enabled(w):raise ValueError('causal opportunities already enabled')
    if w['period']%4 or w['phase']!='ready':raise ValueError('enable at a completed annual boundary')
    if not history.enabled(w):history.configure(w)
    w[FIELD]=dict(version=VERSION,origin=w['period'],activation=ACTIVATION,records={})


def identifier(key,rank):
    payload=json.dumps([key,rank],ensure_ascii=False,separators=(',',':')).encode()
    return 'CO:'+hashlib.sha256(payload).hexdigest()


def _plan(w,region,opportunity):
    key=history._key(w,region,opportunity['period'],'opportunity')
    count=opportunity['count']
    n=sparse_binomial(count,ACTIVATION,['activation-v1',key])
    ranks=sorted(keyed_rng('activation-ranks-v1',key).sample(range(count),n))
    alloc=Allocation(key,opportunity['exposure'],count)
    for rank in ranks:
        rng=keyed_rng('material-effect-v1',key,rank)
        commodity=rng.choice(COMMODITIES)
        signed=rng.choice((-1,1))*rng.randint(100,800)
        yield dict(id=identifier(key,rank),period=opportunity['period'],region=region,
            candidate_rank=rank,slot=alloc.select(rank),commodity=commodity,
            requested_bps=signed,mechanism='physical_output_v1')


def apply(w,api,region,production):
    """Return bounded physical production by commodity; the money ledger is untouched."""
    if not enabled(w):return production
    state=w[FIELD];period=w['period']+1
    row=w[history.FIELD]['regions'][region]['opportunities'][-1]
    if row['period']!=period or 'activated' in row:raise ValueError('opportunity accounting out of sequence')
    row['activated']=[]
    output=dict(production);factors=dict.fromkeys(COMMODITIES,0)
    for rec in _plan(w,region,row):
        k=rec['commodity'];base=production[k];before=output[k]
        old=factors[k];new=max(-LIMIT,min(LIMIT,old+rec['requested_bps']))
        after=(base*(10000+new)+5000)//10000
        factors[k]=new;output[k]=after
        rec.update(baseline=base,before=before,after=after,delta=after-before,
                   before_bps=old,after_bps=new)
        if rec['id'] in state['records']:raise ValueError('duplicate causal opportunity')
        if 'material_economy' in w:rec['unit']='commodity_provision_v1'
        event=api.log(w,'opaque_material_effect',opportunity=rec['id'],region=region,
                      commodity=k,candidate_rank=rec['candidate_rank'],slot=rec['slot'],
                      mechanism=rec['mechanism'],baseline=base,before=before,after=after,
                      delta=after-before,requested_bps=rec['requested_bps'],
                      before_bps=old,after_bps=new,**({'unit':rec['unit']} if 'unit' in rec else {}))
        rec['event_id']=event['id']
        state['records'][rec['id']]=rec
        row['activated'].append(rec['id'])
        if opaque_dynamics.enabled(w):opaque_dynamics.seed(w,api,region,rec)
    return output


def clear(w,api):
    if not enabled(w):return
    for region,market in w['markets'].items():
        rows=market['industries']
        baseline={kind:rows[kind]['output'] for kind in rows}
        continuing=opaque_dynamics.apply(w,api,region,baseline) if opaque_dynamics.enabled(w) else baseline
        actual=apply(w,api,region,continuing)
        market['output']+=sum(actual.values())-sum(baseline.values())
        for kind,value in actual.items():rows[kind]['output']=value


def get(w,key):
    rec=w.get(FIELD,{}).get('records',{}).get(key)
    return deepcopy(rec) if rec is not None else None


def effective_ids(w,ids):
    """The subset of activated opportunity ids that realized a
    nonzero material delta. Zero-delta activations stay in
    'activated' (the plan fired) but are not effects."""
    records=w.get(FIELD,{}).get('records',{})
    return [key for key in ids if records.get(key,{}).get('delta')]


def details(w,key):
    rec=get(w,key)
    if rec is None:raise ValueError('unknown causal opportunity')
    return dict(record=dict(rec),interpretations=w.get('opaque_interpretations',{}).get(key,{}),
                provenance='executed_model_effect',meaning_authoritative=False)


def audit(w,full=False):
    """Scope of this audit (declared): it verifies the internal
    consistency of the opportunity records -- id reproducibility,
    ranges, arithmetic of before/after/delta, and, with full=True,
    replay of the random plan. It does NOT independently verify
    that a record was reflected in the actual economic state: the
    event_id is range-checked only, and neither the corresponding
    event's kind/content nor the market output is cross-checked.
    Claims beyond record-internal consistency need another audit."""
    if not enabled(w):return
    s=w[FIELD];p=w['period']
    assert history.enabled(w) and s['version']==VERSION and s['activation']==ACTIVATION
    assert w[history.FIELD]['origin']<=s['origin']<=p and s['origin']%4==0
    seen=set()
    for region,row in w[history.FIELD]['regions'].items():
        opps=row['opportunities']
        for o in (opps if full else opps[-1:]):
            if o['period']<=s['origin']:
                assert 'activated' not in o
                continue
            ids=o['activated'];assert len(ids)<=o['count']
            ranks=set();slots=set();factors={};baselines={}
            for key in ids:
                rec=s['records'][key];commodity=rec['commodity'];base=rec['baseline']
                assert commodity in COMMODITIES and rec['mechanism']=='physical_output_v1'
                assert rec['id']==key and rec['region']==region and rec['period']==o['period']
                assert key==identifier(history._key(w,region,o['period'],'opportunity'),rec['candidate_rank'])
                assert 0<=rec['candidate_rank']<o['count'] and 0<=rec['slot']<o['exposure']
                assert key not in seen and rec['candidate_rank'] not in ranks and rec['slot'] not in slots
                seen.add(key);ranks.add(rec['candidate_rank']);slots.add(rec['slot'])
                assert 100<=abs(rec['requested_bps'])<=800 and 0<rec['event_id']<=w['event_seq']
                old=factors.get(commodity,0);new=max(-LIMIT,min(LIMIT,old+rec['requested_bps']))
                assert base>=0 and base==baselines.setdefault(commodity,base)
                assert rec['before_bps']==old and rec['after_bps']==new
                assert rec['before']==(base*(10000+old)+5000)//10000
                assert rec['after']==(base*(10000+new)+5000)//10000 and rec['delta']==rec['after']-rec['before']
                factors[commodity]=new
            if full:
                plan=list(_plan(w,region,o))
                assert [r['id'] for r in plan]==ids
                assert all(all(s['records'][r['id']][k]==v for k,v in r.items()) for r in plan)
    if full:assert seen==set(s['records'])
