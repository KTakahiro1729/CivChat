"""Endogenous coordination and learning, independent of the upper-model quota.
Proposals arise from observed problems, not historical innovation names.
"""
import money_units
from collections import defaultdict
import institutions as inst
import contracts
import phenomena
import structural_evolution as se

def enabled(w):return phenomena.enabled(w)

def cushion(a):return max(0,money_units.expense_reserve_cents(a['finances']['annual_expenses']))

def afford(w,k,api,h=2,c=0):
    a=w['actors'][k]
    return api.live(a) and a['hours']>=h and not a.get('arrears',0) and api.amount(w,k)>=c+cushion(a)

def active_groups(w,k,kind,practice=None):
    return [g for g in w.get('institutions',{}).values() if g.get('status','active')=='active' and
            k in g['members'] and g['kind']==kind and (practice is None or g.get('practice')==practice)]

def propose_groups(w,api):
    import trends
    p=w['period']+1;s=w.setdefault('ordinary_coordination',{'sequence':0,'last':{}})
    last=s['last']
    membership=set();local=defaultdict(set)
    structural=se.enabled(w)
    alternatives={g.get('alternative_of') for g in w.get('institutions',{}).values() if g.get('status','active')=='active'} if structural else set()
    group_by_member=defaultdict(list)
    def index_group(g):
        kind=g['kind'];practice=g.get('practice')
        local[g['site'],kind,practice].update(g['members'])
        for member in g['members']:
            membership.add((member,kind,None))
            membership.add((member,kind,practice))
            if structural:group_by_member[member,kind,practice].append(g)
    for g in w.get('institutions',{}).values():
        if g.get('status','active')=='active':index_group(g)
    group_ids={id(g):rid for rid,g in w.get('institutions',{}).items()} if structural else {}
    for k,a in sorted(w['actors'].items()):
        if not api.live(a) or not afford(w,k,api,6) or last.get(k,-99)>=p-3:continue
        r=api.rng(w,f'ordinary-group:{p}:{k}')
        signals=trends.signals(w,k)
        if not signals:continue
        # Frequency depends on real incentives and contacts. No annual idea quota.
        local_phenomena=phenomena.context(w,k)
        attention=max((q['strength'] for q in local_phenomena if q['status']=='active'),default=0)
        if r.random()>(.16+.16*attention)*(.3+.7*a['preferences'].get('social',.5)):continue
        types=[]
        for sig in signals:
            kind=sig['activity'];peers=[e['id'] for e in sig['peers'] if e['id'] in w['actors']]
            peers=[j for j in peers if api.live(w['actors'][j]) and w['actors'][j]['location']==a['location'] and w['ties'].get(j+':'+k,{}).get('trust',0)>.41]
            if not peers:continue
            if kind in ('learn','publication','training','research') or (kind=='social' and a['preferences'].get('learn',0)>.58 and any(w['actors'][j]['preferences'].get('learn',0)>.55 for j in peers)):
                types.append(('knowledge_commons',None,peers,'repeated_learning'))
                if kind=='research' and any(w['actors'][j].get('evidence') or 'research' in w['actors'][j]['special'] for j in [k,*peers]):
                    types.append(('research_pool',None,peers,'shared_research'))
            if kind in ('aid','care','family','social','trade') and any(w['actors'][j].get('arrears',0)>0 or api.amount(w,j)<cushion(w['actors'][j]) for j in peers):
                types.append(('mutual_aid',None,peers,'observed_need'))
            if kind in ('learn','create','publication','research','trade','care','social','rest','training','aid','civic','maintenance','negotiation','family'):
                types.append(('practice_network',kind,peers,'repeated_practice'))
            if a.get('rights') and kind in ('learn','trade','negotiation'):
                types.append(('open_license',None,peers,'existing_rights'))
        if not types:continue
        kind,practice,peers,reason=r.choice(types)
        blocked=(k,kind,practice) in membership or not local.get((a['location'],kind,practice),set()).isdisjoint(peers)
        parent=None;dissent=None
        dues=10 if kind not in ('mutual_aid','research_pool') else 40
        if blocked:
            if not structural:continue
            # A rival needs revealed dissatisfaction, two actual members and
            # a concrete alternative. Mere overlap is still insufficient.
            for g in group_by_member.get((k,kind,practice),()):
                rid=group_ids.get(id(g))
                if rid is None or rid in alternatives or k not in g['members']:continue
                if p-g.get('last_alternative',-99)<8:continue
                why=se.dissatisfied(g,p)
                if not why or g['dues']<=1:continue
                local_peers=[j for j in peers if j in g['members'] and w['actors'][j]['preferences'].get(practice or 'learn',.5)>.45]
                if not local_peers:continue
                parent=rid;dissent=why;peers=local_peers;dues=max(1,g['dues']//2);break
            if parent is None:continue
        supporters=[j for j in peers if afford(w,j,api,2,dues) and r.random()<.45+.4*w['actors'][j]['preferences'].get(practice or 'learn',.5)]
        if not supporters:continue
        s['sequence']+=1;rid='ordinary:'+str(s['sequence'])
        op={'op':'organize','kind':kind,'dues_cents':dues}
        if practice:op['practice']=practice
        if not afford(w,k,api,6,dues):continue
        inst.found(w,k,rid,op,api.log)
        g=w['institutions'][rid];g.update(origin='ordinary',reason=reason,members=[k,*supporters],status='active')
        if parent is not None:
            old=w['institutions'][parent]
            g.update(alternative_of=parent,reason=dissent,origin='alternative')
            old['last_alternative']=p;alternatives.add(parent)
            for j in [k,*supporters]:
                if j in old['members']:
                    old['members'].remove(j)
                    old.get('inactive_seasons',{}).pop(j,None)
                    if structural:
                        # Keep the per-member group index in step
                        # with the removal: without this the index
                        # built at entry still lists the old group
                        # for a departed member until the next call.
                        rows=group_by_member.get((j,kind,practice),[])
                        if old in rows:rows.remove(old)
                    se.departed(old,j,p,'alternative')
                    api.log(w,'institution_leave',actor=j,institution=parent,reason='alternative')
            api.log(w,'institution_alternative',actor=k,institution=rid,parent=parent,reason=dissent)
        index_group(g)
        if structural:group_ids[id(g)]=rid
        for q in local_phenomena:
            if q['status']=='active' and q['strength']>.12 and any(q['id'] in phenomena.state(w)['index'].get(j,[]) for j in supporters):
                g['phenomenon']=q['id'];api.log(w,'phenomenon_institutionalized',actor=k,phenomenon=q['id'],institution=rid);break
        a['hours']-=4;last[k]=p
        for j in supporters: w['actors'][j]['hours']-=2;api.log(w,'institution_join',actor=j,institution=rid,category=kind)
        api.log(w,'ordinary_coordination',actor=k,institution=rid,reason=reason,supporters=supporters)

def ordinary_contracts(w,api):
    p=w['period']+1
    term=w.get('ordinary_credit_term')
    for k,a in sorted(w['actors'].items()):
        if not api.live(a) or a['hours']<2:continue
        r=api.rng(w,f'ordinary-contract:{p}:{k}')
        if r.random()>.055:continue
        peers=[x for x in w['neighbors'].get(k,[]) if x!=k and api.live(w['actors'][x]) and w['actors'][x]['location']==a['location'] and w['ties'].get(x+':'+k,{}).get('trust',0)>=.60]
        if not peers:continue
        j=r.choice(sorted(peers));b=w['actors'][j]
        if b.get('arrears',0)>0:continue
        objects=[o for oid in a['known_objects'] if (o:=w['objects'][oid])['owner']==k and o['units']>0 and o['kind'] in ('equipment','consumable','product','service_record','teaching_material')]
        # Loan if the borrower has a relevant activity. Deferred purchase if
        # immediate price exceeds discretionary cash but future receipts allow it.
        for o in reversed(objects[-8:]):
            oid=o['id'] if 'id' in o else next((i for i in a['known_objects'] if w['objects'][i] is o),None)
            if not oid:continue
            if o['kind']=='equipment':
                target=o.get('function',{}).get('target','work')
                if b['preferences'].get(target,0)<.5 or any(w['objects'][i]['kind']=='equipment' and w['objects'][i]['owner']==j and w['objects'][i]['units']>0 for i in b['known_objects'][-20:]):continue
                kind='loan'
            else:
                if oid in b['known_objects'] or o['price']<=max(0,api.amount(w,j)-cushion(b)) or o['price']>money_units.quarterly_cents(b['finances']['annual_receipts'])*.1:continue
                kind='credit_sale'
            if contracts.issue(w,api,k,j,oid,kind,term=term if term is not None else 2):
                a['hours']-=2;api.log(w,'ordinary_contract',actor=k,peer=j,category=kind);break
        else:
            # Cash credit uses the lender's actual surplus and repayment risk.
            cash=api.amount(w,j);need=cushion(b)-cash
            excess=api.amount(w,k)-cushion(a)
            if need>0 and excess>=200 and b['finances']['annual_receipts']>b['finances']['annual_expenses']:
                amount=min(need,excess//20,500)
                if amount>=100 and contracts.cash_loan(w,api,k,j,amount,term=term if term is not None else 3):
                    a['hours']-=2;api.log(w,'ordinary_contract',actor=k,peer=j,category='cash_loan')
def run(w,api):
    if not enabled(w):return
    ordinary_contracts(w,api);propose_groups(w,api);culture(w,api);adopt_practices(w,api);combine_norms(w,api)

def culture(w,api):
    """Repeated experienced practices become locally shared, unnamed norms.
    The existing life.contact mechanism transmits confidence and stance."""
    p=w['period']+1
    norms=w.setdefault('ordinary_norms',{})
    for k,a in sorted(w['actors'].items()):
        if not api.live(a) or 'life' not in a:continue
        recent=[m for m in a.get('memories',[]) if m['period']>=p-3]
        if len(recent)<2:continue
        r=api.rng(w,f'ordinary-norm:{p}:{k}')
        if r.random()>.13:continue
        action=r.choice(recent)['activity'];rows=[m for m in recent if m['activity']==action]
        if len(rows)<2:continue
        reward=sum(m['reward'] for m in rows)/len(rows)
        if .35<reward<.65:continue
        region=api.site_region(w,a['location'])
        # Same observed behavior and local origin can acquire conflicting stances.
        key='practice:'+region+':'+action
        beliefs=a['life']['beliefs'];prior=beliefs.get(key)
        if prior:continue
        stance=1. if reward>=.65 else -1.
        confidence=.20+.45*abs(reward-.5)*2
        beliefs[key]=dict(confidence=confidence,stance=stance,source='experience',origin=a['identity']['culture'])
        if len(beliefs)>32:del beliefs[min(beliefs,key=lambda c:beliefs[c]['confidence'])]
        if key not in beliefs:continue
        norms.setdefault(key,dict(id=key,activity=action,region=region,first=p,interpretation=None))
        api.log(w,'ordinary_norm_created',actor=k,claim=key,stance=stance,activity=action)
        if w.get('adaptive_version'):
            import structural
            structural.ordinary(w,api,k,key,action,confidence,stance)
        coeff={'social':.5,'drive':.3} if action in ('social','family','care','aid','civic') else {'explore':.4,'drive':.3}
        if r.random()<.2:
            fid=phenomena.seed(w,k,'practice',key,{d:v*stance for d,v in coeff.items()},.08,channel=action)
            if fid:api.log(w,'phenomenon_seed',actor=k,phenomenon=fid,source=key,origin='practice')

def norm_bias(w,k,activity):
    if not enabled(w):return 0.
    a=w['actors'][k];beliefs=a.get('life',{}).get('beliefs',{})
    norms=w.get('ordinary_norms',{})
    values=[b['confidence']*b.get('stance',1) for key,b in beliefs.items() if key in norms and activity in norms[key].get('activities',[norms[key].get('activity')])]
    return max(-.12,min(.12,sum(values)*.09))

def adopt_practices(w,api):
    import trends
    p=w['period']+1
    for k,a in sorted(w['actors'].items()):
        if not api.live(a) or a['hours']<2:continue
        r=api.rng(w,f'ordinary-activity:{p}:{k}')
        if r.random()>.08:continue
        known=set(a['special'])|set(a.get('optional_activities',[]))|{'work','production','family','social','rest','learn','trade','maintenance','negotiation','service'}
        candidates=[s for s in trends.signals(w,k) if s['activity'] in api.LIB and s['activity'] not in known and a['preferences'].get(s['activity'],0)>.55]
        if not candidates:continue
        act=r.choice(candidates)['activity']
        a['hours']-=2;a.setdefault('optional_activities',[]).append(act)
        api.log(w,'ordinary_activity_adopted',actor=k,activity=act)

def evict_composite(w,api):
    """Drop the least-held composite norm (oldest on ties) from the registry and from every person's beliefs."""
    norms=w['ordinary_norms'];held=defaultdict(int);people=[a for a in w['actors'].values() if api.live(a) and 'life' in a]
    for a in people:
        for key in a['life']['beliefs']:held[key]+=1
    victim=min((k for k,n in norms.items() if 'parents' in n),key=lambda k:(held[k],norms[k]['first'],k))
    if se.enabled(w):w.setdefault('ordinary_norm_archive',{})[victim]=norms[victim]
    del norms[victim]
    for a in people:a['life']['beliefs'].pop(victim,None)
    api.log(w,'ordinary_norm_forgotten',claim=victim,holders=held[victim])

def combine_norms(w,api):
    from hashlib import sha256
    p=w['period']+1;norms=w.setdefault('ordinary_norms',{})
    structural=se.enabled(w)
    cap=512 if structural else 0;composites=sum(1 for n in norms.values() if 'parents' in n)
    evicted=False
    for k,a in sorted(w['actors'].items()):
        if not api.live(a) or 'life' not in a:continue
        if a.get('last_norm_combination',-99)>p-4:continue
        r=api.rng(w,f'ordinary-compound-norm:{p}:{k}')
        if r.random()>.035:continue
        beliefs=a['life']['beliefs']
        options=[i for i,b in beliefs.items() if i in norms and b['confidence']>.4 and (structural or 'parents' not in norms[i])]
        if len(options)<2:continue
        x,y=sorted(r.sample(sorted(options),2))
        if structural:
            ax=set(norms[x].get('activities',[norms[x].get('activity')]))
            ay=set(norms[y].get('activities',[norms[y].get('activity')]))
            if not ax or not ay or ax>=ay or ay>=ax:continue
            activities=sorted(ax|ay)
            leaves=sorted(set(norms[x].get('leaves',norms[x].get('parents',[x])))|set(norms[y].get('leaves',norms[y].get('parents',[y]))))
            if len(leaves)>4:continue
            key='norm:'+sha256('|'.join(leaves).encode()).hexdigest()[:20]
        else:
            if norms[x]['activity']==norms[y]['activity']:continue
            activities=[norms[x]['activity'],norms[y]['activity']]
            key='norm:'+sha256((x+'|'+y).encode()).hexdigest()[:20]
        if key in beliefs:continue
        # No cap eviction on the non-structural path: cap is 0 there
        # by construction, and non-structural composites are built
        # only from base norms, so their count is bounded by the
        # pairs of base norm kinds. (An earlier `cap and ...` guard
        # here could never fire and has been removed; the live
        # eviction for the structural path is below.)
        confidence=min(beliefs[x]['confidence'],beliefs[y]['confidence'])*(.9 if structural else .8)
        stance=1. if beliefs[x].get('stance',1)*beliefs[y].get('stance',1)>0 else -1.
        definition=dict(id=key,parents=[x,y],activities=activities,first=p,interpretation=None)
        if structural:
            definition['leaves']=leaves
            score=sum(beliefs[i]['confidence']*beliefs[i].get('stance',1) for i in (x,y))
            stance=1. if score>0 else -1. if score<0 else 0.
            if not stance:continue # conflicting equally strong beliefs remain unresolved
            definition=w.get('ordinary_norm_archive',{}).get(key,definition)
        if structural and cap and key not in norms and composites>=cap:
            if evicted:continue
            evict_composite(w,api);composites-=1;evicted=True
        composites+=key not in norms
        norms.setdefault(key,definition)
        beliefs[key]=dict(confidence=confidence,stance=stance,source='combined_experience',origin=a['identity']['culture'])
        if len(beliefs)>32:del beliefs[min(beliefs,key=lambda c:beliefs[c]['confidence'])]
        if key not in beliefs:continue
        a['last_norm_combination']=p
        api.log(w,'ordinary_norm_combined',actor=k,claim=key,parents=[x,y],stance=stance)
