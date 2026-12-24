"""Dependants, mutual-aid funds and annual local decisions."""
import money_units
from society import region
import sys
import names
import sectors
import marriage
import init_pop
import political_history as politics
import separation
PUBLIC=('11','12','13')

def household_age(a,rand):
    """The age used after initial household setup (same draw as legacy prepare)."""
    if a['origin']=='background_entry' and 'spouse' not in a and 'solidarity' not in a:
        return int(rand.triangular(18,76,27))
    return a['age']

def prepare(w,living,rng,relation,log):
    if 'children' not in w:
        w.update(children={},funds={},policies={},fiscal=[])
        for r,reg in w['regions'].items():
            account='fund:'+r
            w['money'][account]=0
            text=' '.join(w.get('culture',{}).get(r,[]))
            w['funds'][r]=dict(account=account,members=[],history=[],
                norm=.65 if any(x in text for x in ('扶助','慈善','救貧','労働交換')) else .35)
            polity=reg['geography_and_polity']
            w['policies'][r]='majority' if '民主' in polity else 'crown' if '王' in polity else 'dual' if '港湾自治' in polity else 'majority'
    if w['period']==0 and not w.get('canonical_family_seeded'):
        w['canonical_family_seeded']=True
        if '01' in w['actors'] and 'S01' in w['actors']:
            a,b=w['actors']['01'],w['actors']['S01']
            a['spouse']='S01';b['spouse']='01'
            if not any(set(c['parents'])=={'01','S01'} for c in w['children'].values()):child(w,'01','S01',12,log)
    for k in living:
        a=w['actors'][k]
        if a['type']!='person' or 'solidarity' in a:continue
        r=region(w,a['location']);rand=rng(w,'house:'+k)
        a['age']=household_age(a,rand)
        a['solidarity']=.55*w['funds'][r]['norm']+.45*rand.random()
        a['parents']=[]
        if a['origin']!='background_entry' or a.get('spouse') or init_pop.active(w):continue
        for j in w['neighbors'].get(k,[]):
            b=w['actors'][j]
            if 'solidarity' not in b or b.get('spouse') or not b.get('alive',False):continue
            if w['ties'][k+':'+j]['kind']!='family' or abs(a['age']-b['age'])>16:continue
            a['spouse']=j;b['spouse']=k
            if w['period']==0 and min(a['age'],b['age'])>=22:
                child(w,k,j,rand.randint(0,min(17,min(a['age'],b['age'])-18)),log)
            break
    if w['period']==0 and init_pop.active(w) and not w.get('households_seeded'):
        w['households_seeded']=True;seed_households(w,rng,relation,log,living)

def marry(w,relation,k,j):
    for x,y in ((k,j),(j,k)):
        w['actors'][x]['spouse']=y;relation(w,x,y).update(kind='family',trust=.6,affinity=.6)

def seed_households(w,rng,relation,log,living):
    r=rng(w,'households');free={};couples=[]
    for k in living:
        a=w['actors'][k]
        if a['type']=='person' and a['origin']=='background_entry' and 'spouse' not in a and a['age']>=20:free.setdefault(a['location'],[]).append(k)
    for ks in free.values():
        ks.sort(key=lambda k:w['actors'][k]['age']);i=0
        while i<len(ks)-1:
            a,b=w['actors'][ks[i]],w['actors'][ks[i+1]];age=a['age']
            if b['age']-age<=8 and r.random()<(.6 if age<30 else .45 if age>=55 else .9):
                marry(w,relation,ks[i],ks[i+1]);couples.append((ks[i],ks[i+1]));i+=2
            else:i+=1
    for k,j in couples:
        for age in init_pop.minor_ages(min(w['actors'][k]['age'],w['actors'][j]['age']),r):child(w,k,j,age,log)
    for k,(_,ages) in init_pop.CANON.items():
        a=w['actors'].get(k)
        if a and a.get('spouse') and a['spouse'] in w['actors']:
            marry(w,relation,k,a['spouse'])
            for age in ages:child(w,k,a['spouse'],age,log)

def child(w,k,j,age,log):
    cid='minor:'+str(len(w['children'])+1)
    w['children'][cid]=dict(parents=[k,j],age=age,school=0,location=w['actors'][k]['location'])
    w['money'][cid]=0
    if w.get('civil_life_version'):names.child_name(w,cid,sys.modules['engine'])
    log(w,'initial_child' if w['period']==0 else 'birth',actor=k,peer=j,child=cid)

def budget(w,pay,log):
    for k in PUBLIC:
        a=w['actors'][k]
        r=a['market'];m=w['markets'][r];history=w.get('market_history',[])
        prior=history[-1].get(r,{}) if history else {}
        output_factor=max(.5,min(1.5,prior.get('output',m['capacity'])/max(1,prior.get('capacity',m['capacity']))))
        pop_factor=w['regions'][r]['population']/max(1,m['population'])
        n=round(money_units.quarterly_cents(a['finances']['annual_receipts'])*output_factor*pop_factor)
        pay(w,'BACKGROUND',k,n,'集約部門からの公収入')
        w['fiscal'].append(dict(period=w['period']+1,government=k,receipts=n))

def contact(w,k,j,rng,log):
    a,b=w['actors'][k],w['actors'][j]
    if 'solidarity' in a and 'solidarity' in b:
        b['solidarity']+=.04*(a['solidarity']-b['solidarity'])

def decide(rule,votes,need):
    if not votes:return False
    if rule=='crown':return need
    if rule=='dual':
        # Concurrent majorities of the two groups (transport and
        # non-transport voters). A group with no voters at all is
        # left out of the requirement instead of vetoing every
        # proposal: there is nobody in that group whose separate
        # consent the rule could be protecting, and counting the
        # empty group as a failed majority made relief impossible
        # in a region with no transport workers, however the people
        # actually present voted (A-10). When both groups have
        # voters the rule is unchanged.
        present=[group for group in (False,True)
                 if any(g==group for g,v in votes)]
        return all(sum(v for g,v in votes if g==group)*2
                   >sum(g==group for g,v in votes) for group in present)
    return sum(v for g,v in votes)*2>len(votes)

def year(w,rng,pay,log,relation,new_adult,live):
    actors=w['actors'];p=w['period'];rand=rng(w,f'community:{p}')
    people=[k for k,a in actors.items() if live(a) and a['type']=='person']
    byregion={r:[] for r in w['funds']}
    for k in people:
        a=actors[k];r=a['market'];byregion[r].append(k)
        j=a.get('spouse')
        if j and not live(actors[j]):a.pop('spouse');j=None
        if j and k<j and max(a['age'],actors[j]['age'])<=46 and rand.random()<.18*sectors.birth_factor(w,a['market']):
            child(w,k,j,0,log)
            w['children']['minor:'+str(len(w['children']))]['born']=p
        if not j and 19<=a['age']<=48 and rand.random()<(mp:=marriage.params(w,a))[1]:
            for u in w['neighbors'].get(k,[]):
                b=actors[u]
                if (b['type']!='person' or not live(b) or b.get('spouse') or b['location']!=a['location']
                    or not 19<=b['age']<=48 or abs(a['age']-b['age'])>15
                    or set(a['parents'])&set(b['parents']) or u in a['parents'] or k in b['parents']
                    or w['ties'][k+':'+u]['kind']=='family' or w['ties'][k+':'+u]['trust']<mp[0]):continue
                a['spouse']=u;b['spouse']=k
                # Log before rewriting the tie kind to 'family', so
                # the marriage emotion row records the relationship
                # as it stood before the marriage, not after it.
                log(w,'marriage',actor=k,peer=u)
                for x,y in ((k,u),(u,k)):relation(w,x,y)['kind']='family'
                break
    for r,group in w['funds'].items():
        account=group['account'];members=[];votes=[]
        needy=[k for k in byregion[r] if actors[k]['arrears'] or w['money'][k]<500]
        for k in byregion[r]:
            a=actors[k]
            if a['solidarity']>=.45 and pay(w,k,account,50,'共済会費'):members.append(k)
            votes.append((a['industry']=='transport',k in needy or a['solidarity']>.5))
        group['members']=members
        rule=w['policies'][r]
        ok=decide(rule,votes,len(needy)*10>len(votes))
        if ok and needy and politics.enabled(w) and r in politics.GOVERNMENTS:
            government=politics.GOVERNMENTS[r]
            appropriation=min(max(0,500*len(needy)-w['money'][account]),w['money'][government]//100)
            if appropriation and pay(w,government,account,appropriation,'地域救済公費'):
                log(w,'political_relief_appropriation',region=r,government=government,rule=rule,cents=appropriation,need=len(needy))
        share=min(500,w['money'][account]//max(1,len(needy))) if ok else 0
        if share:
            for k in needy:pay(w,account,k,share,'地域共済')
        result=dict(period=p+1,rule=rule,yes=sum(v for g,v in votes),total=len(votes),
            members=len(members),approved=ok,need=len(needy),aid=share*len(needy),balance=w['money'][account])
        group['history'].append(result)
        log(w,'relief_vote',region=r,**result)
    # Unattached adults may follow an established contact to a cheaper market.
    dependants={u for c in w['children'].values() if not c.get('adult') for u in c['parents']}
    for k in people:
        a=actors[k]
        if a.get('spouse') or k in dependants or rand.random()>.12:continue
        src=a['market'];m=w['markets'][src]
        for j in w['neighbors'].get(k,[]):
            b=actors[j]
            if not live(b) or w['ties'][k+':'+j]['trust']<.4:continue
            dest=region(w,b['location'])
            if dest==src or dest not in w['markets']:continue
            # A separation window suppresses contact between its two
            # sites; migration is a permanent move between sites, a
            # stronger contact than the travel and postal exchange
            # already suppressed, so it does not happen between the
            # pair either (A-09). The fare is not paid and other
            # contacts outside the pair are still considered.
            if separation.blocks(w,a['location'],b['location']):continue
            target=w['markets'][dest]
            receipts=a['finances']['annual_receipts'];expenses=a['finances']['annual_expenses']
            source_net=receipts*m['sales']*m['price']-expenses*m['basket']*m['price']
            dest_net=receipts*target['sales']*target['price']-expenses*target['basket']*target['price']
            tie=w['ties'][k+':'+j]
            social=(tie['affinity']-.5)*expenses*.35
            if dest_net-source_net+social<=max(1,expenses*.015):continue
            route=next((t for t in politics.routes(w) if {t['a'],t['b']}=={a['location'],b['location']}),None)
            if not route or not pay(w,k,'BACKGROUND',round(route['fare']*100),'移住運賃'):continue
            a['location']=b['location'];a['market']=dest
            a['cost_base']=target['base']
            if k in w['funds'][src]['members']:w['funds'][src]['members'].remove(k)
            import lifecourse;lifecourse.record_transition(w,k,'residence',src,dest,round(route['fare']*100))
            log(w,'migration',actor=k,peer=j,origin=src,destination=dest)
            break
    for cid,c in w['children'].items():
        if c.get('adult') or c.get('born')==p:continue
        c['age']+=1
        carers=[k for k in c['parents'] if live(actors[k])]
        if c['age']>=6 and any(pay(w,k,'BACKGROUND',100,'子の教育費') for k in carers):
            c['school']+=1
        if c['age']<18:continue
        r=region(w,c['location']);k=new_adult(w,r,rand,entry_age=18)
        c['adult']=k;a=actors[k];parent=actors[rand.choice(carers or c['parents'])]
        a.update(age=18,origin='descendant',parents=c['parents'][:],location=c['location'],
                 solidarity=.65*parent['solidarity']+.35*w['funds'][r]['norm'])
        if w.get('civil_life_version'):
            names.child_name(w,cid,sys.modules['engine'])
            a['name']=c['name'];a['identity']=__import__('copy').deepcopy(c['identity'])
        if rand.random()<.55:
            a['occupation']=parent['occupation'];a['special']=parent['special'][:];a['industry']=parent['industry']
            for key in ('annual_receipts','annual_expenses'):a['finances'][key]=parent['finances'][key]
            a['profile']=r+'で家業を継いだ成人。職業：'+a['occupation']
        a['finances']['cash']=w['money'][k]/100
        a['skills']['learn']=min(1,a['skills']['learn']+.015*c['school'])
        pay(w,cid,k,w['money'][cid],'相続信託の引渡し')
        for u in carers:
            for x,y in ((k,u),(u,k)):relation(w,x,y,'family')['trust']=.7
        import lifecourse;lifecourse.record_transition(w,k,'occupation',None,a['occupation'],0);lifecourse.inherit_reputation(w,k,c['parents'])
        log(w,'majority',actor=k,child=cid,school=c['school'],parents=c['parents'],occupation=a['occupation'])

def audit(w,live):
    for oid,g in w['guilds'].items():
        assert len(g['members'])==len(set(g['members']))
        assert all(live(w['actors'][k]) for k in g['members'])
        holder=w['methods'][oid]['holder']
        assert holder is None or holder in g['members']
    for oid,m in w['methods'].items():
        if m['holder'] is not None:
            a=w['actors'][m['holder']]
            assert live(a) and oid in a['rights']
