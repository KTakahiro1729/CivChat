"""v4.6: independent social transitions, typed activities, bounded local mining."""
from __future__ import annotations
import money_units
import os
import community as cm
import civil_life as life
import latent
import emotions
import affect_dynamics as affect
import affect_contagion
import future_resources
import society as soc
import sectors
import reforms as rf
import mining_lab as ml
import sf_mode
import separation
import institutions as inst
import trends
import evolution as evo
import sys
import talent
import travel_motive as tm
import novelty as batches
import argparse, copy, hashlib, json, math, random, statistics, _random
from functools import lru_cache
from collections import Counter
from pathlib import Path
from fractions import Fraction as F
import legacy_v4 as old
import init_pop
import world_laws
import event_identity
import political_history as politics
import observation
import conditional_history
import demographic_cohorts
import material_economy
import cohort_migration
import causal_opportunities
import opaque_dynamics
import econ_records
import econ_base
import axiom_records
import law_id
from physics.engine import Engine, Branch, Source, Record, Target, Condition, Device
BASE=Path(__file__).parent
LIB=old.LIB
BG='BACKGROUND'
def load(p):
    from checkpoint_storage import read_bytes
    return json.loads(read_bytes(p))
def save(p,x):
    from fast_storage import dumps
    Path(p).write_bytes(dumps(x))
import native_random
def rng_bytes(w,key):return hashlib.sha256(f"{w['seed']}:{key}".encode()).digest()[:16]
def rng_seed(w,key):return int.from_bytes(rng_bytes(w,key),'big')
def first_random(w,key):
    if native_random.FIRST is not None:return native_random.FIRST(rng_bytes(w,key))
    return quick_rng(w,key).random()
def accepted_rng(w,key,threshold):
    # Preserve exactly the stream after the first random() for accepted draws.
    if native_random.FIRST is None:
        core=quick_rng(w,key)
        return promote_rng(core) if core.random()<threshold else None
    seed=rng_bytes(w,key)
    if native_random.FIRST(seed)>=threshold:return None
    r=random.Random(int.from_bytes(seed,'big'));r.random()
    return r
def rng(w,key):return random.Random(rng_seed(w,key))
def quick_rng(w,key):
    # Same CPython MT state as Random(int); most affect opportunities use only
    # one trial draw. Avoid the Python wrapper unless the event is accepted.
    return _random.Random(rng_seed(w,key))
def promote_rng(core):
    r=_random.Random.__new__(random.Random)
    r.setstate((3,core.getstate(),None))
    return r
@lru_cache(maxsize=16384)
def _encode_stream_string(value):return json.encoder.encode_basestring(value)
def _stream_parts(parts):
    # Canonical JSON for the scalar opportunity keys used by the engine;
    # preserve the old encoder for arbitrary plugin-supplied values.
    encoded=[]
    for x in parts:
        if type(x) is str:encoded.append(_encode_stream_string(x))
        elif type(x) is int:encoded.append(str(x))
        elif x is True:encoded.append('true')
        elif x is False:encoded.append('false')
        elif x is None:encoded.append('null')
        else:return json.dumps(list(parts),ensure_ascii=False,separators=(',',':'))
    return '['+','.join(encoded)+']'
def stream_key(w,domain,*parts):
    """Local opportunity counter, independent of unrelated event IDs."""
    state=w.setdefault("rng_streams",{})
    if state.get("period")!=w["period"]:
        state.clear();state.update(period=w["period"],counts={})
    key=_stream_parts((domain,*parts))
    counts=state["counts"];n=counts.get(key,0)+1;counts[key]=n
    return "stream:"+str(w["period"])+":"+key+":"+str(n)
def clamp(x): return max(0,min(1,x))
def live(a):return a.get('alive',a.get('active',True))
EVENT_SINK=None
def log(w,kind,**kw):
    w['event_seq']+=1
    period=kw.pop('_period',w['period']+1)
    e={'id':w['event_seq'],'period':period,'kind':kind,**kw}
    if w.get('event_identity_version') and kind in event_identity.KINDS:event_identity.attach(w,sys.modules[__name__],e)
    stats=w['event_counts'];stats[kind]=stats.get(kind,0)+1
    if rf.active(w):
        metrics=w.setdefault('metrics',{})
        if kind=='sale':metrics['sale_cents']=metrics.get('sale_cents',0)+kw['cents']
        if kind=='extension_sale':metrics['extension_sale_cents']=metrics.get('extension_sale_cents',0)+kw['cents']
    yr=str((period-1)//4+1);ys=w['annual_counts'].setdefault(yr,{});ys[kind]=ys.get(kind,0)+1
    if kind=='exchange':
        subtype='exchange_mail' if kw.get('mode')=='郵便' else 'exchange_local'
        stats[subtype]=stats.get(subtype,0)+1;ys[subtype]=ys.get(subtype,0)+1
    mode=w['config']['log_mode']
    if mode=='full' or kind.startswith(('institution_','mining_','political_','diplomatic_','transport_condition_')) or kind in ('tracking','mining','register_extension','novelty_request','extension_success','extension_failure','teach_rule') or (mode=='observed' and any(kw.get(x) in observation.members(w) for x in ('actor','peer','payer','payee'))):
        w['events'].append(e)
    if EVENT_SINK is not None:EVENT_SINK(e)
    if kind in emotions.RATES:emotions.observe(w,e,sys.modules[__name__])
    elif kind=='causal_outcome' and w.get('rule_outcome_feedback_version'):
        # Q6 #4 connection (default off): queue the result for
        # season-end experience formation and let affect observe it.
        # Worlds without the switch take neither branch, so no new
        # state and no new RNG consumption appear there.
        import rule_experience
        rule_experience.note_causal_outcome(w,e)
        emotions.observe(w,e,sys.modules[__name__])
    if w.get('emergence_version') and kind in ('death','contract_defaulted','mining_upgrade','sale'):
        import emergence
        emergence.observe_event(w,sys.modules[__name__],e)
    return e
def cents(v): return round(v*100)
def amount(w,k): return w['money'][k]
def pay(w,a,b,n,reason):
    assert isinstance(n,int) and n>=0 and a!=b
    if econ_base.enabled(w):
        return econ_base.transfer(w,sys.modules[__name__],a,b,econ_records.currency_item(n),reason)
    return execute_pay(w,a,b,n,reason)
def execute_pay(w,a,b,n,reason):
    assert isinstance(n,int) and n>=0 and a!=b
    # B-06 (2026-12-21 review): a latent account is an unresolved
    # counterparty, like BACKGROUND, not a budget-constrained actor.
    # Gating its payments on its balance (which starts at 0) while
    # payments into it were uncapped made it a one-way sink. Neither
    # direction is gated on the latent balance now; the account may
    # go negative and the money total is still conserved.
    if a!=BG and not a.startswith('latent:') and amount(w,a)<n:return False
    w['money'][a]-=n;w['money'][b]+=n
    if n and BG in (a,b):
        led=w.setdefault('background_flows',{})
        row=led.setdefault(str(w['period']+1),{'in':0,'out':0,'by_reason':{}})
        direction='out' if a==BG else 'in';row[direction]+=n
        group='創発試行' if reason.startswith('創発試行:') else '潜在事象' if reason.startswith('L') and '-' in reason else reason
        tag=row['by_reason'].setdefault(group,{'in':0,'out':0});tag[direction]+=n
    if n:log(w,'payment',payer=a,payee=b,cents=n,reason=reason)
    return True
def relation(w,a,b,kind=None):
    key=a+':'+b
    if key not in w['ties']:
        w['ties'][key]={'kind':kind or 'acquaintance','trust':.35,'affinity':.35,'conflict':0};w['neighbors'].setdefault(a,[]).append(b)
    return w['ties'][key]
def init(seed,actors=1000,log_mode='observed',novelty_budget=40):
    if actors<44 or novelty_budget<0 or log_mode not in ('full','observed','summary'):raise ValueError('invalid scaling config')
    w=old.initial(seed);w.update(protocol='4.6',period=0,queue=[],events=[],requests=[],extensions={},objects={},money={BG:0},ties={},population_history=[],serial=0,maintenance_year=-1,physics_meta={'trials':0,'originals':0},phase='ready')
    w.pop('relations',None);w.pop('history',None)
    org_target=max(8,round(actors*.10));w.update(no_adult_replenish=1,init_v2=1,pop_tracked=1,food_pressure=1,minor_mortality=1,config={'actors':actors,'persons':actors-org_target,'organizations':org_target,'log_mode':log_mode,'novelty_budget':novelty_budget},event_seq=0,event_counts={},annual_counts={},neighbors={},site_members={},tracked=list(w['main_ids']),pending_actors={})
    for k,a in w['actors'].items():
        a['skills']={x:v for x,v in a['skills'].items() if isinstance(x,str)}
        for name in a['special']:a['skills'][LIB[name][3]]=.65
        w['money'][k]=cents(a['finances']['cash']);a.update(known_objects=[],hours=0,arrears=0,entries=0,origin='initial',dissatisfaction=0)
    w['money_initial']=sum(w['money'].values());w['background_opening']=w['money'][BG]
    for l in w['links']:
        text=l['a_view']+l['b_view'];kind='family' if any(s in text for s in ('配偶者','妹。','息子。','姉。')) else 'employment' if any(s in text for s in ('雇用','雇主','従業員','同僚','上司','社員')) else 'business' if any(s in text for s in ('契約','取引','顧客','決済','融資')) else 'acquaintance'
        for a,b in [(l['a'],l['b']),(l['b'],l['a'])]:w['ties'][a+':'+b]={'kind':kind,'trust':.65,'affinity':.6 if kind=='family' else .45,'conflict':0}
    for key in w['ties']:
        a,b=key.split(':');w['neighbors'].setdefault(a,[]).append(b)
    w['templates']={reg:[k for k,a in w['actors'].items() if a['type']=='person' and site_region(w,a['location'])==reg] for reg in w['regions']}
    w['prototype_people']={k:copy.deepcopy(w['actors'][k]) for ids in w['templates'].values() for k in ids}
    w['prototype_orgs']={k:copy.deepcopy(w['actors'][k]) for k in ('09','10','14','16')}
    return w
def new_adult(w,region,r,*,entry_age=None):
    # Sample an already existing, unobserved adult; not a birth at the date of entry.
    v2=init_pop.active(w)
    if v2:t,occ=init_pop.pick(w,region,r);occ=occ or t['occupation']
    else:templates=w['templates'][region] or list(w['prototype_people']);t=w['prototype_people'][r.choice(templates)];occ=t['occupation']
    if law_id.excluded_industry(w) is not None:
        # Q6 (c) entry gate: the excluded industry must not return
        # through law 9 entry (new adults, spouses, top-ups).
        tries=0
        while law_id.entry_blocked(w,{'occupation':occ,'profile':t.get('profile','')}) and tries<100:
            if v2:t,occ=init_pop.pick(w,region,r);occ=occ or t['occupation']
            else:t=w['prototype_people'][r.choice(templates)];occ=t['occupation']
            tries+=1
        if law_id.entry_blocked(w,{'occupation':occ,'profile':t.get('profile','')}):raise ValueError('no non-excluded entrant available')
    w['serial']+=1;k=f'N{w["serial"]:04}'
    a=copy.deepcopy(t);a.update(id=k,name=f'{region}・{occ}・{k}',occupation=occ,profile=f'{region}の背景人口から新たに観察された成人。職業：{occ}。',age=r.randint(18,34),alive=True,origin='background_entry',knowledge=[],known_objects=[],known_extensions=[],used_objects=[],inventory={},memories=[],habits={},projects={},mood=.5,arrears=0,entries=0,hours=0,dissatisfaction=0)
    if site_region(w,a['location'])!=region:a['location']=r.choice([site for site in w['sites'] if site_region(w,site)==region])
    a['preferences']={x:clamp(v+r.uniform(-.20,.20)) for x,v in a['preferences'].items()};a['skills']={x:clamp(v+r.uniform(-.12,.12)) for x,v in a['skills'].items()}
    a.pop('cost_base',None)
    if v2:a['finances']=init_pop.spread(a['finances'],r)
    else:a['finances']['cash']=max(10,round(a['finances']['annual_receipts']*.10))
    w['actors'][k]=a;w['money'][k]=0;pay(w,BG,k,cents(a['finances']['cash']),'背景人口からの資産移管')
    # Report the finalized age, not the temporary template draw. The house
    # stream is independently keyed: previewing its first draw does not
    # consume the caller's RNG or alter household setup, event IDs or order.
    if entry_age is None:entry_age=cm.household_age(a,rng(w,'house:'+k))
    log(w,'adult_entry',actor=k,region=region,age=entry_age);return k
def new_org(w,region,r):
    t=w['prototype_orgs'][r.choice(list(w['prototype_orgs']))]
    if law_id.excluded_industry(w) is not None:
        # Q6 (c) entry gate for organisations, same as new_adult.
        tries=0
        while law_id.entry_blocked(w,t) and tries<100:
            t=w['prototype_orgs'][r.choice(list(w['prototype_orgs']))];tries+=1
        if law_id.entry_blocked(w,t):raise ValueError('no non-excluded entrant available')
    w['serial']+=1;k=f'N{w["serial"]:04}'
    a=copy.deepcopy(t);kind={'09':'計測・修理工房','10':'学習・技術会','14':'地方商業会','16':'地域扶助会'}[t['id']]
    size=r.uniform(.08,.30) if t['id'] in ('09','10') else r.uniform(.003,.015)
    a.update(id=k,name=f'{region}・{kind}・{k}',profile=f'{region}の既存小規模組織。{kind}。新たな観察対象。',location=r.choice([site for site in w['sites'] if site_region(w,site)==region]),origin='background_entry',active=True,knowledge=[],known_objects=[],known_extensions=[],used_objects=[],inventory={},memories=[],habits={},projects={},mood=.5,arrears=0,entries=0,hours=0,dissatisfaction=0)
    a['finances']={x:round(v*size,2) for x,v in t['finances'].items()};a['preferences']={x:clamp(v+r.uniform(-.15,.15)) for x,v in a['preferences'].items()}
    w['actors'][k]=a;w['money'][k]=0;pay(w,BG,k,cents(a['finances']['cash']),'背景組織の資産移管');log(w,'organization_entry',actor=k,region=region);return k
def seed_connections(w,ids,r):
    local={}
    for k,a in w['actors'].items():
        if live(a):local.setdefault(a['location'],[]).append(k)
    for k in ids:
        a=w['actors'][k];peers=local[a['location']]
        for j in r.sample(peers,min(6,len(peers))):
            if j==k:continue
            kind='business' if a['type']=='organization' or w['actors'][j]['type']=='organization' else 'acquaintance'
            for x,y in ((k,j),(j,k)):
                t=relation(w,x,y,kind);t['trust']=max(t['trust'],.45)
    groups={}
    for k in ids:
        if w['actors'][k]['type']=='person':groups.setdefault(w['actors'][k]['location'],[]).append(k)
    for ks in groups.values():
        r.shuffle(ks)
        for i in range(0,len(ks)-1,2):
            if r.random()<.55:
                a,b=ks[i:i+2]
                for x,y in ((a,b),(b,a)):
                    t=relation(w,x,y,'family');t.update(kind='family',trust=.6,affinity=.6)
def site_region(w,site):
    v=w['sites'][site]
    return v['region'] if isinstance(v,dict) else v
def replenish_adults(w):
    # Initial fill (first begin) always runs; later top-ups only for legacy saves (no marker key).
    return not w.get('no_adult_replenish') or not w.get('adults_filled')
def begin(w):
    # Axiom records (C-0): opening holdings and the year-boundary
    # preference snapshot are taken before anything in the period
    # moves; both are observation only and consume no randomness.
    axiom_records.opening_holdings(w)
    p=w['period'];r=rng(w,f'begin:{p}')
    if law_id.active(w):
        # Q6 (b): last period's per-actor production (recorded by
        # society.income) becomes the distribution basis for this
        # period's internal-market living-cost payments.
        w['q6_prod_prev']=w.pop('q6_prod_current',{})
    if p%4==0:
        people=[k for k,a in w['actors'].items() if live(a) and a['type']=='person']
        # finite detailed cohort; replacement draws from regional background, not copying personality or memories.
        entrants=[]
        if init_pop.active(w) and not w.get('adults_filled'):
            entrants+=init_pop.add_spouses(w,new_adult,site_region,r);people+=entrants
        while replenish_adults(w) and len(people)<w['config']['persons']:
            reg=r.choices(list(w['regions']),weights=[v['population'] for v in w['regions'].values()])[0]
            k=new_adult(w,reg,r);people.append(k);entrants.append(k)
        org_count=sum(a['type']=='organization' and live(a) for a in w['actors'].values())
        while org_count<w['config']['organizations']:
            reg=r.choices(list(w['regions']),weights=[v['population'] for v in w['regions'].values()])[0];entrants.append(new_org(w,reg,r));org_count+=1
        w['adults_filled']=1
        if pop_tracked(w) and not demographic_cohorts.enabled(w):
            # Opening adults for this year's population accounting
            # (review A-01/A-02): counted at the start of the year,
            # after the initial fill / top-up above, so the year-end
            # births-minus-deaths rate is divided by the adults who
            # were present when the year began -- not by the survivors
            # left after that year's deaths, migration and majority.
            opening_adults=Counter(site_region(w,a['location']) for a in w['actors'].values() if live(a) and a['type']=='person')
            w['population_opening_adults']={'period':p,'adults':{reg:opening_adults[reg] for reg in w['regions']}}
        if entrants:seed_connections(w,entrants,r)
        living=[k for k,a in w['actors'].items() if live(a)]
        mains=[k for k in w['main_ids'] if k in living]
        # every year one observation seat can change, never changes life behavior.
        # The seat draws use their own stream (external review 2026-12-20,
        # finding 11): drawing from r here would shift every later life-
        # behaviour draw of the season, so observation would change the
        # world it only watches. PR #118 moved the rotation draw onto this
        # stream; the follow-up moves the remaining seat draws (the main-
        # seat top-up sample and both sub-seat draws) onto it as well, so
        # no observation draw consumes from r at all.
        r_seat=random.Random(f"{w['seed']}:observation-seat:{p}")
        if p and mains:
            if r_seat.random()<.4:
                candidates=[k for k in mains if w['actors'][k]['type']=='person']
                if candidates:mains.remove(r_seat.choice(candidates))
        pool=[k for k in living if k not in mains];mains+=r_seat.sample(pool,20-len(mains))
        related=[k for k in living if k not in mains and any(w['ties'].get(m+':'+k,{}).get('kind') in ('family','employment') for m in mains)]
        subs=r_seat.sample(related,min(3,len(related)));pool=[k for k in living if k not in mains+subs]
        for _ in range(5-len(subs)):
            counts=Counter(site_region(w,w['actors'][k]['location']) for k in pool)
            k=r_seat.choices(pool,weights=[w['regions'][site_region(w,w['actors'][x]['location'])]['population']/counts[site_region(w,w['actors'][x]['location'])] for x in pool])[0];subs.append(k);pool.remove(k)
        w['main_ids']=mains;w['sub_ids']=subs;w['tracked']=mains+subs
        if 'observation' in w:observation.refresh(w,sys.modules[__name__])
        log(w,'tracking',main=mains,sub=subs,**({'observed':w['tracked']} if 'observation' in w else {}))
    living=[k for k,a in w['actors'].items() if live(a)]
    if w.get('genius_pool_version'):talent.initialize_pool(w,living,rng)
    elif ml.active(w):talent.initialize(w,living,rng)
    cm.prepare(w,living,rng,relation,log)
    soc.start(w,living)
    import background
    background.prepare(w)
    w['site_members']={}
    for k in living:w['site_members'].setdefault(w['actors'][k]['location'],[]).append(k)
    for k in living:w['actors'][k]['hours']=1800 if w['actors'][k]['type']=='organization' else 900
    import execution_gas;execution_gas.begin(w)
    cm.budget(w,pay,log)
    if politics.enabled(w):politics.start(w,sys.modules[__name__])
    # maintenance once per year; no fee if insolvent, mining suspended until next paid year
    if sf_mode.enabled(w) and not ml.active(w) and p%4==0 and pay(w,'09',BG,60000,'装置年次保守'):w['maintenance_year']=p//4
    # household/ordinary overhead is separated from elective activity expenses, including unpaid balance.
    # Observation only (plan 4, measure split): aggregate persons' current-period
    # due per region while it is assigned, before step() pops it. Arrears are not
    # included. This consumes no randomness and writes no causal state.
    # Naming note (external review 2026-12-20, finding 9): 'need' in
    # regional_need / supply_need_* names this same quantity -- the
    # period's planned expenditure due (annual_expenses based, so it
    # includes the discretionary part), not a subsistence minimum.
    # Read every 'need' derived from due in that sense.
    regional_need={}
    for k in living:
        a=w['actors'][k];reg=w['regions'][site_region(w,a['location'])]
        # B-05 (2026-12-21 review): public departments 11/12/13 receive
        # their budget in full (community.budget), so applying the .92
        # expenditure factor to them as well made a surplus accumulate
        # every period. The factor stays for everyone else; public
        # departments spend at the full rate on the expenditure side.
        n=cents(a['finances']['annual_expenses']/4*reg['cost_index']/a.setdefault('cost_base',reg['cost_index'])*(1 if k in cm.PUBLIC else money_units.DUE_FRACTION_OF_QUARTERLY_EXPENSES))
        a['due']=n
        if a['type']=='person':regional_need[site_region(w,a['location'])]=regional_need.get(site_region(w,a['location']),0)+n
    if 'supply_principle' in w:
        # Q7 supply-principle experiment: keep this period's due as the
        # next period's need snapshot (declaration J4 (i)) and accumulate
        # per-actor need totals as the S2 observation source. Only in
        # worlds where a supply principle was configured; consumes no
        # randomness and changes no causal state.
        w['supply_need_prev']={k:w['actors'][k]['due'] for k in living}
        totals=w.setdefault('supply_need_total',{})
        for k in living:totals[k]=totals.get(k,0)+w['actors'][k]['due']
    w['regional_need']=regional_need
    # The action queue order has its own stream too (finding 11 follow-up):
    # shuffling with r would make the order life behaviour runs in depend
    # on how much of r the season-opening replenishment and relation
    # seeding happened to consume.
    rng(w,f'queue:{p}').shuffle(living);w['queue']=living[::-1];w['phase']='running'
    # B05 snapshot after the year-start fill, so entrants of this
    # year are in the断面; preferences have not moved yet this period.
    axiom_records.snapshot_preferences(w)
def partner(w,k,kind,r):
    a=w['actors'][k];opts=[]
    known=w['neighbors'].get(k,[])
    if kind=='family': candidates=[j for j in known if w['ties'][k+':'+j]['kind']=='family']
    else:
        local=w['site_members'].get(a['location'],[]);candidates=list(dict.fromkeys(r.sample(local,min(24,len(local)))+r.sample(known,min(24,len(known)))))
    for j in candidates:
        b=w['actors'][j]
        if j==k or not live(b) or b['hours']<2:continue
        t=w['ties'].get(k+':'+j,{});local=a['location']==b['location']
        if kind=='family':
            if b['type']!='person' or t.get('kind')!='family':continue
        elif kind=='social' and b['type']!='person':continue
        elif kind=='aid' and b['type']!='person':continue
        if not local and (not t or kind=='visit'):continue
        opts.append((j,local,.25+t.get('trust',.3)))
    if not opts:return None
    return r.choices(opts,weights=[x[2] for x in opts])[0][:2]
def postal_contact(w,k,r):
    site=w['actors'][k]['location']
    routes=[t for t in politics.routes(w) if site in (t['a'],t['b']) and '郵便あり' in t['communication']]
    if not routes or amount(w,k)<100:return None
    t=r.choices(routes,weights=[1/max(1,x['days']) for x in routes])[0]
    dst=t['b'] if site==t['a'] else t['a']
    pool=w['site_members'].get(dst,[])
    for j in r.sample(pool,min(24,len(pool))):
        b=w['actors'][j]
        if j!=k and live(b) and b['hours']>=2 and b['location']==dst and b['type']=='organization':
            return j,False
    return None

def exchange(w,k,kind,r):
    a=w['actors'][k]
    p=postal_contact(w,k,r) if kind=='trade' and r.random()<.08 else None
    directory=bool(p)
    p=p or partner(w,k,kind,r)
    if not p:return None
    j,local=p;b=w['actors'][j]
    if not local and separation.blocks(w,a['location'],b['location']):return None
    if not local:
        price=politics.postal_price(w,a['location'],b['location'])
        if price is None or not pay(w,k,BG,price,'地域間郵便'):return None
        # seasonal-resolution communication; at least one week of service time represented
    fresh=k+':'+j not in w['ties']
    t=relation(w,k,j);u=relation(w,j,k)
    base_accept=clamp(.35+.45*u['trust']+.15*b['preferences'].get('social',.5)-.25*u['conflict']+life.agreement(a,b))
    av,bv=affect.decision_snapshot(w,k,peer=j,activity=kind),affect.decision_snapshot(w,j,peer=k,activity=kind)
    a_sources,b_sources=affect.sources(w,k),affect.sources(w,j)
    adjusted=clamp(base_accept+affect.acceptance_bias(bv))
    draw=r.random();accepted=draw<adjusted
    if (draw<base_accept)!=accepted:affect.record(w,j,'exchange_acceptance',draw<base_accept,accepted,peer=k,activity=kind,base_probability=round(base_accept,4),adjusted_probability=round(adjusted,4))
    frozen_affect=affect_contagion.prepare(w,k,j,sys.modules[__name__]) if accepted and local and w.get('affect_contagion') else None
    affect.consume(w,k);affect.consume(w,j)
    b['hours']-=2
    for x in (t,u):
        x['trust']=clamp(x['trust']+(.018 if accepted else -.045));x['conflict']=clamp(x['conflict']+(-.015 if accepted else .05))
        if kind in ('social','family'):x['affinity']=clamp(x['affinity']+(.02 if accepted else -.025))
    affect.relationship(w,k,j,bv,b_sources,accepted,sys.modules[__name__]);affect.relationship(w,j,k,av,a_sources,accepted,sys.modules[__name__])
    exchange_event=log(w,'exchange',actor=k,peer=j,mode='面会' if local else '郵便',activity=kind,accepted=accepted,relation=t['kind'],directory=directory,first=fresh,origin=a.get('travel_origin',a['location']))
    if not accepted:return None
    if frozen_affect is not None:affect_contagion.transmit(w,k,j,frozen_affect,exchange_event['id'],sys.modules[__name__])
    if world_laws.enabled(w):world_laws.contact(w,sys.modules[__name__],k,j)
    if w.get('social_dynamics_version'):
        import phenomena
        phenomena.contact(w,k,j,kind,sys.modules[__name__])
        if w.get('adaptive_version'):
            import structural
            structural.contact(w,sys.modules[__name__],k,j)
    if life.active(w):life.contact(w,k,j,sys.modules[__name__])
    if ml.active(w):trends.record(w,k,j,kind)
    cm.contact(w,k,j,rng,log)
    if not law_id.notrade(w):soc.bargain(w,k,j,r,pay,log)
    if a['known_extensions'] and r.random()<.2:
        ext=r.choice(a['known_extensions']);rule=w['extensions'][ext]
        if eligible(w,j,rule) and ext not in b['known_extensions']:b['known_extensions'].append(ext);log(w,'teach_rule',actor=k,peer=j,extension=ext)
    if a['known_objects'] and r.random()<.4:
        o=r.choice(a['known_objects'])
        if o not in b['known_objects']:b['known_objects'].append(o);log(w,'tell',actor=k,peer=j,object=o)
    return j
def make(w,k,kind,topic,units,price,*,produced_by=None):
    oid=f'O{len(w["objects"])+1:07}';w['objects'][oid]={'id':oid,'kind':kind,'topic':topic,'creator':k,'owner':k,'units':units,'price':price,'period':w['period']+1};w['actors'][k]['known_objects'].append(oid);econ_base.record_object_created(w,oid,units)
    if produced_by is not None:
        w['objects'][oid]['produced_by']=produced_by
        log(w,'create_object',actor=k,object=oid,category=kind,units=units,innovation=produced_by)
    else:log(w,'create_object',actor=k,object=oid,category=kind,units=units)
    return oid
def sell(w,k,j,r,kind=None,only=None):
    if law_id.notrade(w):return False
    presented=[oid for oid in w['actors'][k]['known_objects'] if w['objects'][oid]['owner']==k and w['objects'][oid]['units']>0 and (kind is None or w['objects'][oid]['kind']==kind)]
    if only is not None:presented=[i for i in presented if i in only]
    options=presented
    willingness={}
    if rf.active(w):
        index=rf.ownership_index(w,j) if len(options)>1 and not w['actors'][j].get('arrears',0) else None
        willingness={i:rf.willingness(w,j,w['objects'][i],index) for i in options}
        options=[i for i in options if willingness[i]>=w['objects'][i]['price']]
    def record(chosen_oid,none_category=None):
        # Axiom records (C-0): the buyer's presented set is the
        # seller's stock kinds; feasible kinds are those the buyer's
        # willingness covers. Evaluation is willingness minus price.
        if not axiom_records.enabled(w):return
        alternatives=[]
        for i in presented:
            o=w['objects'][i]
            feasible=i in options
            alternatives.append(dict(
                key=o['kind'],feasible=feasible,
                evaluation=(willingness[i]-o['price']
                            if i in willingness else None),
                price_cents=o['price'],
                infeasible_category=None if feasible else 'unaffordable'))
        axiom_records.record_choice(
            w,j,'purchase',alternatives,
            w['objects'][chosen_oid]['kind'] if chosen_oid else None,
            none_category=none_category)
    if not options:
        record(None)
        return False
    oid=r.choice(options);o=w['objects'][oid];price=o['price']
    if not pay(w,j,k,price,'物品・利用権の購入'):
        record(None,none_category='unaffordable')
        return False
    record(oid)
    # One entrance for the owner-stock -> inventory move, whether or
    # not the generalized substrate flag is on (review110 B-18); the
    # move itself is identical either way. The pre-check above
    # (options) guarantees the stock is there; a False here is a
    # stock inconsistency, so fail loudly (explicit raise, not
    # assert, so it also fires under python -O).
    if not econ_base.transfer_object(w,k,j,oid,1,reason='sale'):raise AssertionError('sell: object leg failed after payment')
    sale_event=log(w,'sale',actor=k,peer=j,object=oid,category=o['kind'],cents=price)
    if econ_records.enabled(w):econ_records.record_sale(w,k,j,oid,price,sale_event)
    return True
def activity(w,k,name):
    a=w['actors'][k];r=rng(w,f'{w["period"]}:{k}:{name}');p,h,c,skill,rate=LIB[name]
    p=clamp(p+.35*(a['preferences'][name]-.5)+.12*a['habits'].get(name,0)+.1*(a['mood']-.5))
    if a.get('research_focus') and name==('research' if a['research_focus']=='replicate' else 'investment'):
        p=clamp(p+.25)
    if name=='production':p=1.0 # routine institutional operation is aggregate, not single on/off
    # performance-based earnings, separate from optional activity spending
    if name=='family' and not any(w['ties'][k+':'+j]['kind']=='family' and live(w['actors'][j]) for j in w['neighbors'].get(k,[])):
        axiom_records.record_activity_attempt(w,k,name,False,False,p,None,'infeasible_other')
        return
    index=w['regions'][site_region(w,a['location'])]['cost_index']/a.get('cost_base',100)
    cost=cents(a['finances']['annual_receipts']/4*c*.35*index)
    av=affect.decision_snapshot(w,k,activity=name);a_sources=affect.sources(w,k);baseline=p
    if name!='production':
        p=clamp(p+affect.activity_bias(av,name))
    # Probability after the affect correction alone. Later corrections
    # (norm / structural / culture biases, travel-motive bonus) are not
    # affect effects; the choice record below separates the two so that
    # flips caused only by non-affect corrections are not attributed to
    # the actor's emotions.
    affect_only=p
    if name!='production':
        if w.get('social_dynamics_version'):
            import ordinary_innovation
            p=clamp(p+ordinary_innovation.norm_bias(w,k,name))
        if w.get('adaptive_version'):
            import structural
            p=clamp(p+structural.bias(w,k,name))
        if w.get('affective_culture'):
            import affective_culture
            p=clamp(p+affective_culture.norm_bias(w,k,name))
    if name=='travel' and tm.applies(w,a):
        p=clamp(p+tm.bonus(w,k,[x['b'] if x['a']==a['location'] else x['a'] for x in politics.routes(w) if a['location'] in (x['a'],x['b'])]))
    draw=r.random()
    if a['hours']<min(h,12) or amount(w,k)<cost:
        axiom_records.record_activity_attempt(
            w,k,name,False,False,p,cost,
            'unaffordable' if amount(w,k)<cost else 'infeasible_other')
        return
    if name=='travel':
        times=[round(x['days']*48)+2 for x in politics.routes(w) if a['location'] in (x['a'],x['b'])]
        if not times or min(times)>a['hours']:
            axiom_records.record_activity_attempt(w,k,name,False,False,p,cost,'infeasible_other')
            return
        h=min(a['hours'],max(h,min(times)))
    if (draw<baseline)!=(draw<affect_only):
        # The affect correction alone flipped the choice: an affect effect.
        # final_probability keeps the fully adjusted value for reference.
        affect.record(w,k,'activity_choice',draw<baseline,draw<affect_only,activity=name,base_probability=round(baseline,4),adjusted_probability=round(affect_only,4),final_probability=round(p,4),source_ids=a_sources)
    elif (draw<baseline)!=(draw<p):
        # Only the non-affect corrections flipped the choice. Recorded
        # under its own kind, without affect sources, so it never enters
        # the activity_choice counts or samples.
        affect.record(w,k,'activity_choice_non_affect',draw<baseline,draw<p,activity=name,base_probability=round(baseline,4),adjusted_probability=round(p,4),source_ids=[])
    affect.consume(w,k)
    if draw>=p:
        axiom_records.record_activity_attempt(w,k,name,False,True,p,cost)
        return
    axiom_records.record_activity_attempt(w,k,name,True,True,p,cost)
    hours=min(h,a['hours']);a['hours']-=hours
    pay(w,k,BG,cost,'活動材料・設備')
    n=max(1,round(hours*rate));bonus=0
    if name in ('work','production','research','maintenance'):
        oid=None;objects=w['objects']
        modern=rf.active(w);prefer_function=ml.active(w)
        for candidate in a['known_objects']:
            obj=objects[candidate]
            if obj['kind']!='equipment' or (modern and not rf.compatible(obj,a,name)):continue
            if not econ_base.has_holding(w,k,candidate):continue
            if oid is None:oid=candidate
            if not prefer_function or obj.get('function'):
                oid=candidate;break
        if oid is not None:
            bonus=.06
            if rf.active(w) and w['objects'][oid].get('function'):log(w,'functional_use',actor=k,object=oid,activity=name)
            worn=r.random()<.04
            if axiom_records.enabled(w):
                # W03 use layer: name the source layer in the same
                # order consume_holding draws from, with the pool
                # size before and after any wear.
                parts=econ_base.holding_parts(a,k,w['objects'][oid])
                source_layer=next(
                    (layer for layer in ('inventory','borrowed','owner_stock')
                     if parts[layer]>0),None)
                pool_before=parts[source_layer] if source_layer else 0
                if worn:econ_base.consume_holding(w,k,oid)
                log(w,'use_equipment',actor=k,object=oid,activity=name,worn=worn,
                    source_layer=source_layer,pool_units_before=pool_before,
                    pool_units_after=pool_before-(1 if worn and source_layer else 0))
            else:
                if worn:econ_base.consume_holding(w,k,oid)
                log(w,'use_equipment',actor=k,object=oid,activity=name,worn=worn)
    base_ps=clamp(.30+.6*a['skills'][skill]+bonus)
    ps=clamp(base_ps+affect.performance_bias(av,name))
    draws=[r.random() for _ in range(n)];success=sum(x<ps for x in draws);reward=success/n
    if ps!=base_ps:
        prior_success=sum(x<base_ps for x in draws)
        if prior_success!=success:affect.record(w,k,'performance',prior_success,success,activity=name,attempts=n,base_probability=round(base_ps,4),adjusted_probability=round(ps,4),source_ids=a_sources)
    learning_factor=1
    a['skills'][skill]=clamp(a['skills'][skill]+.008*learning_factor*(reward-a['skills'][skill])-.001)
    a['mood']=clamp(.8*a['mood']+.2*reward);a['preferences'][name]=clamp(a['preferences'][name]+.02*(reward-.6)-.003*(a['preferences'][name]-.5))
    a['habits'][name]=.9*a['habits'].get(name,0)+.1;a['dissatisfaction']=max(0,min(8,a['dissatisfaction']+(reward<.4)-(reward>.7)))
    log(w,'activity',actor=k,activity=name,hours=hours,attempts=n,successes=success,p=round(p,4),ps=round(ps,4))
    if 'supply_principle' in w and name in ('create','publication'):
        # Q7: per-period creative-activity accumulator (rotated into
        # 'supply_creative_prev' by background.prepare) plus the S2
        # observation total. Configured worlds only; no RNG consumed.
        cur=w.setdefault('supply_creative_current',{});cur[k]=cur.get(k,0)+success
        tot=w.setdefault('supply_creative_total',{});tot[k]=tot.get(k,0)+success
    if name=='civic' and politics.enabled(w):politics.civic_activity(w,k)
    if w.get('adaptive_version'):
        import structural
        structural.observe(w,sys.modules[__name__],k,name,reward)
    if name in ('work','production'):
        # baseline earnings at normal efficiency; productivity materially changes receipts
        if k in cm.PUBLIC:
            return
        earn=soc.income(w,a,cents(a['finances']['annual_receipts']/4*min(1.3,reward/.72)*hours/h))
        import background
        paid=background.purchase(w,sys.modules[__name__],k,earn,'労働・標準事業の成果購入')
        if paid<earn:w['markets'][a['market']]['earnings']-=earn-paid
    if name in ('research','create','investment','learn','training','publication','service','maintenance'):
        pr=a['projects'].setdefault(name,{'progress':0,'completed':0});pr['progress']+=success
        threshold={'research':12,'create':6,'investment':12,'learn':10,'training':12,'publication':6,'service':30,'maintenance':24}[name]
        done,pr['progress']=divmod(pr['progress'],threshold);pr['completed']+=done
        if done:
            typ={'research':'research_report','create':'creative_work','investment':'equipment','learn':'skill_record','training':'teaching_material','publication':'publication','service':'service_record','maintenance':'maintenance_record'}[name]
            oid=make(w,k,typ,a.get('occupation',a['name'])+'・'+name,done*3,max(50,cents(a['finances']['annual_receipts']/800)))
            if name=='research':soc.research(w,k,oid,log)
            if typ in ('equipment','skill_record'):a['skills']['work']=clamp(a['skills']['work']+.008*done)
            if typ in ('creative_work','publication'): # limited background readership, actual inventory sold
                o=w['objects'][oid];sold=min(o['units'],r.randint(0,done*3))
                import background
                sold=background.purchase(w,sys.modules[__name__],k,o['price']*sold,'背景読者の購入',unit=o['price'])//o['price']
                econ_base.record_object_background_sale(w,oid,sold);o['units']-=sold
                if sold:log(w,'background_sale',actor=k,object=oid,units=sold)
    if name=='learn':
        # Purchased, owned or communicated informational objects can influence skill;
        # awareness and purchase distinguished from use; one substantive use per object.
        used=set(a.get('used_objects',[]));objects=w['objects']
        usable=[oid for oid in a['known_objects'] if oid not in used and objects[oid]['kind'] in ('research_report','creative_work','publication','teaching_material','skill_record','club_material')]
        if rf.active(w):usable=[i for i in usable if rf.compatible(w['objects'][i],a)]
        if usable and success:
            reports=[i for i in usable if 'experiment' in w['objects'][i]]
            oid=r.choice(reports or usable);o=w['objects'][oid];a.setdefault('used_objects',[]).append(oid)
            soc.study(w,k,oid,log)
            sk='research' if o['kind']=='research_report' else 'create' if o['kind']=='creative_work' else 'learn'
            if rf.active(w) and o.get('function',{}).get('effect')=='learning':
                sk=o['function']['target'];log(w,'functional_use',actor=k,object=oid,activity='learn')
            a['skills'][sk]=clamp(a['skills'][sk]+.018)
            log(w,'use_object',actor=k,object=oid,skill=sk)
    if name in ('social','family','negotiation','trade','aid','civic','care'):
        j=exchange(w,k,name,r)
        if j and name=='trade':
            if not sell(w,k,j,r):sell(w,j,k,r)
        if j and name=='aid':
            n=min(amount(w,k),max(0,cents(a['finances']['annual_receipts']/200)));pay(w,k,j,n,'扶助')
    if name=='travel':
        routes=[x for x in politics.routes(w) if a['location'] in (x['a'],x['b'])]
        if routes:
            routes=[x for x in routes if round(x['days']*48)+2<=hours]
            if routes:
                ends=[x['b'] if x['a']==a['location'] else x['a'] for x in routes]
                if tm.applies(w,a):dw=tm.dest_weights(w,k,set(ends),site_region);t=r.choices(routes,weights=[dw[s] for s in ends])[0]
                else:t=r.choice(routes)
                dest=t['b'] if t['a']==a['location'] else t['a'];travelhours=round(t['days']*24*2)
                if not separation.blocks(w,a['location'],dest) and pay(w,k,BG,cents(t['fare']*2),'往復交通'):
                    oldloc=a['location'];a['travel_origin']=oldloc;a['location']=dest
                    try:
                        j=exchange(w,k,'visit',r)
                        if j and not sell(w,k,j,r):sell(w,j,k,r)
                    finally:
                        a['location']=a.pop('travel_origin')
                    log(w,'travel',actor=k,origin=oldloc,destination=dest,days=t['days']*2)
    if reward<.25 or success==n:a['memories']=(a['memories']+[{'period':w['period']+1,'activity':name,'reward':round(reward,3)}])[-15:]
def eligible(w,k,rule):
    a=w['actors'][k]
    if any(o['op']=='lab_protocol' for o in rule['ops']) and (not sf_mode.enabled(w) or k!=rule['origin'] or (k!='09' and k not in w.get('mining_authorized',[]))):return False
    return a['type']==rule['actor_type'] and a['skills'][rule['skill']]>=rule['min_skill'] and (not rf.active(w) or not rule.get('function') or rule['function']['scope']==rf.scope(a))
KINDS={'creative_work','publication','research_report','teaching_material','equipment','service_record','club_material'}
OPS={'produce','share','sell','assist','organize','lab_protocol'}
def register(w,proposal):
    req=next((x for x in w['requests'] if x['id']==proposal.get('request') and x['status']=='pending'),None)
    if not req:raise ValueError('no pending request')
    if not live(w['actors'][req['actor']]):raise ValueError('actor no longer living')
    name=proposal.get('name');ops=proposal.get('ops');skill=proposal.get('skill')
    if not isinstance(name,str) or not 1<=len(name)<=80 or any(v['name']==name for v in w['extensions'].values()) or name in LIB or skill not in w['actors'][req['actor']]['skills'] or not isinstance(ops,list) or not 1<=len(ops)<=4:raise ValueError('invalid proposal')
    for op in ops:
        if not isinstance(op,dict) or op.get('op') not in OPS:raise ValueError('invalid op')
        if op['op']=='produce' and (op.get('kind') not in KINDS or type(op.get('units'))!=int or not 1<=op['units']<=3):raise ValueError('invalid output')
        if op['op']=='sell' and op.get('kind') not in KINDS:raise ValueError('invalid sale category')
        if op['op']=='organize':
            if not ml.active(w) or len(ops)!=1:raise ValueError('organize must be the only operation in v4.8')
            inst.validate(op)
        if op['op']=='lab_protocol':
            if not ml.active(w) or len(ops)!=1:raise ValueError('lab_protocol must be the only operation')
            ml.validate_protocol(w,req['actor'],op)
    rf.validate(proposal,w['actors'][req['actor']])
    rule={'name':name,'origin':req['actor'],'actor_type':w['actors'][req['actor']]['type'],'skill':skill,'min_skill':.35,'ops':copy.deepcopy(ops),'description':str(proposal.get('description',''))[:500]}
    if proposal.get('function'):rule['function']={**proposal['function'],'scope':rf.scope(w['actors'][req['actor']])}
    rid='E:'+req['id'];w['extensions'][rid]=rule;w['actors'][req['actor']]['known_extensions'].append(rid);req['status']='registered';w['pending_actors'].pop(req['actor'],None);log(w,'register_extension',actor=req['actor'],extension=rid,name=name,ops=ops)
def execute_rule(w,k,name):
    a=w['actors'][k];rule=w['extensions'][name];r=rng(w,f'{w["period"]}:{k}:ext:{name}')
    h,c=rf.recipe(rule) if rf.active(w) else (40,200)
    if any(o['op']=='organize' for o in rule['ops']) and name in w.get('institutions',{}):return
    if any(o['op']=='lab_protocol' for o in rule['ops']) and name in w.get('mining_protocols',{}):return
    if not eligible(w,k,rule) or a['hours']<h or amount(w,k)<c or r.random()>=.5:return
    if rf.active(w):
        if a.get('arrears',0) or amount(w,k)-c<money_units.expense_reserve_cents(a['finances']['annual_expenses']):return
        if any(op['op']=='produce' for op in rule['ops']) and any(w['objects'][i]['owner']==k and w['objects'][i]['topic']==rule['name'] and w['objects'][i]['units']>0 for i in a['known_objects']):return
        w['metrics']['extension_cost_cents']=w['metrics'].get('extension_cost_cents',0)+c
        log(w,'extension_attempt',actor=k,name=name,hours=h,cents=c)
    a['hours']-=h;pay(w,k,BG,c,'新規活動の資材')
    if r.random()>=.3+.6*a['skills'][rule['skill']]:log(w,'extension_failure',actor=k,name=name);return
    log(w,'extension_success',actor=k,name=name)
    made=[]
    for op in rule['ops']:
        typ=op['op']
        if typ=='produce':
            oid=make(w,k,op['kind'],rule['name'],op['units'],rf.RECIPES[op['kind']][2] if rf.active(w) else 200)
            made.append(oid)
            if rf.active(w):
                w['objects'][oid]['extension']=name
                if rule.get('function'):w['objects'][oid]['function']=copy.deepcopy(rule['function'])
                log(w,'extension_production',actor=k,name=name,object=oid,units=op['units'])
            if op['kind']=='research_report':soc.research(w,k,oid,log)
        elif typ=='share':exchange(w,k,'social' if a['type']=='person' else 'negotiation',r)
        elif typ=='sell':
            j=exchange(w,k,'trade',r)
            if rf.active(w):
                ok=bool(j and sell(w,k,j,r,op['kind'],only=made))
                log(w,'extension_sale' if ok else 'extension_unsold',actor=k,name=name,cents=rf.RECIPES[op['kind']][2] if ok else 0)
            elif j:sell(w,k,j,r,op['kind'])
        elif typ=='organize':inst.found(w,k,name,op,log)
        elif typ=='lab_protocol':ml.register_protocol(w,k,name,op,log)
        elif typ=='assist':
            j=exchange(w,k,'aid',r)
            if j:pay(w,k,j,min(200,amount(w,k)),'新規活動扶助')
def pop_tracked(w):
    # World population follows the tracked cohort's births and deaths; old saves keep the fixed regional rates.
    return w.get('pop_tracked')
def track_population(w,deaths,opening_adults=None):
    if demographic_cohorts.enabled(w):raise ValueError('sample scaling is forbidden in an authoritative cohort world')
    # Each tracked adult stands for population/adults of their region:
    # regional growth = (births-deaths)/opening adults. The denominator
    # is the adults present at the start of the year (review A-02):
    # dividing by the survivors left at year end would shrink the
    # denominator by exactly the deaths being scaled, overstating the
    # decline -- and, with minor deaths also in the numerator, could
    # drive a region's population below zero (review A-01). Direct
    # callers that pass no opening count get the adults living at the
    # call, which is the opening count for their accounting step.
    # Migration during the year and children reaching majority at year
    # end (community.year) are therefore not in this year's
    # denominator; they enter next year's opening count. Minor deaths
    # stay in the numerator, so deaths can still exceed the opening
    # adults -- the closing population is floored at zero instead.
    adults=Counter(opening_adults) if opening_adults is not None else Counter(site_region(w,a['location']) for a in w['actors'].values() if live(a) and a['type']=='person')
    births=Counter(site_region(w,c['location']) for c in w['children'].values() if c.get('born')==w['period'])
    for r,reg in w['regions'].items():
        opening=reg['population']
        reg['population']=max(0,opening+round(opening*(births[r]-deaths[r])/max(1,adults[r])))
        if conditional_history.enabled(w):
            conditional_history.record_flow(w,r,opening,reg['population'],births[r],deaths[r],adults[r])
def _run_season_end_hooks(w):
    # Optional mechanisms run their season-end processing in this
    # fixed order, after the year-end demographic processing in
    # finish() and before the period counter advances. Each hook is
    # inert unless its own flag is on. The order is part of the
    # behaviour: do not reorder without treating it as a change.
    import affect_dynamics;affect_dynamics.record_snapshots(w)
    import quasi_parameters;quasi_parameters.record(w)
    if w.get('learning_enabled'):
        import learning_mining;learning_mining.season_end(w,rng,log)
        import official_hypothesis;official_hypothesis.season_end(w,rng,log,sys.modules[__name__])
    import lifecourse;lifecourse.season_end(w,rng,log,sys.modules[__name__])
    import emotion_evolution;emotion_evolution.season_end(w,rng,log,sys.modules[__name__])
    import dissonance;dissonance.season_end(w,rng,log,sys.modules[__name__])
    import constraint_tools;constraint_tools.season_end(w,rng,log,sys.modules[__name__])
    import institution_links;institution_links.season_end(w,rng,log,sys.modules[__name__])
    import procedure_versions;procedure_versions.season_end(w,rng,log,sys.modules[__name__])
    import execution_gas;execution_gas.season_end(w,rng,log,sys.modules[__name__])
    import cognitive_interface;cognitive_interface.season_end(w,rng,log,sys.modules[__name__])
    import rule_experience;rule_experience.season_end(w,rng,log,sys.modules[__name__])

def finish(w):
    # Update order within one period, in the order the code below
    # runs it: (1) background population change when population is
    # not tracked from births/deaths, (2) background settlement and
    # market clearing, (3) at year end only: ageing, deaths, minor
    # deaths, then community.year (births, marriages, relief votes,
    # migration, children reaching adulthood), then population
    # tracking, (4) the optional mechanisms' season-end hooks
    # (_run_season_end_hooks), (5) the period counter advances.
    p=w['period']
    r=rng(w,f'finish:{p}')
    if demographic_cohorts.enabled(w) and not pop_tracked(w):raise ValueError('demographic cohorts require population accounting')
    if conditional_history.enabled(w):
        if not pop_tracked(w):raise ValueError('conditional history requires tracked population accounting')
        conditional_history.record_opportunities(w)
    if not pop_tracked(w):
        for reg in w['regions'].values():
            pop=reg['population'];rate=(reg['birth_rate_per_thousand']-reg['death_rate_per_thousand'])/4000
            reg['population']+=round(pop*(rate+r.uniform(-.0005,.0005)))
    import background
    background.settle(w,sys.modules[__name__])
    if material_economy.enabled(w):material_economy.advance(w,sys.modules[__name__])
    elif causal_opportunities.enabled(w):causal_opportunities.clear(w,sys.modules[__name__])
    soc.clear(w,log)
    import real_economy
    real_economy.clear(w,sys.modules[__name__])
    if w.get('market_history'):
        for region,row in w.get('background_purchase_budget',{}).get('regions',{}).items():
            w['market_history'][-1][region]['background_purchases']={k:v for k,v in row.items() if k not in ('work_shares','wage_claims')}
    if politics.enabled(w):politics.finish(w,sys.modules[__name__])
    deaths=Counter()
    fixed_age=world_laws.fixed_age(w)
    if p%4==3 and demographic_cohorts.enabled(w):
        for region,row in demographic_cohorts.advance(w).items():
            if conditional_history.enabled(w):
                conditional_history.record_authoritative_flow(w,region,row)
            log(w,'demographic_cohort_flow',region=region,opening=row['opening'],closing=row['closing'],
                births=row['births'],deaths=row['deaths'],fixed_age=row['fixed_age'],provenance='authoritative_demographic_cohorts',
                **{k:row[k] for k in ('emigrants','immigrants','food_shortage_bps') if k in row})
        if cohort_migration.enabled(w):
            for edge in cohort_migration.row_at(w,p+1)['edges']:
                log(w,'demographic_migration_flow',origin=edge['origin'],destination=edge['destination'],
                    count=sum(edge['ages']),provenance='authoritative_cohort_migration')
            for edge in cohort_migration.row_at(w,p+1)['blocked']:
                log(w,'demographic_migration_blocked',origin=edge['origin'],destination=edge['destination'],
                    count=sum(edge['ages']),provenance='counterfactual_opportunity_counts')
            for edge in cohort_migration.row_at(w,p+1).get('shortage_blocked',[]):
                log(w,'demographic_migration_shortage_blocked',origin=edge['origin'],destination=edge['destination'],
                    count=sum(edge['ages']),provenance='material_shortage_opportunities')
    opening_adults=None
    if p%4==3 and pop_tracked(w) and not demographic_cohorts.enabled(w):
        # This year's opening adults, recorded by begin() at the start
        # of the year. A world saved before that record existed (or
        # loaded mid-year) has none for this year; fall back to the
        # adults living before this year-end death / minor-death /
        # migration / majority processing, which at least keeps the
        # dying adults in the denominator for that one year.
        stored=w.get('population_opening_adults')
        if isinstance(stored,dict) and stored.get('period')==p-3 and isinstance(stored.get('adults'),dict):
            opening_adults=stored['adults']
        else:
            opening_adults=Counter(site_region(w,a['location']) for a in w['actors'].values() if live(a) and a['type']=='person')
    if p%4==3:
        for a in w['actors'].values():
            if live(a) and a['type']=='person':a['age']+=1
        for k,a in w['actors'].items():
            if live(a) and a['type']=='person':
                if (a['age']>=fixed_age if fixed_age is not None else first_random(w,f'death:{p}:{k}')<min(.35,(.004+max(0,a['age']-45)**2*.000065)*sectors.death_factor(w,site_region(w,a['location'])))):
                    a['alive']=False
                    if k in w['pending_actors']:
                        rid=w['pending_actors'].pop(k)
                        for req in w['requests']:
                            if req['id']==rid:req['status']='expired';break
                    death_event=log(w,'death',actor=k,age=a['age'])
                    if world_laws.enabled(w):world_laws.observe_death(w,sys.modules[__name__],k,death_event)
                    import bereavement;bereavement.mourn(w,k,live);soc.inherit(w,k,pay,log,live);deaths[site_region(w,a['location'])]+=1
    if p%4==3:
        import child_mortality as cmo
        if fixed_age is None and cmo.on(w):
            import bereavement
            for r,n in cmo.year(w,first_random,sectors.death_factor,pay,log,live,lambda loc:site_region(w,loc),lambda ks,dead=None:bereavement.mourn_parents(w,ks,dead)).items():deaths[r]+=n
        cm.year(w,rng,pay,log,relation,new_adult,live)
        if pop_tracked(w) and not demographic_cohorts.enabled(w):track_population(w,deaths,opening_adults)
    _run_season_end_hooks(w)
    axiom_records.flush_activity(w)
    w['period']+=1
    w['year']=w['period']//4
    w['quarter']=w['period']%4
    w['phase']='ready'
    w['population_history'].append(sum(x['population'] for x in w['regions'].values()))
    for k,a in w['actors'].items():a['finances']['cash']=amount(w,k)/100
def mine(w,k,physics):
    if not sf_mode.enabled(w):return physics
    a=w['actors'][k];p=w['period'];r=rng(w,f'mine:{p}:{k}')
    if k not in ('01','02') or not live(a) or w['maintenance_year']!=p//4 or amount(w,'09')<800 or a['hours']<2 or r.random()>=.45:return physics
    # at most one local test per season; new test is a refinement of surviving branches
    if w.get('last_mine_period')==p:return physics
    hour=(p*365*24)//4+24;target=Target(hour+24,'リュセ市','試験札:'+str(p))
    def additions(parent=None):
        for i in range(4):
            sid=f'S{p}:{i}';text=str(i+1);source=Source(sid,'experience',target.hour,text)
            yield Branch(f'B{p}:{i}',F(1,4),{**(parent.records if parent else {}),target:Record(text,sid)},{**(parent.sources if parent else {}),sid:source})
    if physics is None:physics=Engine(list(additions()),[Device('D001','09',('01','02'))],{'09':amount(w,'09')//100},int(w['seed']),now=hour)
    else:
        physics.advance(hour);physics.cash['09']=amount(w,'09')//100
        if 'D001' in physics.needs_repair:
            if a['hours']<12 or amount(w,'09')<8800:return physics
            if physics.repair('D001',k,'09',a['hours']):
                pay(w,'09',BG,8000,'重大故障修理');a['hours']-=12
            return physics
        physics.transition({b:list(additions(physics._branches[b])) for b in physics.active},reason='独立と仮定した新規試験札の局所分布')
    rec=physics.observe('D001',k,'09',Condition(target));w['last_mine_period']=p
    if rec.cost:
        pay(w,'09',BG,rec.cost*100,'採掘試行');a['hours']-=2;w['physics_meta']['trials']+=1;w['device']['new_experiment_attempts']=w['physics_meta']['trials']
    physics.advance(target.hour)
    actual=physics._actual[target].text
    if rec.original_id:
        w['physics_meta']['originals']+=1;w['device']['new_original_records'].append({'id':rec.original_id,'period':p+1,'value':rec.text,'realized':actual,'owner':'09'});w['device']['new_removed_classes'].append({'target':target.medium,'value':rec.text});a['knowledge'].append(f'{rec.original_id}:取得{rec.text}、実現{actual}');w['actors']['09']['knowledge'].append(f'{rec.original_id}:取得{rec.text}')
        oid=make(w,k,'research_report',f'試験札実験 {rec.original_id} 取得{rec.text} 実現{actual}',1,200)
        w['objects'][oid]['experiment']=dict(trial=rec.original_id,observed=rec.text,realized=actual)
        soc.study(w,k,oid,log)
    log(w,'mining',actor=k,status=rec.status,original=rec.original_id,observed=rec.text,realized=actual,cost=rec.cost);return physics
def _pay_living_costs(w,k,a,org):
    """Pay this period's living / operating costs; return the amount
    paid (or, when collection is stopped, the would-be amount, which
    the market spent accounting in step() still uses). Sets
    a['arrears'] to the unpaid remainder."""
    planned=a.pop('due',0)
    old_debt=a['arrears']
    minimum=round(planned*(.60 if org else .80))
    discretionary=min(planned-minimum,max(0,amount(w,k)-old_debt-minimum))
    due=minimum+discretionary+old_debt
    if discretionary<planned-minimum:
        log(w,'cut_expense',actor=k,cents=planned-minimum-discretionary)
    paid=min(due,amount(w,k))
    if law_id.internal(w):
        # Q6 (b): the living-cost payment goes to the producers of
        # the household goods (law_id.internal_shares); only the
        # PUBLIC producers' share still goes to the background
        # sector. Arrears and the market spent/household_spent
        # accounting in step() are unchanged.
        shares,bg_share=law_id.internal_shares(w,k,paid)
        # A share whose recipient is the payer itself (the payer
        # is the region's only producer of that industry) is not
        # paid: pay() requires distinct parties, and the money
        # simply stays with the payer instead of leaking to the
        # background sector.
        for j,n in shares.items():
            if j!=k:pay(w,k,j,n,'通常生活・組織運営費')
        if bg_share:pay(w,k,BG,bg_share,'通常生活・組織運営費')
        a['arrears']=due-paid
    elif law_id.no_living_cost(w):
        # Q6 (a): law 12 collection stopped. Nothing is paid and
        # the unpaid part is not accumulated as arrears (J4 (i));
        # `paid` still holds the would-be amount so the markets'
        # spent/household_spent accounting (the affordable
        # measure's basis, J4 (ii)) is unchanged.
        a['arrears']=old_debt
    else:
        pay(w,k,BG,paid,'通常生活・組織運営費')
        a['arrears']=due-paid
    return paid

def _activity_names(w,k,a,org):
    """The actor's activity names for this period, in run order:
    special activities first, then the standard set, then any
    optional activities; duplicates removed keeping first place.
    Long-term projects are ordered before optional leisure in
    step(), which may move one name to the front afterwards."""
    names=list(dict.fromkeys(
        a['special']
        +(['maintenance','negotiation','service'] if org
          else ['family','social','rest','learn','trade'])
        +(a.get('optional_activities',[])
          if w.get('social_dynamics_version') else [])))
    if (not org and politics.enabled(w) and 'civic' not in names
            and politics.civic_opportunity(w,k,sys.modules[__name__])):
        names.insert(0,'civic')
    return names

def step(w,physics=None,pause=False,novelty=True):
    # One period, in order: (1) when the phase is 'ready', begin()
    # and the season-start processing; (2) each queued actor in
    # queue order: work/production, living-cost payment
    # (_pay_living_costs), the other activities (_activity_names
    # order), known extensions, then the novelty request check;
    # (3) the optional whole-world mechanisms; (4) finish(), which
    # holds the year-end order. This function only moved code into
    # named helpers (A-14); the order and the values are unchanged.
    mods=evo.modules(w) if evo.active(w) else []
    api=sys.modules[__name__]
    if w['phase']=='ready':
        begin(w)
        separation.season_start(w,log)
        import contracts
        contracts.settle(w,api)
        if life.active(w):life.start(w,api)
        latent.run(w,api)
        physics=evo.dispatch(w,physics,mods,'on_start',api)
        if sf_mode.enabled(w) and ml.active(w):physics=ml.run(w,physics,pay=pay,log=log,rng=rng,live=live,make=make,study=soc.study,api=api)
    if pause and any(x['status']=='pending' for x in w['requests']):return physics,False
    while w['queue']:
        k=w['queue'].pop()
        a=w['actors'][k]
        if not live(a):continue
        physics=evo.dispatch(w,physics,mods,'before_actor',api,k)
        org=a['type']=='organization'
        activity(w,k,'production' if org else 'work')
        paid=_pay_living_costs(w,k,a,org)
        names=_activity_names(w,k,a,org)
        if k not in cm.PUBLIC:
            w['markets'][a['market']]['spent']+=paid
        if a['type']=='person':
            market=w['markets'][a['market']]
            market['household_spent']=market.get('household_spent',0)+paid
        focus=a.get('research_focus')
        if focus:
            choice='research' if focus=='replicate' else 'investment'
            names=[choice]+[n for n in names if n!=choice]
            log(w,'plan_'+choice,actor=k)
            log(w,'evidence_plan',actor=k,activity=choice,object=a['evidence'][-1])
        if sf_mode.enabled(w) and 'research' in names and not ml.active(w):physics=mine(w,k,physics)
        known=a['known_extensions']
        early=None
        if ml.active(w):
            candidates=[]
            for rid in known:
                rule=w['extensions'][rid]
                if not (rule.get('function') or any(o['op'] in ('organize','lab_protocol') for o in rule['ops'])) or not eligible(w,k,rule):continue
                h,c=rf.recipe(rule)
                if h>a['hours'] or a['arrears'] or amount(w,k)-c<money_units.expense_reserve_cents(a['finances']['annual_expenses']):continue
                if rid in w.get('institutions',{}) or rid in w.get('mining_protocols',{}):continue
                if any(w['objects'][i]['owner']==k and w['objects'][i]['topic']==rule['name'] and w['objects'][i]['units']>0 for i in a['known_objects']):continue
                pref=a['preferences'].get(rule.get('function',{}).get('target'),a['preferences'].get('learn',.5))
                candidates.append((pref*a['skills'][rule['skill']]/h,rid))
            if candidates:
                early=max(candidates)[1]
                log(w,'extension_priority',actor=k,name=early)
                execute_rule(w,k,early)
        if life.active(w):life.act(w,k,api)
        # 'travel' may already be in names via optional_activities;
        # appending it again would run the activity twice on the same
        # period:actor:name RNG key (A-04).
        if tm.applies(w,a) and not org and 'travel' not in names:names=names+['travel']
        for name in names:activity(w,k,name)
        for i in range(min(4,len(known))):
            rid=known[(w['period']+i)%len(known)]
            if rid!=early:execute_rule(w,k,rid)
        physics=evo.dispatch(w,physics,mods,'after_actor',api,k)
        a['entries']+=1
        base=.10 if w['config']['novelty_budget']==0 else min(.10,w['config']['novelty_budget']/(4*w['config']['actors']))
        genius_initiative=bool(novelty and not (w.get('genius_pool_version') or w.get('emergence_version')) and ml.active(w) and k not in w['pending_actors'] and talent.trigger(w,k))
        collective=bool(novelty and not (w.get('genius_pool_version') or w.get('emergence_version')) and ml.active(w) and k not in w['pending_actors'] and trends.trigger(w,k,rng))
        if not novelty or w.get('genius_pool_version') or w.get('emergence_version'):
            arrival=False
        elif evo.active(w):
            arrival=evo.draw(w,k,rng)
            genius_initiative=bool(arrival and a.get('genius'))
            collective=bool(arrival and trends.signals(w,k) and rng(w,f'innovation-origin:{w["period"]}:{k}').random()<.35)
        else:arrival=genius_initiative or collective or rng(w,f'novelty:{w["period"]}:{k}').random()<min(.25,base*(1+.15*a['dissatisfaction']))
        if novelty and not (w.get('genius_pool_version') or w.get('emergence_version')) and k not in w['pending_actors'] and arrival:
            req={'id':f'{w["period"]+1}:{k}','actor':k,'period':w['period']+1,'status':'pending','view':{'profile':a['profile'],'occupation':a.get('occupation'),'type':a['type'],'location':a['location'],'cash':amount(w,k)/100,'skills':a['skills'].copy(),'preferences':a['preferences'].copy(),'knowledge':a['knowledge'][-8:],'memories':a['memories'][-5:],'known_extensions':a['known_extensions'][:]}}
            if ml.active(w):
                req['view']['collective_context']=trends.context(w,k)
                if evo.active(w):req['view'].update(name=a['name'],arrears=a['arrears']/100,age=a.get('age'),known_objects=[dict(id=j,topic=w['objects'][j]['topic']) for j in a['known_objects'][-8:]])
                req['view']['genius']=bool(a.get('genius'));req['view']['genius_domain']=a.get('genius_domain')
                req['view']['genius_initiative']=genius_initiative
                if genius_initiative:
                    a['last_genius_request']=w['period'];log(w,'genius_novelty',actor=k,request=req['id'],domain=a['genius_domain'])
                req['view']['mining_authorized']=sf_mode.enabled(w) and (k=='09' or k in w.get('mining_authorized',[]))
                req['view']['origin']='collective_practice' if collective else 'organization' if org else 'individual'
                if collective:
                    a['last_collective_request']=w['period'];log(w,'collective_novelty',actor=k,request=req['id'],patterns=req['view']['collective_context']['observed_patterns'])
            if emotions.enabled(w) and a['type']=='person':
                req['view']['affect_records']=emotions.history(w,k,12)
                if affect.enabled(w):req['view']['affect_state']=affect.decision_snapshot(w,k)
            w['requests'].append(req);w['pending_actors'][k]=req['id'];log(w,'novelty_request',actor=k,request=req['id'])
            if pause:return physics,False
    if w.get('social_dynamics_version'):
        import ordinary_innovation,governance,phenomena
        ordinary_innovation.run(w,api)
    if w.get('emergence_version'):
        import emergence
        emergence.run(w,api)
    if ml.active(w):inst.run(w,pay,log,rng,live)
    if w.get('social_dynamics_version'):
        governance.evolve(w,api);phenomena.advance(w,api)
    if w.get('adaptive_version'):
        import structural
        structural.season(w,api)
    if w.get('affective_culture'):
        import affective_culture
        affective_culture.season(w,api)
    physics=evo.dispatch(w,physics,mods,'on_end',api)
    finish(w)
    if novelty and (w.get('genius_pool_version') or w.get('emergence_version')):evo.pool_requests(w,api)
    return physics,True
def audit(w,physics=None):
    world_laws.audit(w)
    event_identity.audit(w)
    politics.audit(w)
    observation.audit(w)
    conditional_history.audit(w)
    material_economy.audit(w)
    demographic_cohorts.audit(w)
    causal_opportunities.audit(w)
    opaque_dynamics.audit(w)
    if 'artifact_dependency_version' in w and (type(w['artifact_dependency_version']) is not int or w['artifact_dependency_version']!=1):raise ValueError('invalid artifact dependency version')
    affect_contagion.audit(w)
    # Explicit raises, not assert: the conservation audit must also
    # run under python -O (new review B-08). audit_money keeps the
    # grand total and adds per-account reconciliation (B-16);
    # latent accounts may go negative (B-06).
    econ_base.audit_money(w,BG,live)
    econ_base.audit_objects(w,BG)
    if w['period'] or w['phase']=='running':
        if len(set(w['main_ids']+w['sub_ids']))!=25:raise AssertionError('main/sub id count is not 25')
    if w.get('markets'):
        cm.audit(w,live)
        if sum(m['exports']-m['imports'] for m in w['markets'].values())!=0:raise AssertionError('market exports/imports do not balance')
        for oid,m in w['methods'].items():
            assert m['output']+m['saving']==m['level']
            assert m['level']==(w['methods'][m['parent']]['level']+1 if m['parent'] else 1)
    if physics:physics.audit();assert len(physics.originals)==w['physics_meta']['originals']==len(w['device']['new_original_records'])
    assert w['physics_meta']['trials']==w['device']['new_experiment_attempts']
    if w.get('adaptive_version'):
        import structural,adaptive
        structural.audit(w);adaptive.audit(w)
    if w.get('social_dynamics_version'):
        import phenomena
        phenomena.audit(w)
        for g in w.get('institutions',{}).values():
            assert g['account'] in w['money'] and len(g['members'])==len(set(g['members']))
            assert all(k in w['actors'] for k in g['members'])
            if g.get('status') in ('merged','dissolved'):assert w['money'][g['account']]==0
def main():
    p=argparse.ArgumentParser();p.add_argument('--state',default='world_v46.json');p.add_argument('--seed',type=int,default=40001);p.add_argument('--years',type=int,default=1);p.add_argument('--pause',action='store_true');p.add_argument('--no-novelty',action='store_true');p.add_argument('--proposal');p.add_argument('--defer',action='store_true');p.add_argument('--actors',type=int,default=1000);p.add_argument('--log-mode',choices=['full','observed','summary'],default='observed');p.add_argument('--novelty-budget',type=int,default=40);p.add_argument('--season',action='store_true');p.add_argument('--answers');p.add_argument('--batch-id')
    args=p.parse_args()
    if args.answers and (not args.batch_id or args.defer or args.proposal or args.pause):
        p.error('use --answers with --batch-id only or with --season')
    if args.season and args.pause:p.error('use either --season or --pause')
    path=Path(args.state);phy=path.with_suffix('.physics');w=load(path) if path.exists() else init(args.seed,args.actors,args.log_mode,args.novelty_budget);physics=Engine.load(phy) if phy.exists() else None
    if w['physics_meta']['trials'] and physics is None:raise ValueError('missing physics checkpoint')
    if w['protocol']!='4.6':raise ValueError('v4.6 requires a new world')
    if physics and len(physics.originals)!=w['physics_meta']['originals']:raise ValueError('mismatched physics checkpoint')
    if args.proposal:register(w,load(args.proposal))
    if args.defer:
        for req in w['requests']:
            if req['status']=='pending':req['status']='deferred'
        w['pending_actors'].clear()
    if args.answers:
        results=batches.apply(w,args.batch_id,load(args.answers),register)
        save(path.with_suffix('.results.json'),results)
        print(Counter(x['status'] for x in results))
    if args.season:
        target=w['period']+int(not w['pending_actors'])
    elif args.answers:
        target=w['period']
    else:
        target=(w['period']//4+args.years)*4
    while w['period']<target:
        physics,ok=step(w,physics,args.pause,not args.no_novelty)
        if not ok:break
    audit(w,physics);save(path,w)
    if physics:physics.export(phy)
    save(path.with_suffix('.requests.json'),[x for x in w['requests'] if x['status']=='pending'])
    if args.season or args.answers:
        packet=batches.packet(w)
        path.with_suffix('.batch.json').write_text(json.dumps(packet,ensure_ascii=False,separators=(',',':')))
        print('period',w['period'],'pending',len(w['pending_actors']),'batch',packet['batch'])
    print(w['year'],w['quarter'],w['event_seq'],len(w['events']),len(w['requests']),w['physics_meta'])
if __name__=='__main__':main()
