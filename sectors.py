"""Lagged sector price indices over the regional accounts."""
import money_units
DEATH_K,BIRTH_K=2,1.5
# Supply value when food output matches capacity and no supply factor
# applies (update computes .8+.2*output/capacity, times the factor).
# Used as the shortfall reference until update records the region's own
# unshocked supply in w['food_supply_ref'].
NOMINAL_FOOD_SUPPLY=1.
WEIGHTS={'fuel':.10,'transport':.15,'food':.35,'goods':.25,'services':.15}
# The five sector names are also the vocabulary a labour settlement
# may name (subject {hours, sector}): the designated act is work in
# one of these sectors, and its effect lands in that sector's output.
SECTORS=tuple(WEIGHTS)
INPUTS={'fuel':{},'transport':{'fuel':.45},'food':{'transport':.30},
        'goods':{'transport':.15,'fuel':.22},'services':{'goods':.12,'transport':.08}}

def food_active(w):
    # Food shortfall shifts births and deaths. Old saves without the marker keep the fixed rates.
    return w.get('food_pressure')
def _valid_ref(ref):
    return isinstance(ref,(int,float)) and not isinstance(ref,bool) and ref>0
def shortfall(w,region):
    # Share by which the region's food supply (sectors.update) is below its
    # reference value; 0 when the supply is unknown.  This is a pure read:
    # it never writes the reference.  The reference is the region's
    # unshocked supply at the first year-end update, recorded by update
    # (which divides the supply factor out, so a shock starting in the
    # first year is measured against the unshocked value, not against
    # itself -- review B-14).  Year-end is when births and deaths read
    # the shortfall, and recording then keeps the reference at the same
    # point in the year as the old first-seen value, so an unshocked
    # world's first year-end shortfall is still exactly 0.
    # Until update has recorded one, or if the stored value is not a
    # positive number, the nominal supply is the reference, so a shocked
    # supply still shows a shortfall instead of registering as its own
    # reference and returning 0.
    s=w.get('markets',{}).get(region,{}).get('industries',{}).get('food',{}).get('supply')
    if s is None:return 0.
    ref=w.get('food_supply_ref',{}).get(region)
    if not _valid_ref(ref):ref=NOMINAL_FOOD_SUPPLY
    return max(0.,1-s/ref)
def death_factor(w,region):return 1+DEATH_K*shortfall(w,region) if food_active(w) else 1.
def birth_factor(w,region):return 1-min(.9,BIRTH_K*shortfall(w,region)) if food_active(w) else 1.

def classify(a):
    job=a.get('occupation') or a['profile']
    for field,terms in [('fuel','炭鉱 林業'),('transport','運搬 河舟 倉庫 海運'),
                        ('food','農産 農民 漁業 粉挽き'),('goods','船工 織物 紡 陶磁 染料 工房 技師 綿作 靴職 裁縫 仕立 測定器')]:
        if any(term in job for term in terms.split()):return field
    return 'services'

def begin(w,living):
    for m in w['markets'].values():
        m.setdefault('industries',{k:dict(price=1.,capacity=0) for k in WEIGHTS})
        for row in m['industries'].values():
            row.update(output=0,planned=0)
    for k in living:
        a=w['actors'][k]
        if 'industry' not in a:a['industry']=classify(a)
        if k in ('11','12','13'):continue
        row=w['markets'][a['market']]['industries'][a['industry']]
        row['planned']+=round(money_units.quarterly_cents(a['finances']['annual_receipts']))
    for m in w['markets'].values():
        for row in m['industries'].values():
            if not row['capacity']:row['capacity']=row['planned']

def add_output(w,region,sector,amount):
    """Add `amount` to one market's sector output for this period.

    The entry point for output that does not come through
    society.income (currently: a sector-designated labour
    settlement). Mirrors income's bookkeeping -- the sector row and
    the market total move together -- and returns False, changing
    nothing, when the market or sector row does not exist, so the
    caller can fail the settlement instead of inventing a
    destination. sectors.begin has already zeroed output for the
    period by the time settlements run, and sectors.update reads
    the total at clear, so the addition is part of this period's
    supply.
    """
    m=w.get('markets',{}).get(region)
    if m is None:return False
    row=m.get('industries',{}).get(sector)
    if row is None:return False
    row['output']=row.get('output',0)+amount
    m['output']=m.get('output',0)+amount
    return True

def costs(m,industry):
    return sum(weight*(m['industries'][src]['price']-1) for src,weight in INPUTS[industry].items())

def update(w,r,m):
    rows=m['industries']
    prices={}
    for k,row in rows.items():
        reference=row['capacity']
        demand=m['demand']/max(1,m['capacity'])
        # The 0.8 floor is deliberate (recorded as a design note,
        # external review 2026-12-20, finding 10): supply here is a
        # price-formation factor, and the floor bounds how far a
        # recorded-output collapse can move prices in one step --
        # the background sector's baseline supply. It is not a
        # measured shortfall; a shortage-focused experiment that
        # needs the floor lifted must change it as its own
        # intervention, not as a fix.
        supply=.8+.2*min(2,row['output']/reference) if reference else 1.
        shock=w.get('supply_factors',{}).get(r,{}).get(k,1.)
        if not 0<=shock<=2:raise ValueError('invalid supply factor')
        row['supply']=supply*shock
        if k=='food' and food_active(w) and w.get('period',3)%4==3:
            # Record the shortfall reference once, at the first year-end
            # update, from the unshocked supply (before the supply
            # factor is applied), so a shock already running through
            # the first year does not become its own reference.  A
            # missing period counts as year-end (hand-built worlds in
            # tests).  Worlds without food_pressure keep no reference,
            # as before.
            refs=w.setdefault('food_supply_ref',{})
            if not _valid_ref(refs.get(r)):refs[r]=supply
        row['input_cost']=costs(m,k)
        target=1+.5*(demand-row['supply'])+row['input_cost']
        prices[k]=round(max(.6,min(2,.6*row['price']+.4*target)),6)
    for k,row in rows.items():row['price']=prices[k]
    m['basket']=sum(WEIGHTS[k]*prices[k] for k in rows)
