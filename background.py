"""Finite seasonal purchase envelope for the aggregated untracked economy.
Not a closed macroeconomic model: fiscal receipts and entry capital remain external.

This module holds the supply-capacity side of the background sector
(the seasonal envelope law). The consideration terms -- what a
purchase settles in -- are separated into background_terms.py (N4);
purchase() routes settlement through that module when it is enabled,
and is otherwise unchanged.

Supply principle (Q7 experiment, preregistration 2026-12-20): the
single value argument --supply-principle selects how the seasonal
envelope's individual work shares are weighted. The envelope total
(law 1) and the purchase skeleton (pay up to share / remaining /
quoted, shortfalls stay as wage claims) are common to every
principle. The season-end settlement differs in one recorded way
(review package 3 #23): in a world that records a principle other
than 'activity', settle() distributes the remaining envelope by
the principle's own weights (capped at each actor's claim), so the
settlement does not silently cancel the distribution difference
the principle created mid-season. 'activity' is the legacy basis
itself, so its settlement stays claim-proportional -- that is what
keeps an explicit-'activity' world identical to a legacy world,
the equivalence this module guarantees. In a world without
'supply_principle' the settlement also stays exactly as before
(proportional to claims). Settlement is
currency-only in every world (background_terms design: wage claims
carried to settle() stay currency-only); the settlement event
records that split explicitly (review package 3 #24). A world
without 'supply_principle' behaves exactly as before this
experiment (principle 'activity', no extra state keys).
"""
import money_units
import hashlib

PRINCIPLES = ('activity', 'need', 'unconditional', 'random',
              'relational', 'creative', 'none')
PUBLIC = ('11', '12', '13')


def strength(w):
    """World-level background strength (T4). Absent means 1.0 (legacy behaviour);
    0 is the closed-economy baseline: no background purchase is ever paid."""
    return float(w.get('background_strength',1.0))

def configure(w,value):
    value=float(value)
    if value<0:raise ValueError('background strength must be nonnegative')
    w['background_strength']=value
    return value

def principle(w):
    """Supply principle of the world; absent means 'activity' (legacy)."""
    return w.get('supply_principle','activity')

def configure_principle(w,value):
    if value not in PRINCIPLES:raise ValueError('unknown supply principle: %r' % (value,))
    w['supply_principle']=value
    return value

def _activity_weights(w,eligible):
    return {k:round(money_units.quarterly_cents(w['actors'][k]['finances']['annual_receipts'])) for k in eligible}

def _weights(w,eligible):
    """Weight basis for the individual work shares, per principle.

    need / creative read the previous period's snapshot kept in the
    world ('supply_need_prev' / 'supply_creative_prev'); when a
    region has no snapshot mass at all (first period), the activity
    basis stands in for that region-period only (declaration J4/J7).
    random uses a deterministic hash of (period, actor id): the
    shared RNG stream is never consumed (declaration J5).
    relational is the neighbour degree (declaration J9); actors
    without neighbours get weight 0.
    """
    p=principle(w)
    if p=='activity' or p=='none':
        return _activity_weights(w,eligible)
    if p=='unconditional':
        return {k:1 for k in eligible}
    if p=='random':
        period=w['period']+1
        out={}
        for k in eligible:
            digest=hashlib.sha256(('%d:%s' % (period,k)).encode()).digest()
            out[k]=int.from_bytes(digest[:8],'big')%1000000+1
        return out
    if p=='relational':
        return {k:len(w.get('neighbors',{}).get(k,[])) for k in eligible}
    if p=='need':
        prev=w.get('supply_need_prev',{})
        out={k:int(prev.get(k,0)) for k in eligible}
        return out if sum(out.values())>0 else _activity_weights(w,eligible)
    if p=='creative':
        prev=w.get('supply_creative_prev',{})
        out={k:int(prev.get(k,0)) for k in eligible}
        return out if sum(out.values())>0 else _activity_weights(w,eligible)
    raise ValueError('unknown supply principle: %r' % (p,))

def prepare(w):
    s=strength(w)
    p=principle(w)
    tracked='supply_principle' in w
    if tracked and p=='creative' and 'supply_creative_current' in w:
        # The accumulator filled during the period that just ended
        # becomes the previous-period snapshot for this prepare();
        # the new period starts from an empty accumulator.
        w['supply_creative_prev']=dict(w['supply_creative_current'])
        w['supply_creative_current']={}
    history=w.get('market_history',[])
    prev=history[-1] if history else {}
    rows={}
    for region,m in w['markets'].items():
        prior=prev.get(region,{})
        base=max(1,m['capacity'])
        consumption=prior.get('spent',m['expenses'])
        demand=prior.get('demand',base)
        # Demand is measured in base-price cents, consumption in current cents.
        # Blend observed demand and actual prior expenditure with baseline capacity.
        cap=round(max(0,.5*demand*m['price']+.3*base*m['price']+.2*consumption)*s)
        eligible=[k for k,a in w['actors'].items() if a.get('alive',True) and a.get('market')==region and k not in PUBLIC]
        weights=_weights(w,eligible) if p!='none' else {k:0 for k in eligible}
        total=max(1,sum(weights.values()))
        shares={k:int(cap*.95*u/total) for k,u in weights.items()}
        row={'allocated':cap,'remaining':cap,'unfunded':0,'work_shares':shares,'wage_claims':{},'discretionary':cap-sum(shares.values())}
        if tracked:
            row['supply_principle']=p
            row['supply_weights']=dict(weights)
        rows[region]=row
    w['background_purchase_budget']={'period':w['period']+1,'regions':rows}
    import background_terms
    background_terms.on_prepare(w)

def purchase(w,api,k,quoted,reason,unit=1):
    if quoted<=0:return 0
    if principle(w)=='none':return 0
    s=strength(w)
    rows=w.get('background_purchase_budget',{}).get('regions',{})
    region=w['actors'][k].get('market')
    if region not in rows:
        # compatibility before market setup; strength 0 disables even this fallback
        if s<=0:return 0
        amount=quoted if s==1.0 else int(quoted*s)//unit*unit
        if not amount:return 0
        import background_terms
        if background_terms.enabled(w):
            return background_terms.deliver(w,api,k,amount,reason)
        return amount if api.pay(w,api.BG,k,amount,reason) else 0
    r=rows[region]
    work=reason=='労働・標準事業の成果購入';elective=reason=='背景読者の購入'
    remaining=r['remaining'] if s>0 else 0
    allowance=r['work_shares'].get(k,0) if work else r['discretionary'] if elective else remaining
    if s<=0:allowance=0
    paid=min(quoted,remaining,allowance)//unit*unit
    if paid:
        import background_terms
        if background_terms.enabled(w):
            if not background_terms.deliver(w,api,k,paid,reason):paid=0
        elif not api.pay(w,api.BG,k,paid,reason):paid=0
    r['remaining']-=paid;r['unfunded']+=quoted-paid
    if work:
        r['work_shares'][k]-=paid
        if quoted>paid:r['wage_claims'][k]=r['wage_claims'].get(k,0)+quoted-paid
    elif elective:r['discretionary']-=paid
    return paid


def _capped_distribute(total,weights,caps):
    """Distribute total proportionally to weights, never paying any
    actor more than caps[k]; amounts freed by a cap are redistributed
    among the actors still below their cap."""
    from real_economy import distribute
    out={k:0 for k in weights}
    remaining=total
    while remaining>0:
        active={k:v for k,v in weights.items() if v>0 and out[k]<caps.get(k,0)}
        if not active:break
        alloc=distribute(remaining,active)
        capped=[k for k in active if out[k]+alloc[k]>=caps[k]]
        if not capped:
            for k,v in alloc.items():out[k]+=v
            break
        for k in capped:
            add=caps[k]-out[k];out[k]+=add;remaining-=add
    return out

def settle(w,api):
    if strength(w)<=0:return
    if principle(w)=='none':return
    from real_economy import distribute
    tracked='supply_principle' in w
    for region,row in w.get('background_purchase_budget',{}).get('regions',{}).items():
        claims=row.get('wage_claims',{});total=sum(claims.values())
        if not total:continue
        budget=min(total,row['remaining'])
        if tracked and principle(w)!='activity':
            # Principle worlds: settle on the principle's own weight
            # basis (the same basis prepare() used for the work
            # shares), capped at each claim, instead of proportionally
            # to claims -- claim-proportional settlement hands back
            # exactly what the share caps withheld and erases the
            # principle's distribution difference from final receipts
            # (review package 3 #23). A weight basis with no mass
            # among the claimants falls back to claim proportions.
            weights=_weights(w,list(claims))
            if sum(weights.values())>0:
                allocations=_capped_distribute(budget,weights,claims)
            else:
                allocations=distribute(budget,claims)
        else:
            allocations=distribute(budget,claims)
        for k,n in allocations.items():
            if n and api.pay(w,api.BG,k,n,'季末未使用需要の精算'):
                row['remaining']-=n;row['unfunded']-=n;w['markets'][region]['earnings']+=n
                claim_before=claims[k]
                claims[k]-=n
                if tracked:
                    # Breakdown record (review package 3 #23/#24):
                    # which principle distributed this settlement,
                    # against which claim, and in which denomination
                    # (settlement is currency-only by design).
                    api.log(w,'background_wage_settled',actor=k,cents=n,
                        principle=principle(w),claim=claim_before,
                        currency_cents=n,in_kind_cents=0)
                else:
                    api.log(w,'background_wage_settled',actor=k,cents=n)
