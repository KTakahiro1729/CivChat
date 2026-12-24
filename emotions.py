"""Sparse affect observations. No narrative interpretation.

These records are not passive observations: observe() generates the
emotion rows (rate draw, category draw, intensity draw) and feeds
them into affect_dynamics.ingest, which updates the causal affect
state. Changing a generation rate therefore changes both the record
density and the causal input; do not interpret a rate as a purely
observational sampling parameter.
"""
from collections import Counter
from copy import deepcopy
from functools import lru_cache
import math
import affect_dynamics as dynamics

VERSION=1
# Contextual base rates per opportunity, not probabilities of human emotions.
# Both pleasant/unpleasant and mixed reactions are ordinary in some contexts.
POS=('喜び','安堵','誇らしさ','期待','感謝','愛おしさ','興奮','満足','好奇心')
NEG=('悲しみ','不安','怒り','悔しさ','恥','嫉妬','嫌悪','孤独','罪悪感','恐れ','焦り')
MIX=('驚き','困惑','懐かしさ','虚しさ','退屈','戸惑い','切なさ','無関心')
ALL=POS+NEG+MIX
# Fields are deliberately public-to-participant observations, not hidden odds/rolls.
FIELDS=('activity','goal','success','successes','attempts','accepted','relation','mode','first','origin','destination','object','category','cents','units','reason','child','school','occupation','institution','faith','previous','culture','claim','focus','innovation','protocol','family','status','observed','axis','level','device','days')
RATES={
 'activity':.027,'life_choice':.12,'exchange':.045,'sale':.07,
 'payment':.009,'background_sale':.04,'cut_expense':.12,'travel':.14,
 'life_relationship':.06,'life_knowledge':.09,'culture_transmission':.10,
 'culture_reinforcement':.025,'faith_change':.40,'culture_affiliation_change':.30,
 'evidence_read':.16,'invention':.35,'create_object':.055,'use_object':.035,
 'use_equipment':.035,'functional_use':.035,'teach_rule':.09,'tell':.04,
 'mining':.20,'mining_upgrade':.35,'mining_ordinary_future':.20,
 'mining_training':.12,'mining_repair':.18,'mining_operator_qualified':.30,
 'birth':.75,'marriage':.65,'death':.65,'majority':.36,'migration':.40,'inherit':.25,
 'institution_join':.16,'institution_aid':.35,'institution_practice':.06,
 'institution_knowledge':.10,'innovation_attempt':.12,'innovation_join':.15,
 'extension_success':.08,'extension_failure':.12,'extension_sale':.07,
}
# Baseline affect palette by context. Contrast is a sampling choice, not an explanation.
SOCIAL=('親しみ','喜び','安堵','孤独','戸惑い','恥','退屈','好奇心','嫉妬')
ALL=tuple(dict.fromkeys(ALL+SOCIAL))
GOOD=('喜び','安堵','満足','誇らしさ','期待','驚き')
BAD=('不安','悔しさ','焦り','悲しみ','怒り','困惑','恐れ')
NEUTRAL=('好奇心','退屈','満足','懐かしさ','虚しさ','無関心','期待','戸惑い')
PALETTES={
 'birth':('喜び','愛おしさ','安堵','不安','驚き','戸惑い'),
 'marriage':('喜び','期待','愛おしさ','不安','戸惑い','切なさ'),
 'death':('悲しみ','孤独','切なさ','困惑','恐れ','虚しさ','懐かしさ'),
 'majority':('誇らしさ','期待','不安','寂しさ','驚き'),
 'migration':('期待','不安','懐かしさ','好奇心','恐れ','安堵'),
 'inherit':('悲しみ','感謝','戸惑い','安堵','罪悪感'),
 'payment':('安堵','満足','不安','焦り','無関心'),
 'cut_expense':BAD,
 'sale':('満足','安堵','期待','不安','悔しさ','無関心'),
 'faith_change':('安堵','期待','戸惑い','罪悪感','恐れ','喜び'),
 'culture_affiliation_change':('期待','懐かしさ','戸惑い','孤独','安堵'),
 'institution_aid':('感謝','安堵','恥','不安','戸惑い'),
 'evidence_read':('好奇心','驚き','困惑','期待','恐れ'),
 'travel':('好奇心','期待','不安','退屈','懐かしさ'),
}
ALL=tuple(dict.fromkeys(ALL+tuple(x for v in PALETTES.values() for x in v)))
def enabled(w):return w.get('emotion_version',int(w.get('civil_life_version',0)>=1))>=1
def initialize(w):
    if enabled(w):w.setdefault('emotion_version',VERSION);w.setdefault('emotion_records',{});dynamics.initialize(w)
def palette(event):
    k=event['kind']
    if k in PALETTES:return PALETTES[k]
    if k=='exchange':return SOCIAL if event.get('accepted') else ('悔しさ','恥','孤独','戸惑い','怒り','無関心')
    if k=='activity':
        if event.get('attempts') and event.get('successes')==0:return BAD
        if event.get('activity') in ('rest','leisure'):return NEUTRAL
        return GOOD+NEUTRAL
    if k=='causal_outcome' and 'achieved' in event:return GOOD if event['achieved'] else BAD
    if 'success' in event:return GOOD if event['success'] else BAD
    if k.startswith('mining') and 'status' in event:return GOOD+('好奇心','困惑') if event['status']=='observed' else BAD
    if k.endswith('failure'):return BAD
    if k.endswith('success') or k=='invention':return GOOD
    if k.startswith('life_') or k.startswith('culture_') or k.startswith('institution_'):return SOCIAL+NEUTRAL
    return NEUTRAL
def participants(w,event):
    # A dead subject never acquires a new emotion. The bereaved (by bond depth) may.
    if event['kind']=='death':
        dead=event.get('actor')
        import bereavement
        result=[(k,'bereaved') for k,_ in bereavement.bereaved(w,dead,lambda x:x.get('alive',True))]
        # A dead minor is not in w['actors'] and has no ties of its
        # own, so bond depth alone never reaches its parents; the
        # death event names them (child_mortality), and they grieve
        # at full depth (bereavement.mourn_parents). Add any parent
        # the depth scan did not already return.
        seen={k for k,_ in result}
        for k in event.get('parents',[]):
            if isinstance(k,str) and k!=dead and k not in seen:
                seen.add(k);result.append((k,'bereaved'))
        return result
    # Migration moves the actor only; the peer is the established
    # contact already living at the destination, who did not move,
    # so the peer gets no 'migration' row.
    # A causal_outcome likewise reaches the actor only: the peer was
    # chosen as the trial's counterpart, and whether the peer
    # received the outcome differs by rule (Q6 #4 start declaration).
    keys=('actor',) if event['kind'] in ('migration','causal_outcome') else ('actor','peer')
    if event['kind']=='payment':keys=('payer','payee')
    if event['kind']=='mining_ordinary_future':keys=('actor','buyer','seller')
    result=[];seen=set()
    for key in keys:
        k=event.get(key)
        if isinstance(k,str) and k not in seen:
            seen.add(k);result.append((k,key))
    if event['kind']=='majority':
        for k in event.get('parents',[]):
            if k not in seen:seen.add(k);result.append((k,'parent'))
    return result
GROUPS={'social':('親しみ','愛おしさ','感謝','孤独'),'learn':('好奇心','驚き','困惑'),'create':('期待','誇らしさ','興奮'),'rest':('安堵','満足','退屈')}
@lru_cache(maxsize=8192)
def _base_traits(seed,k,rng):
    tr=rng({'seed':seed},f'affect-trait-v1:{k}')
    return tuple((x,.20+.80*tr.random()) for x in ALL)

def _valid_m1_weights(readout,fallback,usual):
    """Valid entries of an M1 readout, for use as draw weights.

    A stored row is saved data, so its values are not trusted: only
    real numbers (not booleans) that are finite and non-negative may
    replace the derived tendency for their label. Any other entry
    (a string, None, NaN, an infinity, a negative value) is dropped,
    and the caller keeps the derived value for that label, exactly
    as for a label the row does not carry. If the palette weights
    would then be all zero, or their total would not be finite, the
    readout entries for the palette labels are dropped as well: such
    a weight list makes random.choices() raise, so a single corrupt
    row must not be able to stop the emotion draw.
    """
    if not readout:return {}
    valid={}
    for label,value in readout.items():
        if isinstance(value,bool):continue
        if not isinstance(value,(int,float)):continue
        value=float(value)
        if not math.isfinite(value) or value<0:continue
        valid[label]=value
    total=sum(valid.get(x,fallback[x]) for x in usual)
    if not math.isfinite(total) or total<=0:
        for x in usual:valid.pop(x,None)
    return valid

@lru_cache(maxsize=16384)
def _disposition(seed,k,rng,weights):
    # Recompute only when the relevant preferences actually change.
    tendencies=dict(_base_traits(seed,k,rng))
    for (pref,labels),weight in zip(GROUPS.items(),weights):
        for x in labels:tendencies[x]*=.75+.5*weight
    return tendencies

def observe(w,event,api):
    if not enabled(w):return
    base=RATES.get(event['kind'])
    if base is None and event['kind']=='causal_outcome' and w.get('rule_outcome_feedback_version'):
        # Q6 #4 connection: the rate reuses innovation_attempt's
        # value (assumptions ledger #93); RATES itself is unchanged,
        # so worlds without the switch never enter this branch.
        base=RATES['innovation_attempt']
    if base is None:return
    rate=base
    for k,role in participants(w,event):
        base=1. if role=='bereaved' else rate
        a=w['actors'].get(k)
        if not a or a['type']!='person' or not api.live(a):continue
        draw_key=api.stream_key(w,'affect-v2',event['period'],event['kind'],k,role,event.get('activity'),event.get('peer'),event.get('reason'))
        fast=getattr(api,'quick_rng',None)
        accepted=getattr(api,'accepted_rng',None)
        if accepted:
            r=accepted(w,draw_key,base)
            if r is None:continue
        else:
            r=fast(w,draw_key) if fast else api.rng(w,draw_key)
            if r.random()>=base:continue
            if fast:r=api.promote_rng(r)
        # Cache only the immutable seed-derived trait; current preferences still
        # affect every draw. Test/custom API falls back to the original path.
        prefs=a.get('preferences',{});groups=GROUPS
        if fast:tendencies=_disposition(w['seed'],k,api.rng,tuple(prefs.get(pref,.5) for pref in groups))
        else:
            tr=api.rng(w,f'affect-trait-v1:{k}')
            tendencies={x:.20+.80*tr.random() for x in ALL}
            for pref,labels in groups.items():
                for x in labels:tendencies[x]*=.75+.5*prefs.get(pref,.5)
        # M1 readout connection (2026-12-20): in a world carrying the
        # emotion_m1_readout switch, the bearer's evolved M1 row (as
        # written by inheritance / transmission in emotion_evolution)
        # replaces the re-derived tendencies above. The derivation
        # still runs, so RNG consumption is unchanged either way; the
        # readout itself is a pure read (no RNG, no row creation),
        # bearers without a row keep the derived values, and labels a
        # row lacks keep them too. Without the switch key this branch
        # is never entered and the readout function is never called.
        # The merge builds a new dict: the fast path's tendencies are
        # _disposition's lru_cached object and must not be mutated.
        usual=palette(event)
        if w.get('emotion_m1_readout'):
            import emotion_evolution as _ee
            readout=_ee.m1_tendencies(w,k)
            if readout:
                valid=_valid_m1_weights(readout,tendencies,usual)
                if valid:tendencies={**tendencies,**valid}
        # A hybrid child label in this bearer's personal vocabulary
        # (emotion_evolution extra_labels) joins the ordinary options
        # in contexts where at least one of its parent labels is
        # usual, weighted by the mean of the parents' tendencies
        # (the readout values when the M1 readout supplied them).
        # Without this the child label is registered and inherited
        # but can never be drawn, so its M2 vector is unreachable.
        # Bearers without extra labels take the unchanged path.
        if w.get('emotion_evolution_version'):
            import emotion_evolution as _ee
            personal=[(label,parents) for label,parents in _ee.personal_labels(w,k)
                      if label not in usual and parents and all(p in tendencies for p in parents)
                      and any(p in usual for p in parents)]
            if personal:
                tendencies={**tendencies,**{label:sum(tendencies[p] for p in parents)/len(parents)
                                            for label,parents in personal}}
                usual=usual+tuple(label for label,_ in personal)
        # The category draw is driven by the seed-derived traits (and,
        # with the M1 readout switch, the evolved trait row) and the
        # current preferences. The person's current affect_state is
        # deliberately not an input: persistence and contagion reach
        # the category distribution only indirectly, through behaviour.
        # Low-frequency draws either outside contextual palette or among the
        # person's low-propensity emotions. No computed motive or causal claim.
        draw=r.random()
        if draw<.025:
            options=[x for x in ALL if x not in usual]
            emotion=r.choice(options);slot='context_outlier'
        elif draw<.05:
            options=sorted(ALL,key=lambda x:(tendencies[x],x))[:max(1,len(ALL)//5)]
            emotion=r.choice(options);slot='disposition_outlier'
        else:
            emotion=r.choices(usual,weights=[tendencies[x] for x in usual])[0];slot='ordinary'
        row=dict(id=f'A{event["id"]}:{k}',draw_key=draw_key,event_id=event['id'],period=event['period'],actor=k,name=a['name'],role=role,location=a['location'],emotion=emotion,intensity=round(r.betavariate(2,3),2),sampling_slot=slot,disposition_weight=round(tendencies[emotion],3),character=dict(occupation=a.get('occupation'),goal=a.get('life',{}).get('goal'),preferences={x:round(prefs.get(x,.5),3) for x in groups}),context=dict(kind=event['kind'],**{f:deepcopy(event[f]) for f in FIELDS if f in event}),interpretation=None)
        if role=='bereaved':
            import bereavement
            depth=bereavement.depth(w,event['actor'],k)
            # A parent of a dead minor grieves at full depth
            # (bereavement.mourn_parents); bond depth alone reads 0
            # because the minor has no ties or actor record.
            if event.get('child') and k in event.get('parents',[]):depth=max(depth,1.)
            row['context']['other']=event['actor'];row['context']['depth']=round(depth,2)
        else:
            other=event.get('peer') if role=='actor' else event.get('actor')
            if event['kind']=='payment':other=event.get('payee') if role=='payer' else event.get('payer')
            if isinstance(other,str) and other!=k and other in w['actors']:
                row['context']['other']=other
                t=w['ties'].get(k+':'+other)
                if t:row['context']['relationship']= {x:t[x] for x in ('kind','trust','affinity','conflict') if x in t}
        # Affective records survive summary mode and never call log() recursively.
        histories=w.setdefault('emotion_records',{})
        if k not in histories:histories[k]=HistoryRows()
        histories[k].append(row)
        if w.get('affective_culture'):
            import affective_culture as ac
            ac.observe(w,api,row)
            ac.index(w,k,len(histories[k])-1,row)
        dynamics.ingest(w,row)
class HistoryRows(list):
    """Non-serialized chronological index. Old or out-of-order lists still work.

    Append tracking (U19-f differential checkpointing): ``_baseline`` is True
    only for rows whose content emotion_storage has committed (or restored)
    as a checkpoint segment. ``_appended`` counts rows appended since that
    baseline and ``_dirty`` records any non-append mutation. emotion_storage
    may reuse a committed segment only when the baseline is known, nothing
    was appended and nothing is dirty; every other shape is re-serialized.
    """
    def __init__(self, rows=()):
        super().__init__(rows)
        from itertools import pairwise
        self.ordered=all(a['period']<=b['period'] for a,b in pairwise(self))
        self._baseline=False
        self._appended=0
        self._dirty=False
    def _note_committed(self):
        self._baseline=True
        self._appended=0
        self._dirty=False
    def append(self,row):
        if self and self[-1]['period']>row['period']:self.ordered=False
        self._appended+=1
        super().append(row)
    def extend(self,rows):
        for row in rows:self.append(row)
    # Arbitrary edits invalidate the fast path; simulation only appends.
    def __setitem__(self,key,value):
        self.ordered=False;self._dirty=True;super().__setitem__(key,value)
    def __delitem__(self,key):
        self.ordered=False;self._dirty=True;super().__delitem__(key)
    def pop(self,index=-1):
        self._dirty=True;return super().pop(index)
    def remove(self,row):
        self._dirty=True;super().remove(row)
    def clear(self):
        self._dirty=True;super().clear()
    def insert(self,i,row):
        self.ordered=False;self._dirty=True;super().insert(i,row)
    def reverse(self):
        self.ordered=False;self._dirty=True;super().reverse()
    def sort(self,*args,**kwargs):
        self.ordered=False;self._dirty=True;super().sort(*args,**kwargs)
    def __iadd__(self,rows):
        self.extend(list(rows) if rows is self else rows);return self
    def __imul__(self,n):
        self.ordered=False;self._dirty=True;return super().__imul__(n)


def between(rows,lower,upper):
    if isinstance(rows,HistoryRows) and rows.ordered:
        from bisect import bisect_right
        key=lambda row:row['period']
        start=bisect_right(rows,lower,key=key)
        end=bisect_right(rows,upper,key=key)
        return rows[start:end]
    return [x for x in rows if lower<x['period']<=upper]


def history(w,actor,limit=20,period=None):
    rows=w.get('emotion_records',{}).get(actor,[])
    if not limit:return []
    return deepcopy(rows[-limit:] if period is None else between(rows,period-1,period)[-limit:])
def summary(w,period,api,span=1):
    # Reading note: by_emotion is a plain count of generated records.
    # It mixes the event mix with the per-context generation rates
    # (RATES) and ignores intensity and duration, so it is not a
    # time distribution of experienced emotions; do not compare
    # populations by by_emotion without accounting for the event mix.
    # Streaming scan (U19-i I3): actors are consumed one at a time and
    # released again when the records object supports it (the lazy
    # store), so only the window's rows and the counters stay resident.
    # The enumeration order (actor key order, row order within an actor)
    # is unchanged, so the sampling populations below — and therefore
    # the keyed draws — are exactly the conventional ones.
    records=w.get('emotion_records',{})
    release=getattr(records,'release',None)
    total=0;by_context=Counter();by_emotion=Counter();sampling_slots=Counter()
    ordinary=[];unusual=[]
    for actor,h in records.items():
        for x in between(h,period-span,period):
            total+=1;by_context[x['context']['kind']]+=1
            by_emotion[x['emotion']]+=1;sampling_slots[x['sampling_slot']]+=1
            (ordinary if x['sampling_slot']=='ordinary' else unusual).append(x)
        if release is not None:release(actor)
    # A reproducible report sample; one separate rare-sampling example if available.
    r=api.rng(w,f'affect-report-v1:{period}:{span}')
    return dict(total=total,by_context=dict(by_context),by_emotion=dict(by_emotion),sampling_slots=dict(sampling_slots),sample=deepcopy(r.sample(ordinary,min(4,len(ordinary)))),rare_sample=deepcopy(r.sample(unusual,min(2,len(unusual)))),interpretation='deferred',effects=dynamics.report(w,period,span))
