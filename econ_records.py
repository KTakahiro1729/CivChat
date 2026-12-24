"""Record substrate, stage 0, for the next package (N1).

Dual recording only: the exchanges and obligations that already occur
are written a second time, in the generalized vessel forms of the next
package design (section 3.2 exchange vessel, section 3.3 obligation
vessel), alongside the records the world already keeps (the money ledger,
the contracts ledger, the event stream). Nothing here changes behaviour:
the vessel records are write-only, are never read by simulation code,
consume no RNG and emit no events, so a world with recording on produces
the identical event stream and -- record keys aside -- the identical
world state (the established record-layer practice, cf. history_base).

Vessels carry no value-laden quantity of their own: no common unit, no
price, no rate, no score. A time leg has no destination ('to' is
None): labour hours are spent by the debtor and received by no one
as hours; the beneficiary is named on the obligation record. A leg
of an exchange is a single typed item
(currency cents as they already are in the current ledger, an object, an
obligation, a span of time); the vessel never converts between them.

Obligations are denominated as the current code already denominates
them: cash loans and credit sales settle in the current currency, loans
settle in kind (the object is returned). The denomination is recorded,
not chosen; generalizing the choice is N3's work.

Naming and classification acts (design section 6.6) are recorded in the
same layer: who named or classified what, when, under what name or
value, on what evidence. The record holds the act as fact; what a name
means is the observation side's later work, so no interpretation field
exists here. Sources are the appellations/semantics hooks (personal
naming, interpretation-layer classification) and, for institution-side
acts, the founding kind assignment and 'recognizes' relations
(record_classification_act, origin 'institution').

Refs to events use the history package's typed reference form
(history_base). References between vessel records themselves (an
exchange leg that is an obligation, an obligation's contract id) are
plain ids inside this layer; extending the typed-reference target kinds
to obligations is left to the stage that generalizes the substrate
(N3), and is recorded as a known seam.

Verification scope (fixed 2026-12-20, large-review package 3 #9): the
validation in this module (validate_exchange / validate_obligation /
check_all_refs) checks form only -- structure, types, enumerations and
that referenced ids exist. It performs NO accounting reconciliation:
it does not detect duplicate registration of the same real exchange
(recording the same event twice yields two distinct vessel records),
and it does not check that a record matches the transfer that actually
happened (e.g. whether the recorded recipient is where the goods
actually went). A world passing this validation is therefore only
"well-formed", not "accounted": do not cite check_all_refs passing as
evidence that the records agree with the real flows. (Contrast
material_economy.audit(), which does reconcile its own ledger.)
"""

import math
from copy import deepcopy

import history_base

VERSION = 1

# World-state keys owned by this record layer. Digest comparisons of the
# world exclude exactly these keys (cf. history_base.RECORD_KEYS).
RECORD_KEYS = ('econ_record_version', 'econ_exchanges',
               'econ_obligations', 'econ_namings')

EXCHANGE_FORMS = ('sale', 'credit_sale', 'cash_loan', 'loan', 'settlement',
                  'assignment')
ITEM_TYPES = ('currency', 'object', 'obligation', 'time')
OBLIGATION_KINDS = ('loan', 'credit_sale', 'cash_loan')
DENOMINATIONS = ('currency', 'in_kind', 'medium', 'labor')
OBLIGATION_STATES = ('established', 'fulfilled', 'unfulfilled',
                     'extinguished')
SETTLE_OUTCOMES = ('paid', 'defaulted', 'returned', 'damaged')

EXCHANGE_KEYS = {'version', 'id', 'period', 'form', 'legs', 'obligation',
                 'refs'}
LEG_KEYS = {'from', 'to', 'item'}
ITEM_KEYS = {'currency': {'type', 'cents'},
             'object': {'type', 'object', 'units'},
             'obligation': {'type', 'obligation'},
             'time': {'type', 'hours'}}
OBLIGATION_KEYS = {'version', 'id', 'period', 'kind', 'creditor', 'debtor',
                   'beneficiary', 'subject', 'denomination', 'due',
                   'states', 'refs'}
SUBJECT_KEYS = {'type', 'object', 'units', 'cents', 'action', 'hours'}
STATE_KEYS = {'state', 'period', 'outcome'}
NAMING_KEYS = {'version', 'id', 'period', 'act', 'target_kind', 'target',
               'field', 'value', 'by', 'origin', 'scope', 'evidence',
               'refs'}
NAMING_ACTS = ('naming', 'classification')
FORBIDDEN = {'reason', 'narrative', 'speech', 'self_description',
             'interpretation', 'meaning'}


# --- flag -----------------------------------------------------------------

def enabled(w):
    return w.get('econ_record_version', 0) >= VERSION


def configure(w, on=True):
    if type(on) is not bool:
        raise ValueError('econ recording flag must be a bool')
    if on:
        w['econ_record_version'] = VERSION
        # Mid-life enablement (review2 G1 #8): a saved world can turn
        # recording on through cli_commands/advance, long after its
        # contracts were issued unrecorded. Without a migration those
        # rows have no obligation record, and their later settlement
        # or assignment would raise in record_settle / record_assign
        # -- the record layer changing behaviour, which this module's
        # header forbids. Backfill the still-open rows so the layer
        # starts from the world's actual open obligations.
        backfill_obligations(w)
    else:
        w.pop('econ_record_version', None)


# --- items and legs ---------------------------------------------------------

def currency_item(cents):
    if type(cents) is not int or cents < 0:
        raise ValueError('currency item needs a nonnegative int of cents')
    return {'type': 'currency', 'cents': cents}


def object_item(oid, units=1):
    if not isinstance(oid, str) or not oid:
        raise ValueError('object item needs an object id')
    if type(units) is not int or units < 1:
        raise ValueError('object item needs a positive unit count')
    return {'type': 'object', 'object': oid, 'units': units}


def obligation_item(cid):
    if not isinstance(cid, str) or not cid:
        raise ValueError('obligation item needs an obligation id')
    return {'type': 'obligation', 'obligation': cid}


def time_item(hours):
    # Same criterion as the behaviour layer (econ_base.time_item,
    # review110 B-21): bool is not a duration, and NaN / infinity /
    # negative hours are refused. The old check here was
    # isinstance(hours, (int, float)) and hours >= 0, which bool
    # passes as an int and NaN passes because NaN < 0 is False.
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) \
            or not math.isfinite(hours) or hours < 0:
        raise ValueError('time item needs finite nonnegative hours')
    return {'type': 'time', 'hours': hours}


def leg(frm, to, item):
    return {'from': frm, 'to': to, 'item': item}


def _validate_item(item):
    if not isinstance(item, dict):
        raise ValueError('item must be an object')
    kind = item.get('type')
    if kind not in ITEM_TYPES:
        raise ValueError(f'unknown item type: {kind!r}')
    if set(item) != ITEM_KEYS[kind]:
        raise ValueError(f'item keys for {kind}: {sorted(ITEM_KEYS[kind])}')
    if kind == 'currency':
        currency_item(item['cents'])
    elif kind == 'object':
        object_item(item['object'], item['units'])
    elif kind == 'obligation':
        obligation_item(item['obligation'])
    elif kind == 'time':
        time_item(item['hours'])
    return item


# --- exchanges ---------------------------------------------------------------

def validate_exchange(record):
    if not isinstance(record, dict):
        raise ValueError('exchange record must be an object')
    extra = set(record) - EXCHANGE_KEYS
    if extra:
        raise ValueError(f'unknown exchange record keys: {sorted(extra)}')
    if FORBIDDEN & set(record):
        raise ValueError('exchange records carry no free-text grounds')
    missing = EXCHANGE_KEYS - set(record)
    if missing:
        raise ValueError(f'missing exchange record keys: {sorted(missing)}')
    if record['version'] != VERSION:
        raise ValueError('unsupported exchange record version')
    if not isinstance(record['period'], int):
        raise ValueError('exchange record period must be an int')
    if record['form'] not in EXCHANGE_FORMS:
        raise ValueError(f"unknown exchange form: {record['form']!r}")
    if not record['legs']:
        raise ValueError('an exchange needs at least one leg')
    for row in record['legs']:
        if not isinstance(row, dict) or set(row) != LEG_KEYS:
            raise ValueError('legs have from/to/item')
        if row['to'] is None and row['item'].get('type') != 'time':
            raise ValueError('only a time leg may have no destination: '
                             'time is spent, not received')
        if row['from'] == row['to']:
            raise ValueError('a leg moves between two parties')
        _validate_item(row['item'])
    if record['obligation'] is not None:
        obligation_item(record['obligation'])
    for ref in record['refs']:
        history_base.validate_ref_shape(ref)
    return record


def _append_exchange(w, form, legs, obligation, event):
    store = w.setdefault('econ_exchanges', [])
    record = {'version': VERSION, 'id': f'X{len(store) + 1}',
              'period': event['period'], 'form': form, 'legs': legs,
              'obligation': obligation,
              'refs': [history_base.event_ref(event['id'], 'evidence')]}
    validate_exchange(record)
    store.append(deepcopy(record))
    return deepcopy(record)


def record_sale(w, seller, buyer, oid, cents, event):
    """The vessel form of engine.sell: object one way, cents the other."""
    return _append_exchange(w, 'sale', [
        leg(buyer, seller, currency_item(cents)),
        leg(seller, buyer, object_item(oid, 1))], None, event)


# --- obligations ---------------------------------------------------------------

def validate_obligation(record):
    if not isinstance(record, dict):
        raise ValueError('obligation record must be an object')
    extra = set(record) - OBLIGATION_KEYS - {'backfilled'}
    if extra:
        raise ValueError(
            f'unknown obligation record keys: {sorted(extra)}')
    if FORBIDDEN & set(record):
        raise ValueError('obligation records carry no free-text grounds')
    missing = OBLIGATION_KEYS - set(record)
    if missing:
        raise ValueError(
            f'missing obligation record keys: {sorted(missing)}')
    if record['version'] != VERSION:
        raise ValueError('unsupported obligation record version')
    if not isinstance(record['period'], int):
        raise ValueError('obligation record period must be an int')
    if record['kind'] not in OBLIGATION_KINDS:
        raise ValueError(f"unknown obligation kind: {record['kind']!r}")
    if record['denomination'] not in DENOMINATIONS:
        raise ValueError(
            f"unknown denomination: {record['denomination']!r}")
    if not isinstance(record['due'], int):
        raise ValueError('obligation due must be a period int')
    subject = record['subject']
    if not isinstance(subject, dict) or not set(subject) <= SUBJECT_KEYS:
        raise ValueError('subject keys: type/object/cents/action')
    if subject.get('type') not in ITEM_TYPES:
        raise ValueError(f"unknown subject type: {subject.get('type')!r}")
    _validate_item({k: v for k, v in subject.items() if k != 'action'})
    if not record['states']:
        raise ValueError('an obligation needs at least its opening state')
    for row in record['states']:
        if not isinstance(row, dict) or not set(row) <= STATE_KEYS:
            raise ValueError('state rows have state/period/outcome')
        if row['state'] not in OBLIGATION_STATES:
            raise ValueError(f"unknown obligation state: {row['state']!r}")
        if not isinstance(row['period'], int):
            raise ValueError('state period must be an int')
        if 'outcome' in row and row['outcome'] not in SETTLE_OUTCOMES:
            raise ValueError(f"unknown settle outcome: {row['outcome']!r}")
    if record['states'][0]['state'] != 'established':
        raise ValueError('an obligation opens in the established state')
    for ref in record['refs']:
        history_base.validate_ref_shape(ref)
    return record


def _obligation_subject(row):
    """The (subject, denomination) a contracts ledger row records as.

    Shared by record_issue and the mid-life backfill so a migrated
    obligation reads exactly as one recorded at issue would.
    """
    kind = row['kind']
    if kind == 'cash_loan':
        subject = {'type': 'currency', 'cents': row['amount'],
                   'action': 'pay'}
        denomination = 'currency'
    elif kind == 'credit_sale':
        subject = {'type': 'currency', 'cents': row['amount'],
                   'action': 'pay'}
        denomination = 'currency'
    else:  # loan: the obligation is to return the object itself
        subject = {'type': 'object', 'object': row['object'], 'units': 1,
                   'action': 'return'}
        denomination = 'in_kind'
    if 'denomination' in row:
        # N3: the ledger row carries a chosen denomination (and its
        # subject). Only the obligation's own denomination and subject
        # follow the choice; what moved at issue does not change.
        denomination = row['denomination']
        row_subject = row.get('subject') or {}
        if denomination == 'in_kind':
            subject = {'type': 'object', 'object': row_subject['object'],
                       'units': row_subject['units'], 'action': 'pay'}
        elif denomination == 'labor':
            subject = {'type': 'time', 'hours': row_subject['hours']}
        # currency / medium: the subject stays the currency subject
        # assembled above; only the denomination follows the row.
    return subject, denomination


def record_issue(w, row, event):
    """Vessel records for a contracts.issue / cash_loan row.

    Writes the obligation record and the establishing exchange (the
    present leg against the obligation leg). `row` is the contracts
    ledger row as issued; nothing is recomputed here.
    """
    cid = row['id']
    kind = row['kind']
    lender, borrower = row['lender'], row['borrower']
    if kind == 'cash_loan':
        present = leg(lender, borrower, currency_item(row['amount']))
    else:
        present = leg(lender, borrower, object_item(row['object'], 1))
    subject, denomination = _obligation_subject(row)
    record = {'version': VERSION, 'id': cid, 'period': event['period'],
              'kind': kind, 'creditor': lender, 'debtor': borrower,
              'beneficiary': borrower, 'subject': subject,
              'denomination': denomination, 'due': row['due'],
              'states': [{'state': 'established',
                          'period': event['period']}],
              'refs': [history_base.event_ref(event['id'], 'evidence')]}
    validate_obligation(record)
    w.setdefault('econ_obligations', {})[cid] = deepcopy(record)
    _append_exchange(w, kind, [present,
                               leg(borrower, lender, obligation_item(cid))],
                     cid, event)
    return deepcopy(record)


def _issue_event_period(w, cid):
    """Period of a contract's issue event, if the event is still held.

    Issue is logged unconditionally (contracts.issue / cash_loan), so
    the event stream knows the real establishment period even for
    contracts issued while this record layer was off.
    """
    for event in w.get('events', []):
        if event.get('kind') == 'contract_issued' \
                and event.get('contract') == cid:
            return event.get('period')
    return None


def backfill_obligations(w):
    """Register obligation records for contracts issued unrecorded.

    The migration half of mid-life enablement (configure, review2 G1
    #8), extended by review3 G1 #50/#51/#52:

    - A contract that already has a record is reconciled, not skipped:
      a creditor change made while recording was off is applied to the
      record (#50), and a settlement made while recording was off is
      appended as the record's closing state (#51). Without this, the
      stale record later made record_assign raise against the real
      ledger and left settled debts reading as open.
    - A still-open row with no record is backfilled. Its establishment
      is dated with the contract's actual issue-event period when that
      event is still held -- not the migration period, which would
      misdate the establishment and turn sound earlier references to
      the contract into apparent future references (#52/#54). The
      record is marked 'backfilled' so a migrated record is never
      indistinguishable from one written at issue. It carries no refs
      and no establishing exchange: fabricating either would invent
      evidence.
    - A row already settled before enablement that has no record is
      still not backfilled: it is history the record layer never saw,
      and inventing an established-only record for it would misstate
      it.

    Returns the contract ids newly backfilled, in ledger order.
    """
    ledger = w.get('contracts', {})
    if not ledger:
        return []
    store = w.setdefault('econ_obligations', {})
    period = w.get('period', 0) + 1
    done = []
    for cid in sorted(ledger, key=lambda c: (len(c), c)):
        row = ledger[cid]
        if cid in store:
            record = store[cid]
            if record['creditor'] != row['lender']:
                record['creditor'] = row['lender']
            if row.get('status') != 'open' \
                    and record['states'][-1]['state'] == 'established':
                outcome = row['status']
                state = 'fulfilled' if outcome in ('paid', 'returned') \
                    else 'unfulfilled'
                record['states'].append(
                    {'state': state,
                     'period': row.get('settled_period', period),
                     'outcome': outcome})
            validate_obligation(record)
            continue
        if row.get('status') != 'open':
            continue
        subject, denomination = _obligation_subject(row)
        issued_period = _issue_event_period(w, cid)
        record = {'version': VERSION, 'id': cid,
                  'period': issued_period if issued_period is not None
                  else period,
                  'kind': row['kind'], 'creditor': row['lender'],
                  'debtor': row['borrower'],
                  'beneficiary': row['borrower'], 'subject': subject,
                  'denomination': denomination, 'due': row['due'],
                  'states': [{'state': 'established',
                              'period': issued_period
                              if issued_period is not None else period}],
                  'refs': [], 'backfilled': True}
        validate_obligation(record)
        store[cid] = deepcopy(record)
        done.append(cid)
    return done


def record_assign(w, cid, frm, to, event):
    """Creditor change for a contracts.assign row (N7).

    The obligation record follows the claim: its creditor becomes the
    assignee. The act itself is kept as an exchange whose single leg
    is the obligation item moving from the old creditor to the new
    one, so the chain of holders stays readable from the exchange
    stream. No state transition is appended: assignment neither
    fulfils nor extinguishes the obligation.
    """
    store = w.setdefault('econ_obligations', {})
    if cid not in store:
        raise ValueError(f'assignment for unrecorded obligation: {cid!r}')
    record = store[cid]
    if record['creditor'] != frm:
        raise ValueError(f'assignment by non-creditor: {cid!r}')
    record['creditor'] = to
    record['refs'].append(history_base.event_ref(event['id'], 'evidence'))
    validate_obligation(record)
    _append_exchange(w, 'assignment',
                     [leg(frm, to, obligation_item(cid))], cid, event)
    return deepcopy(record)


def record_settle(w, row, event, legs):
    """State transition for a contracts.settle row, plus the fulfilment
    exchange when something actually moved (`legs` empty otherwise)."""
    cid = row['id']
    store = w.setdefault('econ_obligations', {})
    if cid not in store:
        raise ValueError(f'settle for unrecorded obligation: {cid!r}')
    outcome = row['status']
    if outcome not in SETTLE_OUTCOMES:
        raise ValueError(f'unknown settle outcome: {outcome!r}')
    state = 'fulfilled' if outcome in ('paid', 'returned') else 'unfulfilled'
    record = store[cid]
    record['states'].append({'state': state, 'period': event['period'],
                             'outcome': outcome})
    record['refs'].append(history_base.event_ref(event['id'], 'evidence'))
    validate_obligation(record)
    if legs:
        _append_exchange(w, 'settlement', legs, cid, event)
    return deepcopy(record)


# --- naming and classification acts (design section 6.6) ----------------------

def _evidence_refs(evidence):
    refs = []
    for item in evidence or []:
        if isinstance(item, str) and item.startswith('event:'):
            digits = item[len('event:'):]
            if digits.isdecimal():
                refs.append(history_base.event_ref(int(digits),
                                                   'evidence'))
    return refs


def validate_naming(record):
    if not isinstance(record, dict):
        raise ValueError('naming record must be an object')
    extra = set(record) - NAMING_KEYS
    if extra:
        raise ValueError(f'unknown naming record keys: {sorted(extra)}')
    if FORBIDDEN & set(record):
        raise ValueError('naming records hold the act, not its meaning')
    missing = NAMING_KEYS - set(record)
    if missing:
        raise ValueError(f'missing naming record keys: {sorted(missing)}')
    if record['version'] != VERSION:
        raise ValueError('unsupported naming record version')
    if not isinstance(record['period'], int):
        raise ValueError('naming record period must be an int')
    if record['act'] not in NAMING_ACTS:
        raise ValueError(f"unknown naming act: {record['act']!r}")
    if not isinstance(record['value'], str) or not record['value']:
        raise ValueError('a naming act needs the name or value used')
    if record['act'] == 'naming' and record['field'] != 'name':
        raise ValueError('a naming act assigns the name field')
    for ref in record['refs']:
        history_base.validate_ref_shape(ref)
    return record


def _append_naming(w, act, target_kind, target, field, value, by, origin,
                   scope, evidence, period):
    store = w.setdefault('econ_namings', [])
    record = {'version': VERSION, 'id': f'A{len(store) + 1}',
              'period': period, 'act': act, 'target_kind': target_kind,
              'target': target, 'field': field, 'value': value, 'by': by,
              'origin': origin, 'scope': scope,
              'evidence': list(evidence) if evidence else [],
              'refs': _evidence_refs(evidence)}
    validate_naming(record)
    store.append(deepcopy(record))
    return deepcopy(record)


def record_naming(w, kind, key, entry):
    """The vessel form of an appellations.assign_name entry."""
    return _append_naming(w, 'naming', kind, key, 'name', entry['name'],
                          entry.get('by'), entry.get('origin'),
                          entry.get('scope'), entry.get('evidence'),
                          entry['named_at'])


def record_classification(w, kind, key, field, value, evidence):
    """A field-level interpretation (semantics.assign) as a recorded
    classification act. The interpretation layer is outside the world,
    so `by` is None and the origin is 'interpret'."""
    return _append_naming(w, 'classification', kind, key, field, value,
                          None, 'interpret', None, evidence, w['period'])


def record_classification_act(w, kind, key, field, value, by, origin,
                              evidence, period):
    """A classification act performed inside the world (an institution
    classifying a target: the kind assigned at founding, a 'recognizes'
    relation). Unlike record_classification, the actor and the origin
    are recorded as given; the record form is the same."""
    return _append_naming(w, 'classification', kind, key, field, value,
                          by, origin, None, evidence, period)


# --- readers, export, soundness ------------------------------------------------

def exchanges(w):
    return deepcopy(w.get('econ_exchanges', []))


def obligations(w):
    store = w.get('econ_obligations', {})
    return [deepcopy(store[key]) for key in sorted(store)]


def namings(w):
    return deepcopy(w.get('econ_namings', []))


def counts(w):
    return {'exchanges': len(w.get('econ_exchanges', [])),
            'obligations': len(w.get('econ_obligations', {})),
            'namings': len(w.get('econ_namings', []))}


def export_records(w):
    """The full record layer as plain data, for observation-side use.

    Everything here is JSON-serializable as stored; the export is a pure
    read (deep copy), so exporting consumes no RNG and changes nothing.
    """
    return {'version': VERSION, 'exchanges': exchanges(w),
            'obligations': obligations(w), 'namings': namings(w)}


def check_all_refs(w, period=None):
    """Soundness errors for every ref held in this layer.

    The horizon is the world's current event dating (events are dated
    with the period being entered, w['period'] + 1); a ref is sound
    when its target exists and is not dated after that horizon.
    """
    if period is None:
        period = w.get('period', 0) + 1
    errors = []
    for record in w.get('econ_exchanges', []):
        errors.extend(history_base.check_refs(w, record['refs'], period))
    for record in w.get('econ_obligations', {}).values():
        errors.extend(history_base.check_refs(w, record['refs'], period))
    for record in w.get('econ_namings', []):
        errors.extend(history_base.check_refs(w, record['refs'], period))
    return errors
