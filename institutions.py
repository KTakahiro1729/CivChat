"""Voluntary local institutions: proposals are not policies or automatic adoption."""
import money_units
import appellations
import structural_evolution as se
KINDS={'mutual_aid','knowledge_commons','open_license','research_pool','practice_network'}
def validate(op):
    if set(op)!=({'op','kind','dues_cents','practice'} if op.get('kind')=='practice_network' else {'op','kind','dues_cents'}) or op['kind'] not in KINDS or type(op['dues_cents']) is not int or not 0<=op['dues_cents']<=1000:
        raise ValueError('institution requires kind and dues_cents 0..1000')
    if op['kind']=='practice_network' and op.get('practice') not in ('learn','create','publication','research','trade','care','social','rest','training','aid','civic','maintenance','negotiation','family'):raise ValueError('unknown practice')
    if op['kind'] in ('mutual_aid','research_pool') and op['dues_cents']==0:raise ValueError('pool requires contributions')

def found(w,k,rid,op,log):
    groups=w.setdefault('institutions',{})
    if rid in groups:return
    account='institution:'+rid;w['money'][account]=0
    a=w['actors'][k];groups[rid]=dict(founder=k,site=a['location'],kind=op['kind'],dues=op['dues_cents'],account=account,members=[k],formed=w['period']+1,history=[],practice=op.get('practice'))
    appellations.record_formation(w,'institution',rid,dict(founder=k,site=a['location'],kind=op['kind'],dues=op['dues_cents'],practice=op.get('practice'),formed=w['period']+1))
    import lifecourse;lifecourse.record_transition(w,k,'membership',None,rid,0)
    log(w,'institution_founded',actor=k,institution=rid,category=op['kind'])

def run(w,pay,log,rng,live):
    for rid,g in sorted(w.get('institutions',{}).items()):
        if g.get('status','active')!='active':continue
        structural=se.enabled(w);period=w['period']+1
        # B-10: when the institution's medium stance states a dues
        # rate (dues_units of the designated object), dues may be
        # discharged in that object; members short of stock pay the
        # ordinary cash dues. The rate is the stance's own content.
        dues_terms=None
        if w.get('media_enabled'):
            import media
            dues_terms=media.dues_terms(w,g)
        dues_oid,dues_units=dues_terms if dues_terms else (None,None)
        if structural:se.prune_departures(g,period)
        members=[k for k in g['members'] if live(w['actors'][k]) and w['actors'][k]['location']==g['site']]
        # Members filtered out here (death, relocation) leave the roster
        # through this rebuild only; record the membership ending so the
        # transition is not lost (U-42).
        for k in g['members']:
            if k not in set(members):
                import lifecourse;lifecourse.record_transition(w,k,'membership',rid,None,0)
                log(w,'institution_leave',actor=k,institution=rid,
                    reason='relocation' if live(w['actors'][k]) else 'death')
        # Candidates must actually know a member; no mass assignment.
        member_ids=set(members);ties=w['ties'];threshold=g.get('governance',{}).get('join_trust',.45)
        contacts=sorted({j for k in members for j in w['neighbors'].get(k,[]) if j not in member_ids})
        blocked_trust=0
        for j in contacts:
            b=w['actors'][j]
            if structural and not se.can_rejoin(g,j,period):continue
            if not live(b) or b['location']!=g['site'] or b.get('arrears',0):continue
            # Joining needs the means to pay dues: cash, or enough
            # stock of the designated object when the stance states
            # a dues rate in it.
            if w['money'][j]<g['dues'] and not (dues_terms and b.get('inventory',{}).get(dues_oid,0)>=dues_units):continue
            prefix=j+':'
            if not any(ties.get(prefix+k,{}).get('trust',0)>=threshold for k in members):
                if structural:blocked_trust+=1
                continue
            pref=b['preferences'].get(g['practice'] if g['kind']=='practice_network' else 'research' if g['kind']=='research_pool' else 'learn' if g['kind'] in ('knowledge_commons','open_license') else 'aid',.5)
            motive=max(pref,b.get('solidarity',0)) if g['kind']=='mutual_aid' else pref
            if rng(w,f'institution-join:{w["period"]}:{rid}:{j}').random()<.25*motive:
                members.append(j);member_ids.add(j);log(w,'institution_join',actor=j,institution=rid,category=g['kind'])
                import lifecourse;lifecourse.record_transition(w,j,'membership',None,rid,0)
        paid=[]
        unpaid_reasons={}
        inactive=g.setdefault('inactive_seasons',{})
        for k in members:
            b=w['actors'][k]
            if b.get('arrears',0) or b['hours']<2:
                unpaid_reasons[k]='arrears' if b.get('arrears',0) else 'hours'
                inactive[k]=inactive.get(k,0)+1;continue
            # Medium dues first when the stance states a rate: the
            # object moves through media.settle, and a member short
            # of stock falls through to the cash path below (the
            # cash reserve guard applies only there, since paying in
            # the object does not touch the cash reserve).
            settled=False
            if dues_terms:
                import media
                settled=media.settle(w,None,k,g['account'],g,dues_units)
                if settled:
                    # The payer treated the object as the settlement
                    # medium; record that acceptance experience.
                    # Falling back for lack of stock is not a
                    # refusal and records nothing.
                    media.observe_acceptance(w,k,dues_oid,True)
                    log(w,'institution_dues_medium',actor=k,institution=rid,object=dues_oid,units=dues_units)
            if settled:
                paid.append(k);b['hours']-=2;inactive[k]=0
                if w.get('social_dynamics_version'):
                    # Contributions are the cash-denominated weight
                    # record; a medium payment counts at the dues
                    # amount it discharged, like a cash payment.
                    c=g.setdefault('contributions',{});c[k]=c.get(k,0)+g['dues']
                continue
            if w['money'][k]-g['dues']<money_units.expense_reserve_cents(b['finances']['annual_expenses']):
                unpaid_reasons[k]='reserve'
                inactive[k]=inactive.get(k,0)+1;continue
            if pay(w,k,g['account'],g['dues'],'自主制度会費'):
                paid.append(k);b['hours']-=2;inactive[k]=0
                if w.get('social_dynamics_version'):
                    c=g.setdefault('contributions',{});c[k]=c.get(k,0)+g['dues']
        departed=[k for k in members if inactive.get(k,0)>=4]
        for k in departed:
            members.remove(k);inactive.pop(k,None);log(w,'institution_leave',actor=k,institution=rid)
            import lifecourse;lifecourse.record_transition(w,k,'membership',rid,None,0)
            if structural:se.departed(g,k,period,'affordability')
        if w.get('social_dynamics_version'):
            recent=g['history'][-3:]
            if g['dues'] and len(recent)==3 and all(not x['transfers'] and not x['distributed'] for x in recent):
                for k in list(members):
                    if k!=g['founder'] and rng(w,f'institution-voluntary-leave:{w["period"]}:{rid}:{k}').random()<.10:
                        members.remove(k);inactive.pop(k,None);log(w,'institution_leave',actor=k,institution=rid,reason='low_realized_benefit')
                        import lifecourse;lifecourse.record_transition(w,k,'membership',rid,None,0)
                        if structural:se.departed(g,k,period,'low_realized_benefit')
        g['members']=members
        distributed=0;transfers=0
        session=None
        if len(members)>=2 and g['kind']=='mutual_aid':
            needy=[k for k in members if w['actors'][k].get('arrears',0)>0 or w['money'][k]<500]
            needy_ids=set(needy)
            yes=sum(w['actors'][k].get('solidarity',0)>.45 or k in needy_ids for k in members)
            if yes*2>len(members):
                for k in needy:
                    n=min(500,w['money'][g['account']])
                    if n and pay(w,g['account'],k,n,'自主共済給付'):distributed+=n;log(w,'institution_aid',actor=k,institution=rid,cents=n)
        elif len(members)>=2 and g['kind']=='knowledge_commons':
            session=dict(members_present=list(members),paid=list(paid),unpaid_reason={k:unpaid_reasons[k] for k in members if k in unpaid_reasons},teachers={},no_work=[])
            # Share only information actually known and held by a consenting participant.
            known_by_member={j:set(w['actors'][j]['known_objects']) for j in members}
            objects=w['objects']
            for k in paid:
                a=w['actors'][k]
                oid=next((i for i in reversed(a['known_objects']) if objects[i]['kind'] in ('research_report','publication','teaching_material') and objects[i]['creator']==k),None)
                if oid is None:session['no_work'].append(k)
                if oid is None:continue
                session['teachers'][k]=oid
                for j in members:
                    if j!=k and oid not in known_by_member[j]:
                        known_by_member[j].add(oid);w['actors'][j]['known_objects'].append(oid);transfers+=1
                        log(w,'institution_knowledge',actor=k,peer=j,institution=rid,object=oid)
        elif len(members)>=2 and g['kind']=='open_license':
            # Joining is consent to grant fellow members use of holder's existing method;
            # ownership and nonmember license terms don't change.
            for k in paid:
                for oid in w['actors'][k].get('rights',[]):
                    if w['methods'][oid]['holder']!=k:continue
                    for j in members:
                        b=w['actors'][j];current=w['methods'].get(b.get('method'),{}).get('level',0)
                        if w['methods'][oid]['level']>current:
                            b['method']=oid
                            if oid not in b['known_objects']:b['known_objects'].append(oid)
                            w['licenses'].append(dict(period=w['period']+1,holder=k,user=j,method=oid,fee=0))
                            transfers+=1;log(w,'institution_license',actor=k,peer=j,institution=rid,object=oid,cents=0)
        elif len(members)>=2 and g['kind']=='research_pool':
            # Elected funding to an actual local research-capable member; recipient
            # creates no result automatically and can decide how to spend it.
            eligible=[k for k in members if 'research' in w['actors'][k]['special'] or w['actors'][k].get('evidence')]
            if eligible and sum(w['actors'][k]['preferences']['research']>.5 for k in members)*2>len(members):
                recipient=max(eligible,key=lambda k:(w['actors'][k]['skills']['research'],k))
                n=min(2000,w['money'][g['account']])
                if n and pay(w,g['account'],recipient,n,'共同研究助成'):
                    distributed=n;log(w,'institution_research_grant',actor=recipient,institution=rid,cents=n)
        elif len(members)>=2 and g['kind']=='practice_network':
            # Social reinforcement only when a member has observed the same
            # practice with other members in real successful contacts.
            member_ids=set(members)
            for k in members:
                b=w['actors'][k];practice=g['practice']
                contacts=any(x['period']>=w['period']-1 and x['activity']==practice and x['peer'] in member_ids for x in b.get('observed_contacts',[]))
                # Reinforcement requires the observed contact above: a
                # merely personal success in recent memory does not
                # count as the institution working (U-40). And the
                # transfer is counted only when the preference actually
                # moved; a member already at the cap contributes no
                # outcome (U-41).
                if contacts:
                    raised=min(1,b['preferences'][practice]+.025)
                    if raised>b['preferences'][practice]:
                        b['preferences'][practice]=raised
                        transfers+=1;log(w,'institution_practice',actor=k,institution=rid,practice=practice)
        g['history'].append(dict(period=w['period']+1,members=len(members),contributors=len(paid),active_participants=len(paid),distributed=distributed,transfers=transfers,balance=w['money'][g['account']]))
        if session is not None:g['history'][-1]['knowledge_session']=session
        if structural:
            g['history'][-1]['blocked_trust']=blocked_trust
            if g.get('phenomenon') and (transfers or distributed):
                import phenomena
                phenomena.institution_support(w,g,rid,paid,transfers,distributed,log)
