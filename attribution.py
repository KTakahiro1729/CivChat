"""Subjective causal associations, not verified causes.

The attribution draw is keyed by the world seed together with the
row's draw_key, so the same draw_key in worlds with different
seeds does not force the same attribution target: attribution is
part of the world's own randomness, not a cross-seed common draw.

Accumulation: entries are kept per actor and target. On each
ingest for an actor, that actor's entries whose decayed weight has
fallen below 1e-6 in every component are dropped (their remaining
influence on any bias readout is under 1e-6 per component, far
below the readout clamp). Entries of an actor who never ingests
again are not swept by this path and remain in the saved state;
that residual accumulation is bounded by the actor's distinct
targets and is a declared limitation, not a readout cost (all
readouts are direct key lookups).

Dead actors are pruned (C-09): once per period, ingest drops the
entries of actors who are no longer alive and entries whose
'actor:' target is no longer alive, so the state cannot grow with
entries that no readout for a living actor can use.
"""
def _alive(w, actor_id):
    actor = w.get('actors', {}).get(actor_id)
    return actor is not None and bool(
        actor.get('alive', actor.get('active', True)))


def prune_dead(w):
    """Drop attribution entries of, and pointing at, dead actors."""
    state = w.get('attributions')
    if not state:
        return 0
    removed = 0
    for holder in list(state):
        if not _alive(w, holder):
            removed += len(state.pop(holder))
            continue
        for target in list(state[holder]):
            if target.startswith('actor:') \
                    and not _alive(w, target[len('actor:'):]):
                del state[holder][target]
                removed += 1
        if not state[holder]:
            del state[holder]
    return removed


def ingest(w,row,coeff):
    from hashlib import sha256
    import random
    k=row['actor']; c=row['context']
    draw=row.get('draw_key',row['id'])
    r=random.Random(int.from_bytes(sha256(f"{w.get('seed')}:{draw}".encode()).digest(),'big'))
    candidates=['self','activity:'+str(c.get('activity',c.get('kind','unknown'))),'place:'+row.get('location',w['actors'][k].get('location','unknown'))]
    if c.get('other'): candidates.extend(['actor:'+c['other']]*3)
    target=r.choice(candidates)
    if w.get('_attribution_pruned_period') != w['period']:
        w['_attribution_pruned_period'] = w['period']
        prune_dead(w)
    state=w.setdefault('attributions',{}).setdefault(k,{})
    for other in list(state):
        if other==target:continue
        old=state[other];fade=.94**(w['period']-old['last'])
        if fade<3e-7 and max([abs(old['positive']),abs(old['negative'])]+[abs(x) for x in old['vector']])*fade<1e-6:
            del state[other]
    a=state.setdefault(target,dict(positive=0.,negative=0.,vector=[0.]*7,last=w['period']))
    decay=.94**(w['period']-a['last'])
    val=row['intensity']
    from emotions import POS,NEG
    emotion=row['emotion']
    valence=1 if emotion in POS or emotion=='親しみ' else -1 if emotion in NEG or emotion=='寂しさ' else 0
    for key in ('positive','negative'):a[key]*=decay
    if valence:
        key='positive' if valence>0 else 'negative'
        a[key]=min(3.,a[key]+val)
    a['vector']=[max(-1.,min(1.,x*decay+.18*val*y)) for x,y in zip(a['vector'],coeff)]
    a['last']=w['period']
    row['attributed_to']=target

def activity_biases(w,k,activities,place):
    """Evaluate immutable decision alternatives using the same ordered sums."""
    from affect_dynamics import DIMS
    rows=w.get('attributions',{}).get(k,{})
    period=w['period']
    def contribution(key):
        a=rows.get(key)
        if not a:return None
        decay=.94**(period-a['last'])
        return [x*decay for x in a['vector']]
    base=[0.]*7
    own=contribution('self')
    if own:
        for i,x in enumerate(own):base[i]+=x
    local=contribution('place:'+str(place))
    for activity in activities:
        v=base.copy()
        other=contribution('activity:'+str(activity))
        if other:
            for i,x in enumerate(other):v[i]+=x
        if local:
            for i,x in enumerate(local):v[i]+=x
        yield {d:max(-.3,min(.3,x)) for d,x in zip(DIMS,v)}

def bias(w,k,*,peer=None,activity=None,place=None):
    from affect_dynamics import DIMS
    rows=w.get('attributions',{}).get(k,{})
    v=[0.]*7
    keys=['self']+[key+':'+str(value) for key,value in (('actor',peer),('activity',activity),('place',place)) if value is not None]
    for key in keys:
        a=rows.get(key)
        if not a:continue
        decay=.94**(w['period']-a['last'])
        for i,x in enumerate(a['vector']):v[i]+=x*decay
    return {d:max(-.3,min(.3,x)) for d,x in zip(DIMS,v)}
