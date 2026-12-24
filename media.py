"""Media as an institution's stance (N5).

Design: next-package sections 4.1 / 4.2 / 4.5; plan section 4 (N5
declaration, 2026-12-19).

A medium is not a property of a resource; it is a stance an
institution takes (section 4.1). The designation lives in the
ADOPT_STANCE instrument as the content type 'medium': a list of
designations, each naming one of the world's objects for a subset
of the separable functions -- 'receive' (exchange medium),
'unit' (unit of account / display) and 'settle' (settlement of
obligations). The designer enumerates no candidates: any object in
the world can be designated. The designation's force is local and
non-exclusive (the institution's own dues and settlements), and
several media can coexist.

Use: settle() moves the object designated for 'settle' through the
substrate's inventory transfer. The run-path caller is dues
collection (institutions.run, new review B-10): a designation row
for 'settle' may carry 'dues_units', the number of units of the
designated object one season's dues cost in that institution, as
decided by the institution itself inside the stance. The designer
fixes no exchange rate; each institution's rate is its own stance
content and several rates can coexist. A member short of stock
pays the ordinary cash dues instead. A designation without
'dues_units' designates the object but leaves dues in cash.
The transfer itself goes through the substrate's inventory transfer. With no designation, after a
repeal, or with insufficient stock it moves nothing and returns
False, so the caller falls back to the ordinary cash path -- the
substrate never requires a medium (sections 4.2 / 4.5: designation
is one path to a medium, not a condition for one).

Conventional emergence (section 4.2): acceptance is learned.
Each actor keeps, per object, the sufficient statistics of
acceptances and refusals they made or witnessed, and the
acceptance probability is the Laplace-smoothed frequency. An actor
who took an object only for consumption can come to accept it
without a consumption plan as observed acceptances accumulate.
Acceptance is a disposition, not a prediction, so this adapter
keeps the learning base's sufficient-statistics shape without
riding its hypothesis domains (recorded in the N5 declaration).
"""

import math

import stances
import econ_base
import axiom_records

FUNCTIONS = ('receive', 'unit', 'settle')


def _validate_medium(content):
    if not isinstance(content, dict):
        return False
    designations = content.get('designations')
    if not isinstance(designations, list) or not designations:
        return False
    for row in designations:
        if not isinstance(row, dict):
            return False
        if type(row.get('object')) is not str or not row['object']:
            return False
        functions = row.get('functions')
        if not isinstance(functions, list) or not functions:
            return False
        if any(f not in FUNCTIONS for f in functions):
            return False
        if 'dues_units' in row:
            # The dues rate is part of the settlement designation:
            # it states how many units of this object discharge one
            # season's dues. Without 'settle' it would price an
            # obligation the object is not designated to settle.
            if 'settle' not in functions:
                return False
            units = row['dues_units']
            if isinstance(units, bool) \
                    or not isinstance(units, (int, float)):
                return False
            if not math.isfinite(units) or units <= 0:
                return False
    return True


stances.register_type('medium', review_trigger=None,
                      validate=_validate_medium)


def configure(w, enabled=False):
    if type(enabled) is not bool:
        raise ValueError('media_enabled must be a bool')
    w['media_enabled'] = enabled


def enabled(w):
    return w.get('media_enabled') is True


def current_medium(w, g, function):
    """The object currently designated for `function` in this
    institution's medium stance, or None."""
    if not enabled(w):
        return None
    current = stances.current_stance(w, g, 'medium')
    if current is None:
        return None
    for row in current['content']['designations']:
        if function in row['functions']:
            return row['object']
    return None


def dues_terms(w, g):
    """(object, units) when this institution's medium stance states
    that one season's dues are discharged by `units` of the object
    designated for 'settle', else None. The rate is the
    institution's own stance content; nothing here converts cash
    dues into units."""
    if not enabled(w):
        return None
    current = stances.current_stance(w, g, 'medium')
    if current is None:
        return None
    for row in current['content']['designations']:
        if 'settle' in row['functions'] and 'dues_units' in row:
            return row['object'], row['dues_units']
    return None


def settle(w, api, frm, to, g, units):
    """Settle `units` of the institution's designated settlement
    object from `frm` to `to`. Returns False (moving nothing) when
    there is no designation or the stock is insufficient.

    Stock lives where the substrate keeps it: persons hold objects
    in their inventory; an institution account is a money-dict id
    with no actor entry, so the institution's own stock of the
    designated object is kept on the institution record
    (medium_stock) -- part of the designation's local effect
    (section 4.1).
    """
    if not enabled(w) or not stances.enabled(w):
        return False
    # A settlement quantity must be a positive amount (review
    # finding 138): with a negative quantity the stock checks below
    # pass trivially and the two updates run in reverse, taking stock
    # from the recipient and giving it to the payer (and the
    # recipient's stock can go negative). Zero settles nothing, so it
    # is not a settlement either. Non-numeric quantities are refused
    # the same way, before anything moves.
    if isinstance(units, bool) or not isinstance(units, (int, float)):
        return False
    if not math.isfinite(units) or units <= 0:
        return False
    oid = current_medium(w, g, 'settle')
    if oid is None:
        return False
    # Holdings note (external review 2026-12-20, finding 7): an
    # actor pays the medium out of inventory (the fungible layer).
    # Owner stock (objects.units) is the identity layer and is not
    # spendable here; the two layers are alternative homes for the
    # same units and writing both double-counts (background_terms
    # .deliver, econ_base.transfer_inventory).
    account = g['account']
    # Resolve both ends before anything moves (finding 139): a
    # missing recipient used to raise after the payer's stock had
    # already been deducted, leaving the payer short with no
    # restoration. A settlement to or from a missing actor moves
    # nothing and returns False, like insufficient stock.
    if frm != account and frm not in w['actors']:
        return False
    if to != account and to not in w['actors']:
        return False
    if frm == account:
        if g.get('medium_stock', {}).get(oid, 0) < units:
            return False
    elif w['actors'][frm].get('inventory', {}).get(oid, 0) < units:
        return False
    if frm != account and to != account:
        # Actor to actor: the shared inventory entrance. The
        # institution's own medium_stock is the one home that
        # entrance cannot name, so those two legs stay here; both
        # homes are counted by econ_base.holdings/audit_objects.
        return econ_base.transfer_inventory(w, frm, to, oid, units)
    if frm == account:
        g['medium_stock'][oid] -= units
    else:
        w['actors'][frm]['inventory'][oid] -= units
        axiom_records.record_holding(
            w, oid, 'inventory', frm, -units, 'other')
    if to == account:
        stock = g.setdefault('medium_stock', {})
        stock[oid] = stock.get(oid, 0) + units
    else:
        inv = w['actors'][to].setdefault('inventory', {})
        inv[oid] = inv.get(oid, 0) + units
        axiom_records.record_holding(
            w, oid, 'inventory', to, units, 'other')
    return True


# --- acceptance learning (section 4.2) --------------------------------------

def observe_acceptance(w, actor, oid, accepted):
    """Record one acceptance or refusal of `oid` by (or witnessed
    by) `actor`."""
    if not enabled(w):
        return False
    stats = w.setdefault('media_acceptance', {}) \
        .setdefault(actor, {}).setdefault(oid, {'accept': 0, 'refuse': 0})
    stats['accept' if accepted else 'refuse'] += 1
    return True


def acceptance_probability(w, actor, oid):
    """Laplace-smoothed acceptance frequency; 0.5 with no record."""
    stats = w.get('media_acceptance', {}).get(actor, {}).get(oid)
    if stats is None:
        return 0.5
    return (stats['accept'] + 1) / (stats['accept'] + stats['refuse'] + 2)
