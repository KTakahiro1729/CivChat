"""Reusable obligations; settlement never invents money or changes past sales."""
import math

import econ_base
import econ_records
import money_units
import sectors
import world_laws
import axiom_records
_SETTLE_CHOICES=('currency','medium','in_kind','labor')
def _denomination_choice(w,kind,denomination,subject):
    """Validate an N3 settlement-denomination choice at issue time.

    Returns None when no (non-default) denomination is to be stored on
    the ledger row -- the row then keeps exactly its current shape --
    or a (denomination, subject) pair to store. A choice is only
    available while the generalized substrate (econ_base) is enabled,
    and loans are not generalizable: they stay settled in kind.
    """
    if denomination is None and subject is None:return None
    if not econ_base.enabled(w):raise ValueError('settlement denomination requires the econ base')
    if kind=='loan':raise ValueError('loans settle in kind; denomination is not a choice')
    if denomination is None:raise ValueError('a settlement subject needs a denomination')
    if denomination not in _SETTLE_CHOICES:raise ValueError('unknown settlement denomination')
    if denomination=='in_kind':
        if not isinstance(subject,dict) or set(subject)!={'object','units'}:raise ValueError('in_kind subject is {object, units}')
        if subject['object'] not in w.get('objects',{}):raise ValueError('in_kind subject object does not exist')
        if type(subject['units']) is not int or subject['units']<1:raise ValueError('in_kind subject units must be a positive int')
    elif denomination=='labor':
        # {hours} alone keeps its current meaning (time spent, no
        # designated act). {hours, sector} designates the act: work
        # in one of the five sectors, whose effect at settlement is
        # an addition to that sector's output in the creditor's
        # market. The sector is validated here, at issue time, so a
        # designation that cannot take effect is refused before it
        # is recorded rather than discovered at settlement.
        if not isinstance(subject,dict) or set(subject) not in ({'hours'},{'hours','sector'}):raise ValueError('labor subject is {hours} or {hours, sector}')
        if isinstance(subject['hours'],bool) or not isinstance(subject['hours'],(int,float)) or not math.isfinite(subject['hours']) or subject['hours']<=0:raise ValueError('labor subject hours must be positive and finite')
        if 'sector' in subject and subject['sector'] not in sectors.SECTORS:raise ValueError('labor subject sector must be one of the five sectors')
    elif subject is not None:raise ValueError('currency/medium denominations take no subject')
    if denomination==econ_base.default_denomination(kind):return None
    return denomination,dict(subject) if isinstance(subject,dict) else subject
def issue(w,api,lender,borrower,oid,kind,term=1,denomination=None,subject=None):
    choice=_denomination_choice(w,kind,denomination,subject)
    def offer(result,cents=0):
        # B08: no party-refusal path exists here; gates are either
        # the credit rule (blocked_by_rule) or other conditions.
        axiom_records.record_contract_offer(
            w,kind,term,result,cents,lender,borrower)
    if term<1 or term>40 or lender==borrower:
        offer('infeasible_other');return False
    o=w['objects'][oid];a,b=w['actors'][lender],w['actors'][borrower]
    if not api.live(a) or not api.live(b) or a['location']!=b['location'] or o['owner']!=lender or o['units']<1:
        offer('infeasible_other');return False
    if w['ties'].get(borrower+':'+lender,{}).get('trust',0)<.45:
        offer('infeasible_other');return False
    ledger=w.setdefault('contracts',{})
    if any(x['borrower']==borrower and x['object']==oid and x['status']=='open' for x in ledger.values()):
        offer('infeasible_other');return False
    if kind=='loan' and o['kind']!='equipment':
        offer('infeasible_other');return False
    if kind not in ('loan','credit_sale'):raise ValueError('unknown contract')
    if kind=='credit_sale' and o['price']<=0:
        offer('infeasible_other');return False
    if not world_laws.credit_allows(w,api,lender,borrower,term,kind):
        offer('blocked_by_rule',o['price'] if kind=='credit_sale' else 0)
        return False
    cid='C'+str(len(ledger)+1)
    dest='inventory' if kind=='credit_sale' else 'borrowed_equipment'
    moved=econ_base.move_owner_stock(w,lender,borrower,oid,1,dest)
    assert moved  # stock and parties were checked above
    ledger[cid]=dict(id=cid,kind=kind,lender=lender,borrower=borrower,object=oid,due=w['period']+1+term,amount=o['price'] if kind=='credit_sale' else 0,status='open')
    if choice is not None:ledger[cid]['denomination'],ledger[cid]['subject']=choice
    issued=api.log(w,'contract_issued',actor=lender,peer=borrower,contract=cid,category=kind,object=oid,due=ledger[cid]['due'])
    if econ_records.enabled(w):econ_records.record_issue(w,ledger[cid],issued)
    offer('accepted',o['price'] if kind=='credit_sale' else 0)
    return True

def cash_loan(w,api,lender,borrower,cents,term=3,denomination=None,subject=None):
    choice=_denomination_choice(w,'cash_loan',denomination,subject)
    def offer(result):
        axiom_records.record_contract_offer(
            w,'cash_loan',term,result,
            cents if type(cents) is int else 0,lender,borrower)
    if type(cents) is not int or cents<=0 or not 1<=term<=40 or lender==borrower:
        offer('infeasible_other');return False
    a,b=w['actors'][lender],w['actors'][borrower]
    if not api.live(a) or not api.live(b) or a['location']!=b['location']:
        offer('infeasible_other');return False
    if w['ties'].get(borrower+':'+lender,{}).get('trust',0)<.60:
        offer('infeasible_other');return False
    ledger=w.setdefault('contracts',{})
    if any(x['borrower']==borrower and x['kind']=='cash_loan' and x['status']=='open' for x in ledger.values()):
        offer('infeasible_other');return False
    if not world_laws.credit_allows(w,api,lender,borrower,term,'cash_loan'):
        offer('blocked_by_rule');return False
    if not api.pay(w,lender,borrower,cents,'現金信用貸出'):
        offer('infeasible_other');return False
    cid='C'+str(len(ledger)+1)
    ledger[cid]=dict(id=cid,kind='cash_loan',lender=lender,borrower=borrower,object=None,due=w['period']+1+term,amount=cents,status='open')
    if choice is not None:ledger[cid]['denomination'],ledger[cid]['subject']=choice
    issued=api.log(w,'contract_issued',actor=lender,peer=borrower,contract=cid,category='cash_loan',cents=cents,due=ledger[cid]['due'])
    if econ_records.enabled(w):econ_records.record_issue(w,ledger[cid],issued)
    offer('accepted')
    return True

def assign(w,api,lender,new_lender,cid):
    """Transfer the creditor side of an open obligation to a third party.

    The debtor, the object, the amount, the denomination and the due
    period are unchanged; only who is owed changes. This is the
    substrate under the N7 effect vocabulary's claim assignment: a
    claim that can change hands can itself be used to pay a third
    party, which is the form an observer may later classify as credit
    money. No new credit is created, so world_laws.credit_allows does
    not apply, and nothing moves at assignment time.

    For an equipment loan the claim *is* the right to the object's
    return, so the object's ownership follows the claim: the return
    at settlement goes into the (single) owner stock of the object,
    and unless the owner followed the assignment the physical return
    and the recorded settlement leg would name different recipients
    (review2 G1 #1). Credit sales are unaffected: what is owed there
    is the price, not the object, whose ownership stays with the
    seller.
    """
    ledger=w.get('contracts',{})
    row=ledger.get(cid)
    if not row or row['status']!='open' or row['lender']!=lender:return False
    if new_lender==lender or new_lender==row['borrower']:return False
    a,b=w['actors'].get(lender),w['actors'].get(new_lender)
    if a is None or b is None or not api.live(a) or not api.live(b) or a['location']!=b['location']:return False
    row['lender']=new_lender
    oid=row['object']
    if oid is not None and oid not in b['known_objects']:b['known_objects'].append(oid)
    if row['kind']=='loan' and oid is not None:
        # The claim is per contract, so the return destination is
        # recorded on the contract row itself (review3 G1 #47):
        # assigning one loan must not redirect another loan of the
        # same object, whose return still belongs to its own lender.
        row['return_to']=new_lender
        o=w['objects'][oid]
        if o['units']>0:
            # The object row's single owner field cannot represent
            # both the assignee's claim on the lent unit and the
            # original owner's remaining stock (review3 G1 #46):
            # split the remaining stock into its own row, still owned
            # by the current owner, so changing this row's owner does
            # not transfer stock that was never lent or assigned.
            stock_oid=f"O{len(w['objects'])+1:07}"
            econ_base.record_object_moved(w,oid,stock_oid,o['units'])
            axiom_records.record_holding(
                w,oid,'owner_stock',o['owner'],-o['units'],'other')
            axiom_records.record_holding(
                w,stock_oid,'owner_stock',o['owner'],o['units'],'other')
            w['objects'][stock_oid]=dict(o,id=stock_oid)
            stock_owner=w['actors'].get(o['owner'])
            if stock_owner is not None and stock_oid not in stock_owner['known_objects']:stock_owner['known_objects'].append(stock_oid)
            o['units']=0
        o['owner']=new_lender
    assigned=api.log(w,'contract_assigned',actor=lender,peer=new_lender,contract=cid,category=row['kind'])
    if econ_records.enabled(w):econ_records.record_assign(w,cid,lender,new_lender,assigned)
    return True

def _recipient(w,api,row):
    """Who settlement is actually delivered to (review2 G1 #5).

    A live creditor is paid directly. A dead creditor's claim is an
    estate matter, and every contract kind now follows the same rule
    (previously only credit sales diverted, to the object's owner,
    while cash loans paid the dead account itself): inheritance has
    already run by settlement time, so when the contract's object
    has passed to a live third party -- the heir who took over the
    object -- settlement goes to that owner; otherwise it goes to
    the background sector, the same sink inheritance uses for an
    estate with no taker (society.inherit). The debtor is never a
    recipient of their own settlement.
    """
    a=row['lender']
    if api.live(w['actors'][a]):return a
    # An inheritance that actually ran names the heir in its event;
    # that heir -- not whoever currently happens to own the contract's
    # object -- is who a dead creditor's claim belongs to (review3 G1
    # #48/#49). Cash loans have no object at all, so this is also the
    # only route by which their claim reaches an heir.
    for event in reversed(w.get('events',[])):
        if event.get('kind')=='inherit' and event.get('actor')==a:
            heir=event.get('peer')
            if heir in w['actors'] and heir!=row['borrower'] and api.live(w['actors'][heir]):return heir
            break
    oid=row['object']
    if oid is not None:
        owner=w['objects'][oid]['owner']
        if owner!=a and owner!=row['borrower'] and owner in w['actors'] and api.live(w['actors'][owner]):return owner
    return getattr(api,'BG','BACKGROUND')
def _labor_output(w,row,subject):
    """Output a sector-designated labour settlement adds, in the same
    units sector output is kept in (cents of quarterly receipts).

    The conversion is derived from the debtor's own income rate --
    one quarter's receipts in cents (money_units.quarterly_cents,
    the same base society.income accumulates output from) over the
    quarterly hours budget (900 for a person, 1800 for an
    organization, reset by engine.begin) -- so no fixed exchange
    rate between hours and output is set by the designer. The gain reaches the creditor only through their
    market's sector supply (sectors.update), which dilutes it; that
    weakness is recorded in the design note and the assumptions
    ledger rather than hidden.
    """
    debtor=w['actors'][row['borrower']]
    receipts=debtor.get('finances',{}).get('annual_receipts')
    if isinstance(receipts,bool) or not isinstance(receipts,(int,float)) or not math.isfinite(receipts) or receipts<=0:return 0
    budget=1800 if debtor.get('type')=='organization' else 900
    return round(subject['hours']*money_units.quarterly_cents(receipts)/budget)
def _settle_alt(w,api,row,recipient,alive,denomination):
    """Settle in kind or in labour through the generalized substrate.

    Returns (ok, extra): ok is True when what the denomination
    names actually moved from the debtor to `recipient`, and extra
    carries what the settlement event should record beyond the
    denomination. Nothing is invented on failure: the caller marks
    the row defaulted, exactly as on a failed payment. Goods cannot
    be delivered to the background sector (it holds no inventory),
    so an in-kind settlement whose recipient is the background
    sector fails -- and defaults -- rather than inventing a
    destination; labour without a sector is the debtor's hours,
    which the substrate spends without storing anything on the
    recipient side, so it still settles to the background sector
    as before. Labour with a sector designates an act whose effect
    is an addition to that sector's output in the creditor's
    market, inside this settlement: with no creditor market (the
    background sector) there is nowhere for the act to land, so
    the settlement fails before any hours are spent. On success
    the event records both the designated sector and the output
    actually added, which is the reading under which an observer
    may say labour service was provided; on failure it records the
    sector alone.
    """
    subject=row.get('subject') or {}
    if not alive or recipient==row['borrower']:return False,{}
    if denomination=='in_kind':
        if recipient not in w['actors']:return False,{}
        return econ_base.transfer_inventory(w,row['borrower'],recipient,subject['object'],subject['units']),{}
    sector=subject.get('sector')
    if sector is None:
        return econ_base.transfer(w,api,row['borrower'],recipient,econ_base.time_item(subject['hours']),'労働による決済'),{}
    extra=dict(sector=sector)
    creditor=w['actors'].get(recipient)
    if creditor is None:return False,extra
    region=creditor.get('market')
    if region not in w.get('markets',{}) or sector not in w['markets'][region].get('industries',{}):return False,extra
    if not econ_base.transfer(w,api,row['borrower'],recipient,econ_base.time_item(subject['hours']),'労働による決済'):return False,extra
    added=_labor_output(w,row,subject)
    assert sectors.add_output(w,region,sector,added)  # destination checked above
    extra['output_added']=added
    return True,extra
def _alt_leg(b,recipient,row,denomination):
    subject=row.get('subject') or {}
    if denomination=='in_kind':
        return econ_records.leg(b,recipient,econ_records.object_item(subject['object'],subject['units']))
    # Time is spent, not received: the recipient gains no hours, so
    # the leg records no destination (new review B-12). The
    # beneficiary is the obligation record's creditor/beneficiary.
    return econ_records.leg(b,None,econ_base.time_item(subject['hours']))
def settle(w,api):
    for cid,row in w.get('contracts',{}).items():
        if row['status']!='open':continue
        a,b=row['lender'],row['borrower'];oid=row['object']
        debtor=w['actors'][b];alive=api.live(debtor)
        if row['due']>w['period']+1 and alive:continue
        denomination=row.get('denomination') or econ_base.default_denomination(row['kind'])
        if row['kind']=='cash_loan':
            recipient=_recipient(w,api,row)
            if denomination in ('in_kind','labor'):
                ok,extra=_settle_alt(w,api,row,recipient,alive,denomination)
                row['status']='paid' if ok else 'defaulted'
                if not ok and alive:
                    t=api.relation(w,a,b);t['trust']=api.clamp(t['trust']-.15);t['conflict']=api.clamp(t['conflict']+.1)
                row['settled_period']=w['period']+1
                # No cents on an alternative-denomination settlement
                # event (review2 G1 #6): the face amount was not paid
                # in currency, so recording it as cents would read as
                # a currency payment that never happened. What moved
                # is in the record layer's leg, exactly as the
                # credit-sale alternative branch below already does.
                settled=api.log(w,'contract_'+row['status'],actor=a,peer=b,contract=cid,category='cash_loan',denomination=denomination,**extra)
                if econ_records.enabled(w):
                    moved=[_alt_leg(b,recipient,row,denomination)] if ok else []
                    econ_records.record_settle(w,row,settled,moved)
                continue
            ok=alive and recipient!=b and api.pay(w,b,recipient,row['amount'],'現金信用返済')
            row['status']='paid' if ok else 'defaulted'
            if not ok and alive:
                t=api.relation(w,a,b);t['trust']=api.clamp(t['trust']-.15);t['conflict']=api.clamp(t['conflict']+.1)
            row['settled_period']=w['period']+1
            # Only a payment that actually happened is recorded with
            # its amount (review3 G1 #53): a defaulted cash loan paid
            # nothing, so its event carries no cents, exactly as the
            # alternative-denomination branch above already does.
            if ok:
                settled=api.log(w,'contract_'+row['status'],actor=a,peer=b,contract=cid,category='cash_loan',denomination=denomination,cents=row['amount'])
            else:
                settled=api.log(w,'contract_'+row['status'],actor=a,peer=b,contract=cid,category='cash_loan',denomination=denomination)
            if econ_records.enabled(w):
                moved=[econ_records.leg(b,recipient,econ_records.currency_item(row['amount']))] if ok else []
                econ_records.record_settle(w,row,settled,moved)
            continue
        o=w['objects'][oid]
        leg_oid=oid;loan_recipient=None;extra={}
        if row['kind']=='loan':
            inv=debtor.setdefault('borrowed_equipment',{})
            ok=inv.get(oid,0)>0
            loan_recipient=row.get('return_to') or _recipient(w,api,row)
            if ok and loan_recipient!=o['owner']:
                # The stock row belongs to someone else; the
                # returned unit becomes the recipient's own row
                # rather than swelling another owner's stock. The
                # row-to-row move is recorded before the borrowed
                # holding is decremented (object ledger, B-16).
                leg_oid=f"O{len(w['objects'])+1:07}"
                econ_base.record_object_moved(w,oid,leg_oid,1)
            if ok:
                inv[oid]-=1
                axiom_records.record_holding(
                    w,oid,'borrowed',b,-1,'return')
                axiom_records.record_holding(
                    w,leg_oid,'owner_stock',loan_recipient,1,'return')
                if loan_recipient==o['owner']:
                    o['units']+=1
                else:
                    w['objects'][leg_oid]=dict(o,id=leg_oid,owner=loan_recipient,units=1)
                    recip_actor=w['actors'].get(loan_recipient)
                    if recip_actor is not None and leg_oid not in recip_actor['known_objects']:recip_actor['known_objects'].append(leg_oid)
            row['status']='returned' if ok else 'damaged'
        else:
            recipient=_recipient(w,api,row)
            if denomination in ('in_kind','labor'):
                ok,extra=_settle_alt(w,api,row,recipient,alive,denomination)
            else:
                ok=alive and recipient!=b and api.pay(w,b,recipient,row['amount'],'後払い決済')
            row['status']='paid' if ok else 'defaulted'
            if not ok and alive:
                t=api.relation(w,a,b);t['trust']=api.clamp(t['trust']-.15);t['conflict']=api.clamp(t['conflict']+.1)
        row['settled_period']=w['period']+1
        # The settlement event names the contract kind and the
        # denomination actually settled in, and carries the amount
        # when currency moved, so observation axes can count
        # settlements by denomination from the journal alone
        # (new review F-03: loan returns previously carried neither,
        # and credit-sale payments carried no amount).
        extra=dict(category=row['kind'],denomination=denomination,**extra)
        if row['kind']=='credit_sale' and ok and denomination not in ('in_kind','labor'):extra['cents']=row['amount']
        settled=api.log(w,'contract_'+row['status'],actor=a,peer=b,contract=cid,object=oid,**extra)
        if econ_records.enabled(w):
            if row['kind']=='loan':
                # The leg names the contract's own return destination
                # and the row the unit actually landed in (above),
                # not merely the stock row's current owner (review3
                # G1 #46/#47).
                moved=[econ_records.leg(b,loan_recipient,econ_records.object_item(leg_oid,1))] if ok and loan_recipient!=b else []
            elif denomination in ('in_kind','labor'):
                moved=[_alt_leg(b,recipient,row,denomination)] if ok else []
            else:
                moved=[econ_records.leg(b,recipient,econ_records.currency_item(row['amount']))] if ok else []
            econ_records.record_settle(w,row,settled,moved)
