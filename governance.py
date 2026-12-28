"""Collective decisions and institutional life cycles. Funds never vanish."""
import money_units
import decision_records
import governance_boundary as gb
import history_base
import institutions as inst
import phenomena
import precedent
import procedure_versions
import stance_proposals
import stances
import structural_evolution as se

def enabled(w):return phenomena.enabled(w)
def settings(g):
    return g.setdefault('governance',{'join_trust':.45,'dues':g['dues'],'vote_threshold':.5,'practice':g.get('practice'),'mandate':g['kind']})

def propose(w,api,k,group,field,value,origin,refs=None):
    if not enabled(w):return False
    g=w.get('institutions',{}).get(group)
    if not g or g.get('status','active')!='active' or k not in g['members']:return False
    if not valid(w,g,field,value):return False
    row=g.setdefault('motions',[])
    if any(x['status']=='pending' and x['field']==field and (se.enabled(w) or x['value']==value) for x in row):return False
    if se.enabled(w) and settings(g).get(field)==value:return False
    row.append(dict(field=field,value=value,actor=k,origin=origin,period=w['period']+1,status='pending'))
    if refs and history_base.enabled(w):
        # A-1: the motion's sequential id and its grounds live in the
        # record layer; the motion row itself is unchanged.
        history_base.record_motion_refs(w,history_base.motion_id(group,len(row)-1),refs)
    api.log(w,'institution_motion',actor=k,institution=group,field=field,value=value,origin=origin)
    return True

def valid(w,g,field,v):
    if field=='dues':return type(v) is int and 0<=v<=1000 and (v>0 or g['kind'] not in ('mutual_aid','research_pool'))
    if field=='join_trust':return type(v) in (int,float) and .15<=v<=.85
    if field=='vote_threshold':return type(v) in (int,float) and .5<=v<=.8
    if field=='mandate':return v in inst.KINDS and v!='practice_network' and (g['dues']>0 or v not in ('mutual_aid','research_pool'))
    if field=='practice':return g['kind']=='practice_network' and v in ('learn','create','publication','research','trade','care','social','rest','training','aid','civic','maintenance','negotiation','family')
    if field=='stance':return stances.validate_value(w,g,v)
    return False

def preference(a,kind,practice):
    name=practice if kind=='practice_network' else 'aid' if kind=='mutual_aid' else 'research' if kind=='research_pool' else 'learn'
    return a['preferences'].get(name,.5)

def _apply_change(w,g,cfg,f,v,threshold=None):
    """One passed motion's live write, with its field side effects."""
    if f=='stance':
        # P6a: a stance is not a governance setting; applying it
        # appends a version record to the institution's stance chain
        # and leaves cfg untouched. N12 connection: the stamped
        # threshold is the one the motion was judged under (the
        # in-force procedure version's, or cfg when no version is
        # in force -- see _judge_motion).
        stances.apply_stance(w,g,v,cfg['vote_threshold'] if threshold is None else threshold);return
    cfg[f]=v
    if f=='dues':g['dues']=v
    elif f=='practice':g['practice']=v
    elif f=='mandate':
        g['kind']=v;g['practice']=None
        if se.enabled(w):cfg['practice']=None

def _judge_motion(w,g,m,cfg,yes,total):
    """Judge one motion; returns (passed, threshold applied).

    N12 connection: when procedure versions are enabled and a
    version is in force for this institution at the motion's own
    period, the motion is judged by procedure_versions.judge under
    that version -- an amending motion is judged under the old
    procedure -- and the applied threshold is the version's, which
    is also the threshold stamped on any stance record the motion
    applies. With no version in force the conventional live cfg
    threshold and its strict comparison apply, exactly as before
    the connection (the module's DEFAULT_PROCEDURE never replaces
    an institution's own cfg). judge/effective_procedure are pure
    reads: no state change, no RNG.
    """
    if procedure_versions.enabled(w):
        proc=procedure_versions.effective_procedure(w,g,m['period'])
        if proc['source']!='default':
            return procedure_versions.judge(w,g,m['period'],yes/total),proc['vote_threshold']
    return yes/total>cfg['vote_threshold'],cfg['vote_threshold']

def _procedure_threshold(w,g,period,cfg):
    """The vote threshold in force for `g` at `period`: the
    governing procedure version's when one is in force (N12),
    otherwise the institution's live cfg threshold. Used by the
    merge vote, which is not a motion and so does not go through
    _judge_motion (external review 2026-12-20, U-24: the merge
    path used to read cfg directly even while a version governed
    every ordinary motion)."""
    if procedure_versions.enabled(w):
        proc=procedure_versions.effective_procedure(w,g,period)
        if proc['source']!='default':
            return proc['vote_threshold']
    return cfg['vote_threshold']

def _policy_signature(w,g,period):
    """Settings as they actually govern `g` at `period`, for the
    rival-duplicate comparison in evolve().

    Finding 95: comparing the raw cfg dict alone treats two
    institutions as policy-identical when their cfg matches but an
    in-force procedure version gives one of them a different vote
    threshold (or review cooldown). The signature therefore
    replaces cfg's vote_threshold with the threshold in force and
    carries the version's review cooldown (None when no version
    governs)."""
    sig=dict(settings(g))
    sig['vote_threshold']=_procedure_threshold(w,g,period,sig)
    sig['review_cooldown']=None
    if procedure_versions.enabled(w):
        proc=procedure_versions.effective_procedure(w,g,period)
        if proc['source']!='default':
            sig['review_cooldown']=proc.get('review_cooldown')
    return sig

def vote(w,api,rid,g):
    cfg=settings(g);p=w['period']+1
    members=[k for k in g['members'] if api.live(w['actors'][k])]
    if not members:return
    # T3 (D3): with the boundary flag on, passed changes are collected
    # and applied together after the loop (see governance_boundary);
    # every motion in this round is judged against the settings as
    # they were when the round began. Flag off: immediate application,
    # exactly the pre-T3 behaviour.
    boundary=gb.enabled(w)
    deferred=[]
    pending_records=[]
    # Finding 15 (governance side): the threshold a passed
    # vote_threshold motion replaces, tracked across this round
    # because boundary application defers the cfg write.
    threshold_before=None
    for motion_index,m in enumerate(g.get('motions',[])):
        if m['status']!='pending' or m['period']>=p:continue
        f,v=m['field'],m['value']
        if not valid(w,g,f,v):
            # Finding 150: an invalidation records why and when, so
            # it can be told apart from a vote rejection afterwards.
            m['status']='invalidated';m['resolved']=p
            m['invalid_reason']='invalid_value';continue
        proc=None
        if f=='vote_threshold' and procedure_versions.enabled(w):
            proc=procedure_versions.effective_procedure(w,g,m['period'])
        if proc is not None and proc['source']!='default':
            # N12 (external review 2026-12-20, finding 5): while a
            # procedure version is in force for this institution,
            # judgments read the version's threshold, never cfg, so a
            # passed vote_threshold motion would rewrite cfg and the
            # rule-version record while changing nothing -- the record
            # would claim an effect it does not have. Such motions
            # are invalid while a version governs; the threshold is
            # changed by adopting a new procedure version instead.
            # Finding 150: the reason, the resolution period and the
            # governing procedure stay on the motion.
            m['status']='invalidated';m['resolved']=p
            m['invalid_reason']='procedure_version_in_force'
            m['invalid_procedure']=dict(source=proc['source'],vote_threshold=proc['vote_threshold'])
            continue
        # A-2 (P3): precedent correction from the institution's own
        # archive. Pure and deterministic -- no rng. When the precedent
        # flag is off the archive is not read at all and adj stays 0.
        # P6a: stance motions carry no scalar setting (f not in cfg),
        # so no precedent correction applies to them (ledger #44).
        adj=0.0
        if precedent.enabled(w) and f in cfg:
            adj,prec_refs=precedent.adjustment(
                w,rid,f,v,cfg[f],
                exclude_mid=history_base.motion_id(rid,motion_index))
            if prec_refs and history_base.enabled(w):
                # The precedents read for this decision stay on the
                # motion as precedent-type refs (record layer only;
                # decision_records below snapshots them).
                mid=history_base.motion_id(rid,motion_index)
                existing=history_base.motion_refs(w,mid)
                merged=existing+[r for r in prec_refs if r not in existing]
                if merged!=existing:
                    history_base.record_motion_refs(w,mid,merged)
        votes=[]
        for k in members:
            a=w['actors'][k];pref=preference(a,g['kind'],g.get('practice'));score=.52
            if f=='dues':
                if v>g['dues']:score=.22+.35*pref+(.18 if g['history'][-1: ] and g['history'][-1]['distributed'] else 0)
                else:score=.68
                if api.amount(w,k)<v+money_units.expense_reserve_cents(a['finances']['annual_expenses']):score=.06
            elif f=='join_trust':score=.55+(a.get('solidarity',.5)-.5)*(.6 if v<cfg[f] else -.6)
            elif f=='mandate':score=.5+.65*(preference(a,v,None)-pref)
            elif f=='practice':score=.5+.65*(preference(a,g['kind'],v)-pref)
            elif f=='vote_threshold':score=.55-.3*abs(v-.5)
            elif f=='stance':
                # P6a instrument scoring was a neutral base with a
                # mild solidarity tilt. P6b: belief-based scoring,
                # delegated to stances.vote_score (ledger #48); the
                # neutral P6a score is its no-belief fallback.
                score=stances.vote_score(w,g,k,a,v)
            score+=adj
            # Finding 151: for a stance motion the key carries the
            # semantic value (evidence list removed, see
            # stance_proposals.semantic_value), so changing only the
            # attached evidence does not move the vote's random
            # stream. Values without an evidence list keep exactly
            # the key they had before.
            key_value=stance_proposals.semantic_value(v) if f=='stance' else v
            r=api.rng(w,f'governance-vote:{rid}:{p}:{k}:{f}:{key_value}')
            votes.append(r.random()<max(0,min(1,score)))
        yes=sum(votes);passed,threshold=_judge_motion(w,g,m,cfg,yes,len(members))
        m.update(status='passed' if passed else 'rejected',yes=yes,no=len(members)-yes,resolved=p)
        if passed and f=='vote_threshold' and procedure_versions.enabled(w):
            # Record the replaced value on the motion itself, so
            # procedure_versions can re-judge periods before the
            # first threshold snapshot without reading current cfg.
            m['previous_value']=cfg['vote_threshold'] if threshold_before is None else threshold_before
            threshold_before=v
        # B-2: symmetric per-party record of this decision. The record
        # is written only after the outcome of execution is known, so
        # its execution field separates passing from being applied
        # (U-37). Recording only -- no rng, no log, nothing reads it
        # back here.
        record_args=None
        if history_base.enabled(w):
            record_args=(rid,history_base.motion_id(rid,motion_index),
                         m,members,votes,passed,p)
        if passed:
            if boundary:
                deferred.append((f,v,threshold))
                pending_records.append(record_args)
            else:
                _apply_change(w,g,cfg,f,v,threshold)
                if record_args:
                    decision_records.record_vote(
                        w,*record_args,execution='applied')
        elif record_args:
            decision_records.record_vote(
                w,*record_args,execution='rejected')
        api.log(w,'institution_vote',institution=rid,field=f,value=v,yes=yes,no=len(members)-yes,passed=passed)
    if boundary:
        # The boundary machinery's contract is (field, value) pairs;
        # the judged thresholds ride alongside in the same order and
        # are consumed one per application (only stance applications
        # read them, for the version record's stamp).
        thresholds=iter(t for _f,_v,t in deferred)
        gb.apply_at_boundary(g,cfg,[(f,v) for f,v,_t in deferred],p,
                             lambda g_,cfg_,f_,v_:_apply_change(w,g_,cfg_,f_,v_,next(thresholds)))
        # The deferred changes are now applied; only here do their
        # decision records get written, marked as applied (U-37).
        for record_args in pending_records:
            if record_args:
                decision_records.record_vote(
                    w,*record_args,execution='applied')

def close(w,api,rid,g,reason,recipient=None):
    if g.get('status','active')!='active':return
    amount=api.amount(w,g['account'])
    if recipient:
        if amount and not api.pay(w,g['account'],recipient,amount,'制度統合清算'):raise AssertionError('institution merge settlement failed')
    else:
        members=sorted(k for k in set(g['members'])|set(g.get('contributions',{})) if api.live(w['actors'][k]))
        # Actual contributors are the preferred residual owners.
        weights={k:g.get('contributions',{}).get(k,0) for k in members}
        if not sum(weights.values()):weights={k:1 for k in members}
        if weights:
            from real_economy import distribute
            for k,n in distribute(amount,weights).items():
                if n and not api.pay(w,g['account'],k,n,'制度解散清算'):raise AssertionError('institution dissolution settlement failed')
        elif amount and not api.pay(w,g['account'],api.BG,amount,'残余受領者なしの制度清算'):raise AssertionError('institution residual settlement failed')
    g.update(status='merged' if recipient else 'dissolved',closed=w['period']+1,close_reason=reason)
    api.log(w,'institution_'+g['status'],institution=rid,reason=reason,cents=amount)

def _procedure_in_force(w,g,period):
    """True when a procedure version governs `g` at `period`
    (the N12 connection in _judge_motion), so an ordinary
    vote_threshold motion would be invalidated at the vote."""
    return procedure_versions.enabled(w) \
        and procedure_versions.effective_procedure(w,g,period)['source']!='default'

def _stance_segment(w,api,rid,g,members,leader,p,r):
    # Stance adoption segment (stance_proposals unit, 2026-12-20):
    # a dedicated segment, with its own cooldown and probability,
    # so adoption proposals are not crowded out by the ordinary
    # lottery. The candidates are built by stance_proposals.candidates
    # (pure reads); the motion itself is an ordinary propose() and
    # the vote decides. Flag off: the segment does not run at all --
    # candidates() is not called, no rng is drawn and the
    # last_stance_proposal key is never made.
    conventions=stance_proposals.params(w)
    if stance_proposals.enabled(w) \
            and p-g.get('last_stance_proposal',-99)>=conventions['cooldown']:
        cands=stance_proposals.candidates(w,g,rid,members,actor=leader)
        if cands and r.random()<conventions['probability']:
            value,origin,refs=cands[0]
            if propose(w,api,leader,rid,'stance',value,origin,refs=refs):
                g['last_stance_proposal']=p

def endogenous_motion(w,api,rid,g,members,r):
    """A single evidence-driven motion per group after a cooldown."""
    p=w['period']+1
    if p-g.get('last_structural_motion',-99)<4:
        # Finding 147: the ordinary pool's cooldown does not govern
        # the stance segment. The segment runs on its own cooldown
        # even while the ordinary pool is silent; the leader draw
        # below happens only when the segment could actually run,
        # and with the stance-proposals flag off nothing is drawn.
        if members and stance_proposals.enabled(w) \
                and p-g.get('last_stance_proposal',-99)>=stance_proposals.params(w)['cooldown']:
            _stance_segment(w,api,rid,g,members,r.choice(members),p,r)
        return
    history=g['history'][-3:]
    if not history:return
    cfg=settings(g);last=history[-1];leader=r.choice(members);a=w['actors'][leader]
    # Grounds for A-1 refs: the history entries and past motions each
    # trigger actually read. Pure lookups -- no rng, no state change.
    last_ref=[history_base.history_ref(rid,last['period'])] if 'period' in last else []
    window_refs=[history_base.history_ref(rid,x['period']) for x in history if 'period' in x]
    proposals=[]
    if last['contributors']<.6*len(members) and g['dues']>1:
        minimum=1 if g['kind'] in ('mutual_aid','research_pool') else 0
        proposals.append(('dues',max(minimum,g['dues']//2),'low_participation',last_ref))
    if (g['kind'] in ('mutual_aid','research_pool') and last['distributed']>0 and last['balance']<last['distributed'] and g['dues']<1000 and api.amount(w,leader)>g['dues']*2):
        proposals.append(('dues',min(1000,g['dues']+max(1,g['dues']//4)),'funding_shortfall',last_ref))
    if last.get('blocked_trust',0)>=2 and cfg['join_trust']>.15 and a.get('solidarity',0)>.55:
        proposals.append(('join_trust',round(max(.15,cfg['join_trust']-.05),2),'excluded_contacts',last_ref))
    if len(history)==3 and all(not x['transfers'] and not x['distributed'] for x in history):
        # Compare the proposer's actual priorities, not a global optimal institution.
        current=preference(a,g['kind'],g.get('practice'))
        if g['kind']=='practice_network':
            observed={x['activity'] for x in a.get('observed_contacts',[]) if x['period']>=p-2}
            for act in sorted(observed):
                if act!=g['practice'] and valid(w,g,'practice',act) and preference(a,g['kind'],act)>current+.12:
                    proposals.append(('practice',act,'changed_practice',window_refs))
        for kind in sorted(inst.KINDS-{'practice_network',g['kind']}):
            if valid(w,g,'mandate',kind) and preference(a,kind,None)>current+.15:
                proposals.append(('mandate',kind,'low_realized_benefit',window_refs))
    recent=g.get('motions',[])[-6:]
    recent_base=len(g.get('motions',[]))-len(recent)
    blocked=[history_base.motion_ref(history_base.motion_id(rid,recent_base+i))
             for i,m in enumerate(recent) if m['status']=='rejected' and m.get('yes',0)>m.get('no',0)]
    # Finding 149: while a procedure version governs this
    # institution, an ordinary vote_threshold motion is invalidated
    # at the vote, so the endogenous pool does not generate one;
    # the threshold is changed by adopting a new procedure version.
    proc_in_force=_procedure_in_force(w,g,p)
    if blocked and cfg['vote_threshold']>.5 and not proc_in_force:
        proposals.append(('vote_threshold',round(max(.5,cfg['vote_threshold']-.05),2),'blocked_majority',blocked))
    contested=[history_base.motion_ref(history_base.motion_id(rid,recent_base+i))
               for i,m in enumerate(recent) if m['status']=='passed' and m.get('no',0)>=.35*(m.get('yes',0)+m.get('no',0))]
    if len(contested)>=2 and cfg['vote_threshold']<.8 and not proc_in_force:
        proposals.append(('vote_threshold',round(min(.8,cfg['vote_threshold']+.05),2),'contested_decisions',contested))
    # Avoid repeated votes on a failed motion, but permit later reconsideration.
    proposals=[(f,v,why,refs) for f,v,why,refs in proposals if not any(m['field']==f and p-m['period']<8 for m in recent)]
    if proposals and r.random()<.6:
        f,v,why,refs=r.choice(proposals)
        if propose(w,api,leader,rid,f,v,'ordinary:'+why,refs=refs):g['last_structural_motion']=p
    _stance_segment(w,api,rid,g,members,leader,p,r)

def judge_dissolution(evidence):
    window=evidence['window']
    entries=evidence['entries'][-window:]
    return len(entries)>=window and all(x['contributors']<evidence['threshold_contributors'] for x in entries)

def dissolution_evidence(g):
    window=3
    evidence=dict(rule='inactive_members',window=window,threshold_contributors=2,
                  entries=[dict(period=x['period'],contributors=x['contributors']) for x in g['history'][-window:]])
    evidence['decision']=judge_dissolution(evidence)
    return evidence

def judge_merge(evidence):
    return (evidence['common']>=evidence['common_min']
            and evidence['overlap_ratio']>=evidence['overlap_threshold']
            and evidence['policy_equal'] is not False
            and all(v['yes']>v['total']*v['threshold'] for v in evidence['votes']))

def evolve(w,api):
    if not enabled(w):return
    p=w['period']+1;groups=w.get('institutions',{})
    for rid,g in sorted(list(groups.items())):
        if g.get('status','active')!='active':continue
        vote(w,api,rid,g)
        evidence=dissolution_evidence(g)
        history=evidence['entries']
        if evidence['decision']:
            g['close_evidence']=evidence
            close(w,api,rid,g,'inactive_members');continue
        members=[k for k in g['members'] if api.live(w['actors'][k])]
        if not members:continue
        r=api.rng(w,f'governance:{rid}:{p}')
        # A dues motion is driven by the mismatch of activity and membership.
        if se.enabled(w):endogenous_motion(w,api,rid,g,members,r)
        elif history and history[-1]['contributors']<.6*len(members) and g['dues']>1 and r.random()<.6:
            minimum=1 if g['kind'] in ('mutual_aid','research_pool') else 0
            propose(w,api,r.choice(members),rid,'dues',max(minimum,g['dues']//2),'ordinary',
                    refs=[history_base.history_ref(rid,history[-1]['period'])] if 'period' in history[-1] else [])
        # Voluntary split requires actual polarization in members' directed trust
        # and at least two members in both groups. No spontaneous duplicated assets.
        if len(members)>=6 and r.random()<.12:
            leader=r.choice(members)
            dissent=[k for k in members if k!=leader and w['ties'].get(k+':'+leader,{}).get('conflict',0)>.40]
            rest=[k for k in members if k not in dissent]
            if len(dissent)>=2 and len(rest)>=2:
                # Both sides must have internal support for the division.
                def cohesion(ids):
                    return sum(w['ties'].get(i+':'+j,{}).get('trust',0) for i in ids for j in ids if i!=j)/max(1,len(ids)*(len(ids)-1))
                if min(cohesion(dissent),cohesion(rest))>.40:
                    child=rid+':split:'+str(p)
                    op={'op':'organize','kind':g['kind'],'dues_cents':g['dues']}
                    if g['kind']=='practice_network':op['practice']=g['practice']
                    inst.found(w,dissent[0],child,op,api.log)
                    new=groups[child];new.update(members=dissent,origin='split',parent=rid,status='active')
                    g['members']=rest
                    contrib=g.get('contributions',{});new['contributions']={k:contrib.pop(k) for k in dissent if k in contrib}
                    n=api.amount(w,g['account'])*len(dissent)//len(members)
                    if n and not api.pay(w,g['account'],new['account'],n,'制度分裂の持分'):raise AssertionError('institution split share payment failed')
                    api.log(w,'institution_split',institution=rid,child=child,members=len(dissent),cents=n)
    # Existing comparable groups may combine with revealed common membership,
    # only if both memberships approve. Restrict comparison to local kind.
    buckets={}
    for rid,g in sorted(groups.items()):
        if g.get('status','active')!='active' or len(g['members'])<2:continue
        key=(g['site'],g['kind'],g.get('practice'))
        buckets.setdefault(key,[]).append(rid)
    member_sets={rid:set(groups[rid]['members']) for ids in buckets.values() for rid in ids}
    for ids in buckets.values():
        for i,x in enumerate(ids):
            a=groups[x]
            if a.get('status','active')!='active':continue
            for y in ids[i+1:]:
                b=groups[y]
                if b.get('status','active')!='active':continue
                policy_equal=None
                if se.enabled(w) and (a.get('alternative_of')==y or b.get('alternative_of')==x):
                    # A rival with a different price/policy is not automatically a duplicate.
                    if a['dues']!=b['dues'] or _policy_signature(w,a,p)!=_policy_signature(w,b,p):continue
                    policy_equal=True
                aa=member_sets[x];bb=member_sets[y];common=aa&bb
                common_min,overlap_threshold=2,.6
                if len(common)<common_min:continue
                ratio=len(common)/min(len(aa),len(bb))
                if ratio<overlap_threshold:continue
                r=api.rng(w,f'governance-merge:{p}:{x}:{y}')
                # Members vote using overlap and dues, not an unconditional merge.
                # Each side is judged under the threshold in force for
                # its own institution at this period -- the governing
                # procedure version's when one is in force, cfg
                # otherwise (U-24) -- and that applied threshold is
                # what the merge evidence records.
                def yes(group,other):
                    count=sum(r.random()<(.8 if k in common else .35)+(.1 if other['dues']<=group['dues'] else -.1) for k in group['members'])
                    threshold=_procedure_threshold(w,group,p,settings(group))
                    return count>len(group['members'])*threshold,count,threshold
                passed,yes_a,threshold_a=yes(a,b)
                if not passed:continue
                passed,yes_b,threshold_b=yes(b,a)
                if not passed:continue
                # The evidence is recorded on b (the institution being
                # closed into x), so self is b/y and other is a/x.
                b['close_evidence']=dict(
                    rule='overlap',period=p,other=x,members_self=len(bb),members_other=len(aa),
                    common=len(common),common_min=common_min,overlap_ratio=ratio,
                    overlap_threshold=overlap_threshold,policy_equal=policy_equal,
                    dues_self=b['dues'],dues_other=a['dues'],
                    votes=[dict(yes=yes_b,total=len(bb),threshold=threshold_b),
                           dict(yes=yes_a,total=len(aa),threshold=threshold_a)],decision=True)
                member_sets[x]=aa|bb
                a['members']=sorted(member_sets[x])
                for k,n in b.get('contributions',{}).items():a.setdefault('contributions',{})[k]=a.setdefault('contributions',{}).get(k,0)+n
                close(w,api,y,b,'overlap',a['account']);b['merged_into']=x
                api.log(w,'institution_merge',institution=x,other=y,members=len(a['members']))
