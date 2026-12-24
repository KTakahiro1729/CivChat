"""Actual segregated research cash. Contributions are voluntary and conserved.

Reading note (fixed 2026-12-20, large-review package 3 #7): the lab's
'research_credit' is NOT an independent fund. It is a mirror of the real
segregated account's balance: begin() and spend() set it to
api.amount(w, ACCOUNT) after real transfers succeed, and no code path
spends research_credit itself (spend() checks and pays the real account;
mining_lab / early_mining likewise go through the real account). Do not
add research_credit to the account balance or to any other cash figure:
that double-counts the same money. 'legacy_credit' is only a preserved
copy of the pre-account value, not spendable funds either.
"""
import money_units
ACCOUNT='research:09'

def begin(w,api,lab):
    w['money'].setdefault(ACCOUNT,0)
    if 'legacy_credit' not in lab:lab['legacy_credit']=lab.get('research_credit',0)
    owner='09';period=w['period']+1;a=w['actors'][owner]
    contributors=[owner]
    # People/institutions connected to the workshop or a known researcher.
    qualified=lab.get('qualified',['01','02'])
    candidates=set(w['neighbors'].get(owner,[]))
    for k in qualified:
        candidates.update(w['neighbors'].get(k,[]))
    contributors+=sorted(k for k in candidates if k!=owner and k in w['actors'] and api.live(w['actors'][k]))
    observed=[x for x in lab.get('trials',[])[-24:] if x['status']=='observed']
    confidence=.4+.6*len(observed)/max(1,min(24,len(lab.get('trials',[]))))
    history=lab.setdefault('funding',[])
    for k in contributors:
        b=w['actors'][k];is_owner=k==owner
        ties=[w['ties'].get(k+':'+j,{}).get('trust',0) for j in [owner,*qualified]]
        known=max(ties,default=0)
        # A known researcher/owner relationship is required; no arbitrary global sponsors.
        if not is_owner and (known<.5 or b['preferences'].get('research',0)<.45):continue
        due=b.get('due',0)+b.get('arrears',0)
        cushion=money_units.expense_reserve_cents(b['finances']['annual_expenses'])
        available=max(0,api.amount(w,k)-due-cushion)
        willingness=b['preferences'].get('research',0)
        if not is_owner and api.rng(w,f'research-sponsor:{period}:{k}').random()>willingness*known*confidence:continue
        rate=.15 if is_owner else .05*willingness*confidence
        n=min(available,round(money_units.quarterly_cents(b['finances']['annual_receipts'])*rate))
        if n and api.pay(w,k,ACCOUNT,n,'研究資金拠出'):
            history.append(dict(period=period,actor=k,cents=n));api.log(w,'research_funding',actor=k,peer=owner,cents=n)
    lab['research_credit']=api.amount(w,ACCOUNT)
    return ACCOUNT

def spend(w,api,lab,n,kind):
    if n<0 or n>api.amount(w,ACCOUNT):return False
    if not api.pay(w,ACCOUNT,api.BG,n,'初期採掘研究:'+kind):return False
    lab['research_credit']=api.amount(w,ACCOUNT)
    lab['spent'][kind]=lab['spent'].get(kind,0)+n
    return True
