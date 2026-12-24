"""Generalized econ substrate, behaviour layer (N3).

Position in the next package design (revised design, 2026-12-17):

- Section 3.1: transfers are recorded as who moved what to whom; the
  resource ledger closes per resource kind, and no common value unit is
  needed anywhere in the substrate.
- Section 3.2: an exchange is a bundle of typed-item legs (resource /
  time / obligation); the vessel fixes no kind of consideration.
- Section 3.3: obligations carry their settlement denomination as a
  choice -- in kind (a specified resource), a medium, labour (hours),
  or the current currency. The ledger itself is denomination-blind.
- Section 7.2 stage 3 (generalization of the substrate): resource-
  denominated transfers and obligation settlement denominations are
  enabled here as actual behaviour, on top of the record-only vessels
  of N1 (econ_records). The current currency is re-expressed on the
  generalized substrate as the default medium that is accepted
  everywhere (DEFAULT_MEDIUM); stage 4 (the intermediate gate,
  reproduction of the current world) checks that a world driven only
  through the defaults behaves identically to the pre-generalization
  world.

The substrate itself holds no quantity of value: no common unit, no
price, no exchange rate, no score. A transfer moves a single typed
item (the econ_records item forms) exactly as denominated, and never
converts between kinds. This module consumes no RNG and emits no
events of its own; the currency leg goes through engine.execute_pay,
whose payment event is the current behaviour, unchanged.
"""

import math

import econ_records
import axiom_records

VERSION = 1

# Same vocabulary as the N1 record layer (econ_records.DENOMINATIONS).
DENOMINATIONS = econ_records.DENOMINATIONS

# The current currency, re-expressed as the default medium: the
# denomination 'medium' resolves to this, everywhere, until a later
# stage lets a world specify a different medium.
DEFAULT_MEDIUM = 'currency'


# --- flag -----------------------------------------------------------------

def enabled(w):
    return w.get('econ_base_version', 0) >= VERSION


def configure(w, on=True):
    if type(on) is not bool:
        raise ValueError('econ base flag must be a bool')
    if on:
        w['econ_base_version'] = VERSION
    else:
        w.pop('econ_base_version', None)


# --- denominations ----------------------------------------------------------

def resolve_medium(denomination):
    """Resolve a denomination to the concrete kind that moves.

    Only 'medium' is indirect: it names whatever the default medium is
    (currently the current currency). Every other denomination already
    names what moves and resolves to itself.
    """
    return DEFAULT_MEDIUM if denomination == 'medium' else denomination


def default_denomination(kind):
    """The denomination the current code already settles `kind` in,
    declared as the default: loans settle in kind (the object is
    returned); every other obligation kind settles in the current
    currency."""
    return 'in_kind' if kind == 'loan' else 'currency'


# --- items ------------------------------------------------------------------

def time_item(hours):
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) \
            or not math.isfinite(hours) or hours < 0:
        raise ValueError('time item needs finite nonnegative hours')
    return {'type': 'time', 'hours': hours}


def _checked_units(units):
    """The unit count of an object transfer, validated at the
    substrate's entrances. A non-positive count is not a small
    transfer: with no check, a negative count ran the move
    backwards (the owner gained, the recipient lost, and stock
    could go negative), and no conservation check on totals can
    see that. The record layer's object_item already requires a
    positive int; the behaviour layer now requires the same."""
    if type(units) is not int or units < 1:
        raise ValueError('object transfer needs a positive unit count')
    return units


# --- transfers ----------------------------------------------------------------

def move_owner_stock(w, frm, to, oid, units, dest='inventory', reason='other'):
    """Move `units` of object `oid` out of its owner's stock into the
    recipient's `dest` holding ('inventory' for a purchase or credit
    sale, 'borrowed_equipment' for an equipment loan). This is the
    single entrance for owner-stock -> holder moves; the two holdings
    are alternative homes for the same units, never both at once."""
    _checked_units(units)
    if dest not in ('inventory', 'borrowed_equipment'):
        raise ValueError(f'unknown holding: {dest!r}')
    o = w['objects'][oid]
    if o['owner'] != frm or o['units'] < units:
        return False
    # Resolve the destination (and the list the move appends to)
    # before anything is taken from the source: a missing recipient
    # used to raise after the owner's stock had already been
    # decremented, so the units vanished with no transfer taking
    # place. Raising here leaves the world exactly as it was.
    b = w['actors'][to]
    known = b['known_objects']
    o['units'] -= units
    if oid not in known:
        known.append(oid)
    # purchased object remains usable after seller stock decreases
    b[dest] = b.get(dest, {})
    b[dest][oid] = b[dest].get(oid, 0) + units
    layer = 'borrowed' if dest == 'borrowed_equipment' else 'inventory'
    axiom_records.record_holding(
        w, oid, 'owner_stock', frm, -units,
        'borrow' if layer == 'borrowed' else
        'sale_out' if reason == 'sale' else 'other')
    axiom_records.record_holding(
        w, oid, layer, to, units,
        'borrow' if layer == 'borrowed' else
        'sale_in' if reason == 'sale' else 'other')
    return True


def _move_object(w, frm, to, oid, units):
    return move_owner_stock(w, frm, to, oid, units)


def transfer(w, api, frm, to, item, reason):
    """Move one typed item from `frm` to `to`; True when it moved.

    `api` is the engine module (passed in, as contracts receive it, so
    this layer keeps no engine import of its own). No RNG is consumed
    and no event is emitted here; the currency leg's payment event is
    emitted by execute_pay, exactly as the current pay path emits it.
    """
    kind = item.get('type') if isinstance(item, dict) else None
    if kind == 'currency':
        return api.execute_pay(w, frm, to, item['cents'], reason)
    if kind == 'object':
        return _move_object(w, frm, to, item['object'], item['units'])
    if kind == 'time':
        # Validate through time_item: a raw dict carrying NaN
        # hours would otherwise pass every comparison below
        # (NaN compares False to everything) and subtract NaN
        # into the actor's available time.
        hours = time_item(item['hours'])['hours']
        a = w['actors'][frm]
        if a['hours'] < hours:
            return False
        # Time is not stored: spending it is the transfer.
        a['hours'] -= hours
        return True
    if kind == 'obligation':
        raise ValueError('the substrate does not move obligations; '
                         'issuing a claim is the contracts layer\'s work')
    raise ValueError(f'unknown item type: {kind!r}')


def transfer_object(w, frm, to, oid, units=1, reason='other'):
    """Move `units` of object `oid` out of its owner's stock (the
    object leg of engine.sell)."""
    return move_owner_stock(w, frm, to, oid, units, reason=reason)


def transfer_inventory(w, frm, to, oid, units, reason='other'):
    """Move `units` of object `oid` between actors' inventories
    (settlement in kind, where what moves is what the debtor holds,
    not the object's owner stock)."""
    _checked_units(units)
    a = w['actors'][frm]
    inv = a.get('inventory', {})
    if inv.get(oid, 0) < units:
        return False
    # Same ordering as _move_object: resolve the destination before
    # the sender's holding is decremented, so settlement in kind to
    # a missing recipient raises with the holding untouched instead
    # of silently losing the units.
    b = w['actors'][to]
    inv[oid] -= units
    b['inventory'] = b.get('inventory', {})
    b['inventory'][oid] = b['inventory'].get(oid, 0) + units
    axiom_records.record_holding(w, oid, 'inventory', frm, -units, reason)
    axiom_records.record_holding(w, oid, 'inventory', to, units, reason)
    return True


# --- object holdings: one reading entrance, one ledger, one audit -----------
#
# An object's units live in exactly one of these homes at a time
# (review110 B-18): the owner stock on the object row
# (objects[oid]['units'], owned by objects[oid]['owner']), a holder's
# inventory, a borrower's borrowed_equipment, the background sector's
# background_inventory (an estate with no taker), or an institution's
# medium_stock (media.settle). Operations used to read whichever home
# they happened to know about. holding()/has_holding()/holdings() are
# now the reading entrance, move_owner_stock/transfer_inventory/
# consume_holding the moving entrances, and audit_objects() checks
# the invariant that ties the homes together:
#
#   created + moved_in == units in all homes + worn
#                         + sold to the background + moved_out
#
# per object id, against w['object_ledger']. moved_in/moved_out cover
# the moves that change which object row the units sit on without
# creating or destroying any: a stock row split off at assignment, a
# loan return landing in a new row, a pool contribution moving units
# onto the pool's stock row. A world saved before the ledger existed
# is seeded at the first recorded change with each existing object's
# current total as its opening 'created' figure, so the equation
# holds from that point on; audit_objects on a world with no ledger
# at all checks structure only, since its creation history is not
# recorded anywhere it could be checked against.

def holding_parts(actor, k, row):
    """Where actor `k` holds object row `row`: owner stock (only when
    `k` is the row's owner), inventory and borrowed equipment."""
    oid = row.get('id')
    return {'owner_stock': row['units'] if row['owner'] == k else 0,
            'inventory': actor.get('inventory', {}).get(oid, 0),
            'borrowed': actor.get('borrowed_equipment', {}).get(oid, 0)}


def holding(w, k, oid):
    return holding_parts(w['actors'][k], k, w['objects'][oid])


def has_holding(w, k, oid, include_borrowed=True):
    """True when `k` actually holds a unit of `oid` in some home.
    include_borrowed=False keeps the older reading of reforms.owns /
    functional_culture.access, where a borrowed unit is not the
    holder's own."""
    parts = holding(w, k, oid)
    if not include_borrowed:
        parts['borrowed'] = 0
    return any(n > 0 for n in parts.values())


def holdings(w, oid):
    """Every home of object `oid`'s units, with the holder named."""
    row = w['objects'][oid]
    out = {'owner': row['owner'], 'owner_stock': row['units'],
           'inventory': {}, 'borrowed': {},
           'background_inventory':
               w.get('background_inventory', {}).get(oid, 0),
           'medium_stock': {}}
    for k, a in w['actors'].items():
        n = a.get('inventory', {}).get(oid, 0)
        if n:
            out['inventory'][k] = n
        n = a.get('borrowed_equipment', {}).get(oid, 0)
        if n:
            out['borrowed'][k] = n
    for g in w.get('institutions', {}).values():
        n = g.get('medium_stock', {}).get(oid, 0)
        if n:
            out['medium_stock'][g['account']] = n
    return out


def total_units(w, oid):
    h = holdings(w, oid)
    return (h['owner_stock'] + h['background_inventory']
            + sum(h['inventory'].values()) + sum(h['borrowed'].values())
            + sum(h['medium_stock'].values()))


def _zero_entry():
    return {'created': 0, 'worn': 0, 'background_sold': 0,
            'moved_in': 0, 'moved_out': 0}


def _ensure_ledger(w, exclude=None):
    if 'object_ledger' not in w:
        w['object_ledger'] = {
            oid: dict(_zero_entry(), created=total_units(w, oid))
            for oid in w['objects'] if oid != exclude}
    return w['object_ledger']


def _entry(w, oid, exclude=None):
    return _ensure_ledger(w, exclude).setdefault(oid, _zero_entry())


def record_object_created(w, oid, units):
    """Units of a newly created object row entering the world. Call
    after the row exists; seeding excludes it so its units are not
    counted twice."""
    _entry(w, oid, exclude=oid)['created'] += units
    row = w['objects'][oid]
    axiom_records.record_holding(
        w, oid, 'owner_stock', row['owner'], units,
        'background_deliver' if row.get('creator') == 'BACKGROUND'
        else 'create')


def record_object_worn(w, oid, units=1):
    """Units destroyed by wear. Call before the holding is
    decremented, so a legacy world's opening seed still includes
    the unit about to wear out."""
    _entry(w, oid)['worn'] += units


def record_object_background_sale(w, oid, units):
    """Units sold to the background sector (they leave every home).
    Call before the owner stock is decremented, as above."""
    if units:
        _entry(w, oid)['background_sold'] += units
        axiom_records.record_holding(
            w, oid, 'owner_stock', w['objects'][oid]['owner'],
            -units, 'other')


def record_object_moved(w, from_oid, to_oid, units):
    """Units moving from one object row to another (split, loan
    return into a new row, pool contribution) with none created or
    destroyed. Call before the units move."""
    if not units:
        return
    _entry(w, from_oid)['moved_out'] += units
    _entry(w, to_oid, exclude=to_oid)['moved_in'] += units


def consume_holding(w, k, oid):
    """Wear out one unit of `oid` held by `k`, in the order the
    engine has always used (inventory, then borrowed, then owner
    stock), recording the wear. Returns the home consumed, or None
    when `k` holds no unit."""
    a = w['actors'][k]
    for home, store in (('inventory', a.get('inventory', {})),
                        ('borrowed', a.get('borrowed_equipment', {}))):
        if store.get(oid, 0) > 0:
            record_object_worn(w, oid)
            store[oid] -= 1
            axiom_records.record_holding(w, oid, home, k, -1, 'worn')
            return home
    row = w['objects'][oid]
    if row['owner'] == k and row['units'] > 0:
        record_object_worn(w, oid)
        row['units'] -= 1
        axiom_records.record_holding(
            w, oid, 'owner_stock', k, -1, 'worn')
        return 'owner_stock'
    return None


def _check_count(value, what):
    if type(value) is not int or value < 0:
        raise AssertionError(f'{what} is not a nonnegative int: {value!r}')


def audit_objects(w, bg='BACKGROUND'):
    """Check every object's homes and, when the ledger exists, the
    creation/wear/background-sale equation per object id. Raises
    AssertionError naming the object that does not reconcile."""
    objects = w['objects']
    totals = {}
    for oid, row in objects.items():
        _check_count(row['units'], f'object {oid} owner stock')
        if row['owner'] not in w['actors'] and row['owner'] != bg:
            raise AssertionError(f'object {oid} owner {row["owner"]!r} '
                                 'is not an actor or the background')
        totals[oid] = row['units']
    for k, a in w['actors'].items():
        for home in ('inventory', 'borrowed_equipment'):
            for oid, n in a.get(home, {}).items():
                _check_count(n, f'{k} {home} {oid}')
                if oid not in objects:
                    raise AssertionError(f'{k} {home} holds unknown '
                                         f'object {oid}')
                totals[oid] += n
    for oid, n in w.get('background_inventory', {}).items():
        _check_count(n, f'background_inventory {oid}')
        if oid not in objects:
            raise AssertionError(f'background_inventory holds unknown '
                                 f'object {oid}')
        totals[oid] += n
    for g in w.get('institutions', {}).values():
        for oid, n in g.get('medium_stock', {}).items():
            _check_count(n, f'{g["account"]} medium_stock {oid}')
            if oid not in objects:
                raise AssertionError(f'medium_stock holds unknown '
                                     f'object {oid}')
            totals[oid] += n
    ledger = w.get('object_ledger')
    if ledger is None:
        return
    for oid in ledger:
        if oid not in objects:
            raise AssertionError(f'object ledger names unknown object {oid}')
    for oid in objects:
        if oid not in ledger:
            raise AssertionError(f'object {oid} has no ledger entry')
        entry = ledger[oid]
        for field in ('created', 'worn', 'background_sold',
                      'moved_in', 'moved_out'):
            _check_count(entry[field], f'object {oid} ledger {field}')
        held = totals[oid]
        expected = (entry['created'] + entry['moved_in'] - entry['worn']
                    - entry['background_sold'] - entry['moved_out'])
        if held != expected:
            raise AssertionError(
                f'object {oid} does not reconcile: created '
                f"{entry['created']} + moved_in {entry['moved_in']} "
                f"- worn {entry['worn']} - background_sold "
                f"{entry['background_sold']} - moved_out "
                f"{entry['moved_out']} = {expected}, but its homes "
                f'hold {held} ({holdings(w, oid)})')


def record_background_flow(w, direction, cents, reason):
    """Record a background-sector flow in w['background_flows'] in
    the same shape engine.execute_pay writes, without moving money
    or logging an event. For initial-condition transfers that happen
    before the event journal segment starts (law_id.apply_exclusion
    at branch creation): logging a payment event there breaks the
    journal checkpoint invariant, but the flow still has to be
    recorded or audit_money cannot reconcile the background
    balance (review110 B-16)."""
    if not cents:
        return
    led = w.setdefault('background_flows', {})
    row = led.setdefault(str(w['period'] + 1),
                         {'in': 0, 'out': 0, 'by_reason': {}})
    row[direction] += cents
    tag = row['by_reason'].setdefault(reason, {'in': 0, 'out': 0})
    tag[direction] += cents


# --- money audit -------------------------------------------------------------
#
# The old check was the grand total alone, background sector
# included (review110 B-16): any redistribution, and any balance
# stranded in a dead account, passed it. audit_money keeps the total
# and adds the checks that can actually be reconciled from what the
# world records: every balance is an int and no non-background
# account is negative; every actor has an account; a dead actor's
# and a dead minor's account is empty (inheritance and the minor
# estate move the whole balance out, so a remainder is stranded);
# the background_flows ledger is internally consistent (each
# period's in/out is the sum of its by-reason rows); and, in worlds
# that record background_opening, the background balance is exactly
# the opening balance plus recorded inflows minus outflows, so a
# transfer that bypasses execute_pay is caught. Worlds saved before
# background_opening was recorded skip that last equation only.

def audit_money(w, bg, live):
    money = w['money']
    if type(w['money_initial']) is not int:
        raise AssertionError('money_initial is not an int')
    for k, v in money.items():
        if type(v) is not int:
            raise AssertionError(f'money[{k!r}] is not an int: {v!r}')
        # Latent accounts may go negative (B-06: a latent payer is
        # not capped by its balance); every other non-background
        # account must stay nonnegative.
        if k != bg and not k.startswith('latent:') and v < 0:
            raise AssertionError(f'money[{k!r}] is negative: {v}')
    total = sum(money.values())
    if total != w['money_initial']:
        raise AssertionError(f'money total {total} != initial '
                             f"{w['money_initial']}")
    for k, a in w['actors'].items():
        if k not in money:
            raise AssertionError(f'actor {k} has no money account')
        if not live(a) and money[k] != 0:
            raise AssertionError(f'dead actor {k} still holds {money[k]}')
    for cid, c in w.get('children', {}).items():
        if c.get('adult') == 'dead' and money.get(cid, 0) != 0:
            raise AssertionError(f'dead minor {cid} still holds '
                                 f"{money.get(cid, 0)}")
    flows = w.get('background_flows', {})
    net = 0
    for period, row in flows.items():
        for direction in ('in', 'out'):
            _check_count(row[direction],
                         f'background_flows[{period}][{direction}]')
            by_reason = sum(tag[direction]
                            for tag in row['by_reason'].values())
            if row[direction] != by_reason:
                raise AssertionError(
                    f'background_flows[{period}][{direction}] is '
                    f"{row[direction]}, by-reason rows sum to {by_reason}")
        net += row['in'] - row['out']
    if 'background_opening' in w:
        expected = w['background_opening'] + net
        if money.get(bg, 0) != expected:
            raise AssertionError(
                f'background balance {money.get(bg, 0)} != opening '
                f"{w['background_opening']} + recorded net flow {net}; "
                'a transfer bypassed the payment entrance')
