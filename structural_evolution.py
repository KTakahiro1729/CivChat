"""Opt-in, bounded structural evolution; no semantic or global-agent inference."""
VERSION=1

def enabled(w):
    return w.get('structural_evolution_version')==VERSION

def metrics_enabled(w):
    return enabled(w) or w.get('interaction_metrics_version')==VERSION

def configure_metrics(w):
    if not w.get('social_dynamics_version'):raise ValueError('requires social dynamics')
    w['interaction_metrics_version']=VERSION

def configure(w):
    if not w.get('social_dynamics_version'):raise ValueError('requires social dynamics')
    if enabled(w):return
    w['structural_evolution_version']=VERSION

def attention_index(items,k,ids,p,api,w):
    """Eight high-weight places, two recent, two sampled from remaining actual members.

    Declared scope of the cap: the 12 entries bound the attention
    an actor can act on, not the cost of selecting them -- the
    selection sorts the actor's full membership set first. The
    computational-cost question belongs to the complexity work,
    not to this capacity declaration."""
    ranked=sorted(set(ids),key=lambda f:(items[f]['members'][k]['weight'],f),reverse=True)
    if len(ranked)<=12:return ranked
    head=ranked[:8];rest=ranked[8:]
    recent=sorted(rest,key=lambda f:(items[f]['born'],f),reverse=True)[:2]
    pool=[f for f in rest if f not in recent]
    draw=api.rng(w,f'phenomenon-attention:{p}:{k}').sample(pool,min(2,len(pool)))
    return head+recent+draw

def departed(g,k,p,reason):
    g.setdefault('departures',{})[k]={'period':p,'reason':reason}

def can_rejoin(g,k,p):
    row=g.get('departures',{}).get(k)
    if not row:return True
    return p-row['period'] >= (4 if row['reason'] in ('low_realized_benefit','alternative') else 2)

def prune_departures(g,p):
    if 'departures' in g:
        g['departures']={k:v for k,v in g['departures'].items() if p-v['period']<8}

def dissatisfied(g,p):
    """A revealed failure of service or a recently rejected institutional change.

    The benefit test is institution-level by design: it reads the
    institution's aggregate history (transfers / distributed over
    the last three periods), so one member receiving a benefit is
    enough to clear low_realized_benefit for the whole institution
    even if every other member only paid in. It detects an
    institution that serves nobody, not an institution that serves
    its members unequally; per-member benefit is a different
    measure and is not claimed here."""
    recent=g.get('history',[])[-3:]
    if g['dues']>0 and len(recent)==3 and all(not x['transfers'] and not x['distributed'] for x in recent):
        return 'low_realized_benefit'
    for m in reversed(g.get('motions',[])[-8:]):
        if m['status']=='rejected' and p-m.get('resolved',m['period'])<=8 and m['field'] in ('dues','practice','mandate','join_trust'):
            return 'rejected_change'
    return None
