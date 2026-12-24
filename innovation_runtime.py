"""Concrete reusable implementation mechanisms for individually authored ideas.
Every rule carries a separately selected specification and is activated by real
time, affordability, choice and skill. No generated text is executed.

Declared randomness design: run() draws one RNG stream per
innovation and period and shares it across joining, practice
selection, skill checks and trades. The stream is separate from
daily-life randomness and fully reproducible, but it is not
split by purpose: adding or removing a joining candidate shifts
the values later skill checks see. Treatment comparisons must
not assume per-purpose common random numbers inside a run."""
import hashlib
import mining_lab as ml, reforms as rf, institutions as inst
import sf_mode
MODES={'habit','tool','record','aid','group','lab','contract','ritual','trial','loan','credit_sale'}
def validate(s):
    if s['mode'] not in MODES or s['activity'] not in ('work','production','research','maintenance','learn','create','social','rest','trade','care','training','aid','family','civic','negotiation','publication','service','investment'):raise ValueError(s)
    for key,minimum in [('hours',1),('cents',0),('transfer',0),('price',0)]:
        if key in s and (type(s[key]) is not int or s[key]<minimum):raise ValueError('invalid '+key)
    if s['mode'] in ('loan','credit_sale') and (type(s.get('term',1)) is not int or not 1<=s.get('term',1)<=40):raise ValueError('invalid contract term')
    if s['mode']=='lab':assert s['family'] in ml.PROTOCOLS and 2<=s['lead'] and 1<=s['chars'] and 1<=s['repeats']<=3
    if s['mode']=='group':inst.validate(dict(op='organize',kind=s['kind'],dues_cents=s.get('dues',0),**({'practice':s['activity']} if s['kind']=='practice_network' else {})))
    return True
def run(w,p,rec,state,api,actor,s):
    if not sf_mode.enabled(w) and s['mode']=='lab':return
    k=rec['actor'];mode=s['mode'];act=s['activity'];people=w['actors'];a=people[k];rid=rec['id'];period=w['period'];r=api.rng(w,f'innovation:{rid}:{period}')
    if mode in ('lab','group') and state.get('established'):return
    if not api.live(a) and not state.get('members'):return
    members=state.setdefault('members',[k] if api.live(a) else [])
    # Only actual contacts learn a practice from adopters. Collective origin starts
    # with the originator, not a fabricated pre-existing adoption count.
    members[:]=[j for j in members if api.live(people[j])]
    if not members:return
    # Diffusion requires a verified success: successes is only incremented
    # below when an implementation actually produced its effect (E1/E2), so a
    # skill check that led to no contract, transfer or object cannot spread.
    if mode not in ('lab','group') and state.get('successes',0):
        # Evaluation order must not depend on actor IDs (which correlate with
        # birth order): order candidates by a replayable hash of the
        # innovation, period and candidate instead of sorting by ID (E4).
        # This consumes no draws from the shared innovation stream.
        member_set=set(members)
        candidates=sorted({j for i in members for j in w['neighbors'].get(i,[]) if j not in member_set and api.live(people[j]) and people[j]['location']==people[i]['location'] and (s.get('cross',False) or rf.scope(people[j])==rf.scope(people[i]))},
                          key=lambda j:hashlib.sha256(f'innovation-diffusion:{rid}:{period}:{j}'.encode()).hexdigest())
        for j in candidates[:12]:
            trust=max((w['ties'].get(j+':'+i,{}).get('trust',0) for i in members),default=0)
            if trust>.4 and r.random()<.12*people[j]['preferences'].get(act,.5):
                members.append(j);state['joins']=state.get('joins',0)+1;api.log(w,'innovation_join',actor=j,innovation=rid)
    # Practice is capped at 24 per period, but the window rotates by period
    # so members past the first 24 also get practice turns while earlier
    # members stay alive (E3). Rotation is a pure function of the period and
    # consumes no draws from the shared innovation stream.
    practitioners=members
    if len(members)>24:
        start=(period*24)%len(members)
        practitioners=[members[(start+i)%len(members)] for i in range(24)]
    for j in practitioners:
        b=people[j];pref=b['preferences'].get(act,.5)
        if mode=='lab' and (j!=k or not (j=='09' or j in w.get('mining_authorized',[]))):continue
        if r.random()>.3+.45*pref:continue
        h=s.get('hours',3);c=s.get('cents',10)
        if b['hours']<h or w['money'][j]<c:continue
        if c and not api.pay(w,j,api.BG,c,'創発試行:'+rec['name']):continue
        b['hours']-=h;state['attempts']=state.get('attempts',0)+1
        skill=s.get('skill',api.LIB.get(act,(0,0,0,'work'))[3]);prob=.28+.6*b['skills'].get(skill,.5)
        success=r.random()<prob
        state['last_period']=period+1
        if not success:
            # One definition of success for the event and the counters
            # (review 38/154): success means the implementation
            # actually produced its effect. A failed skill check is
            # logged with success=False, exactly as it is counted.
            state['failures']=state.get('failures',0)+1
            api.log(w,'innovation_attempt',actor=j,innovation=rid,success=False)
            b['preferences'][act]=api.clamp(pref-.004);continue
        # A passed skill check is not yet a success: successes (and the
        # knowledge / last_success records) are only updated at the end of
        # the loop, when the implementation branch below has actually
        # produced its effect (E1). Branches set implemented=True.
        implemented=False
        if mode=='lab':
            op=dict(op='lab_protocol',family=s['family'],lead=s['lead'],chars=s['chars'],repeats=s['repeats'])
            try:ml.validate_protocol(w,j,op)
            except ValueError:
                # Blocked is a detail of unrealized, not a fourth
                # bucket: attempts must equal successes + failures +
                # unrealized (review 39), so a validation-blocked
                # attempt is counted as unrealized (and as blocked).
                state['blocked']=state.get('blocked',0)+1
                state['unrealized']=state.get('unrealized',0)+1
                api.log(w,'innovation_attempt',actor=j,innovation=rid,success=False)
                continue
            w.setdefault('mining_protocols',{})[rid]={**op,'origin':j,'name':rec['name']}
            api.log(w,'mining_protocol_registered',actor=j,protocol=rid);state['established']=True;implemented=True
        elif mode=='group':
            op=dict(op='organize',kind=s['kind'],dues_cents=s.get('dues',0))
            if s['kind']=='practice_network':op['practice']=act
            inst.found(w,j,rid,op,api.log);state['established']=True;implemented=True
        elif mode in ('tool','record'):
            kind='equipment' if mode=='tool' else s.get('kind','teaching_material')
            owned=[i for i in b['known_objects'] if w['objects'][i]['topic']==rec['name'] and rf.owns(w,j,i)]
            if not owned:
                oid=api.make(w,j,kind,rec['name'],1,s.get('price',120))
                if mode=='tool':w['objects'][oid]['function']=dict(effect='equipment',target=act,scope=rf.scope(b))
                elif s.get('target'):w['objects'][oid]['function']=dict(effect='learning',target=s['target'],scope=rf.scope(b))
                state['objects']=state.get('objects',0)+1
                if s.get('sell'):
                    peers=[x for x in w['neighbors'].get(j,[]) if api.live(people[x]) and people[x]['location']==b['location']]
                    if peers and api.sell(w,j,r.choice(peers),r,only=[oid]):state['sales']=state.get('sales',0)+1
                implemented=True
            # Already owning the object does NOT count (review
            # 40/162): holding an existing object produced nothing in
            # this attempt, so it falls through as unrealized instead
            # of inflating the success count on every skill pass.
        elif mode in ('loan','credit_sale'):
            import contracts
            goods=[oid for oid in b['known_objects'] if w['objects'][oid]['owner']==j and w['objects'][oid]['units']>0 and (mode!='loan' or w['objects'][oid]['kind']=='equipment')]
            peers=[x for x in w['neighbors'].get(j,[]) if api.live(people[x]) and people[x]['location']==b['location']]
            if goods and peers and contracts.issue(w,api,j,r.choice(peers),r.choice(goods),mode,s.get('term',1)):
                state['contracts']=state.get('contracts',0)+1;implemented=True
        elif mode in ('aid','contract','ritual'):
            peers=[x for x in w['neighbors'].get(j,[]) if api.live(people[x]) and people[x]['location']==b['location']]
            if peers:
                peer=r.choice(peers);t=api.relation(w,j,peer);q=api.relation(w,peer,j)
                if r.random()<q['trust']+.1:
                    if mode=='aid':
                        n=min(s.get('transfer',50),w['money'][j]);ok=bool(n and api.pay(w,j,peer,n,rec['name']))
                        if ok:state['transferred']=state.get('transferred',0)+n
                    elif mode=='contract':
                        ok=api.sell(w,j,peer,r) or api.sell(w,peer,j,r)
                    else:ok=True;b['mood']=api.clamp(b['mood']+.015)
                    if ok:
                        for rel in (t,q):rel['trust']=api.clamp(rel['trust']+.012);rel['affinity']=api.clamp(rel['affinity']+.008)
                        state['interactions']=state.get('interactions',0)+1;implemented=True
        else:
            b['preferences'][act]=api.clamp(pref+s.get('change',.012));b['habits'][act]=api.clamp(b['habits'].get(act,0)+.025)
            if mode=='trial':state['observations']=state.get('observations',0)+1
            implemented=True
        if implemented:
            state['successes']=state.get('successes',0)+1
            if rec['name'] not in b['knowledge']:b['knowledge'].append(rec['name'])
            state['last_success']=period+1
        else:
            # The skill check passed but the implementation produced
            # nothing (no goods or peers, a refused contract, a failed
            # transfer or sale): counted separately, never as a success.
            state['unrealized']=state.get('unrealized',0)+1
        # The attempt event is logged only now, with the same
        # definition the counters use: success == implemented.
        api.log(w,'innovation_attempt',actor=j,innovation=rid,success=implemented)
