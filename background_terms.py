"""Consideration terms for the background sector (N4).

Design: next package design (revised, 2026-12-17) section 3.5 and
implementation plan section 1.7 unit N4, under the approved default
form (judgement A as settled in design section 12-1): (a) in-kind
consideration, plus restrictions, plus unification of the interface.

The background sector is split into two parts:

- Supply capacity (what the outside can supply, and how much per
  season) stays in background.py: prepare() computes the seasonal
  purchase envelope from market capacity and demand. That law is
  exogenous and is not changed here.
- Consideration terms (what the outside demands in return, and in
  what denominations a purchase settles) live in this module, as
  explicit experimental variables. Level B0 -- the current fixed
  currency at fixed terms -- is the control condition and is exactly
  the behaviour when this module is not enabled. Level B1, enabled
  here, lets a purchase settle in more than one denomination: part
  currency, part in kind (units of the background supply object),
  under the restrictions below. Level B2 (institutions presenting
  terms against an acceptance set) is out of scope for this package,
  per the approved default form.

The four supply-condition axes (design section 3.5.4) are part of the
terms and are recorded as the quasi-parameter `background_terms`:

1. stock regime: 'unlimited' / 'recovering' / 'depleting' / 'periodic'
   -- how the background supply stock behaves. The law is exogenous;
   only the delivered amount is state.
2. basket structure: 'fixed' -- the fixed basket {currency, supply
   goods}. (B0 is 'currency only', which is the flag-off behaviour.)
3. elasticity: 'none' / 'diminishing' -- whether the exchange ratio
   depends on the received history H (cumulative in-kind value
   delivered). A deterministic function of recorded state; no RNG.
4. delay and certainty: 'immediate' -- in-kind legs settle at the
   moment of purchase and are never deferred across seasons (the
   cross-season function is blocked, one of the approved
   restrictions). Wage claims carried to settle() stay currency-only.

Restrictions (approved default form): a liquidity cap on the in-kind
value deliverable per season (kind_cap_cents; None means bounded only
by the per-purchase share and the stock), a price spread on the
exchange ratio (spread), and the deferral block above.

Interface unification: settlements use the generalized substrate's
record forms. The currency leg goes through econ_base.transfer /
engine.execute_pay, so the payment event and the background_flows
record keep their current form. The in-kind leg enters at the
boundary as an object created by the background and owned by the
receiving actor -- the same object / inventory record form as actor
trades (engine.make has the same shape). A background-owned object
is not possible: engine.audit requires every object's owner to be an
actor, and the background is not one. The supply stock is therefore
tracked as a quantity in the terms state, not as an object; units
are conserved from delivery on (the boundary itself is exogenous,
exactly as background currency is: execute_pay lets the background
balance go negative). Background settlements go through the
generalized substrate (econ_base), which is unconditional since its
graduation (plan A, 2026-12-20).
This module consumes no RNG and emits no events of its own.

The flows that remain outside the terms are the ones the design
keeps on the exogenous boundary (section 3.5.3): fiscal receipts of
community.budget and entry capital transfers are not purchases, and
strength 0 in T4 does not close them either (recorded in plan
section 4, T4 hand-off). The terms govern the purchase interface
only (work-output purchases and background-reader purchases).
"""

import econ_base

VERSION = 1

SUPPLY_KIND = 'supply_goods'
STOCK_REGIMES = ('unlimited', 'recovering', 'depleting', 'periodic')
BASKETS = ('fixed',)
ELASTICITIES = ('none', 'diminishing')
DELAYS = ('immediate',)

UNLIMITED_STOCK = 10 ** 9
DEFAULTS = {
    'level': 'B1',
    'stock_regime': 'unlimited',
    'basket': 'fixed',
    'elasticity': 'none',
    'delay': 'immediate',
    'kind_share': 0.5,
    'kind_cap_cents': None,
    'supply_price': 100,
    'spread': 0.0,
    'stock_units': 100000,
    'stock_recovery': 1000,
    # scale of the diminishing elasticity: the ratio rises towards
    # (1 + spread + 1) as cumulative delivered value grows past this.
    'elasticity_scale_cents': 100000,
}


# --- flag -----------------------------------------------------------------

def enabled(w):
    return w.get('background_terms_version', 0) >= VERSION


def terms(w):
    """The world's consideration terms (defaults when unconfigured)."""
    t = dict(DEFAULTS)
    t.update(w.get('background_terms', {}))
    return t


def configure(w, on=True, overrides=None):
    if type(on) is not bool:
        raise ValueError('background terms flag must be a bool')
    if not on:
        w.pop('background_terms_version', None)
        w.pop('background_terms', None)
        w.pop('background_terms_state', None)
        return None
    t = dict(DEFAULTS)
    if overrides:
        unknown = set(overrides) - set(DEFAULTS)
        if unknown:
            raise ValueError(f'unknown background terms keys: {sorted(unknown)}')
        t.update(overrides)
    _validate(t)
    w['background_terms_version'] = VERSION
    w['background_terms'] = t
    w['background_terms_state'] = {
        'delivered_cents': 0,        # cumulative in-kind value (history H)
        'delivered_units': 0,
        'period_cents': {},          # period -> in-kind value delivered
        'stock_remaining': None,     # supply units left (None = untouched)
    }
    return t


def _validate(t):
    if t['level'] != 'B1':
        raise ValueError("background terms level must be 'B1' "
                         '(B0 is the flag-off control; B2 is out of scope)')
    if t['stock_regime'] not in STOCK_REGIMES:
        raise ValueError(f"stock_regime must be one of {STOCK_REGIMES}")
    if t['basket'] not in BASKETS:
        raise ValueError(f"basket must be one of {BASKETS}")
    if t['elasticity'] not in ELASTICITIES:
        raise ValueError(f"elasticity must be one of {ELASTICITIES}")
    if t['delay'] not in DELAYS:
        raise ValueError("delay must be 'immediate' "
                         '(deferred in-kind settlement is blocked)')
    share = t['kind_share']
    if type(share) not in (int, float) or isinstance(share, bool) \
            or not 0.0 <= float(share) <= 1.0:
        raise ValueError('kind_share must be a number in [0, 1]')
    cap = t['kind_cap_cents']
    if cap is not None and (type(cap) is not int or isinstance(cap, bool)
                            or cap < 0):
        raise ValueError('kind_cap_cents must be a nonnegative int or None')
    price = t['supply_price']
    if type(price) is not int or isinstance(price, bool) or price <= 0:
        raise ValueError('supply_price must be a positive int (cents per unit)')
    spread = t['spread']
    if type(spread) not in (int, float) or isinstance(spread, bool) \
            or not 0.0 <= float(spread) < 1.0:
        raise ValueError('spread must be a number in [0, 1)')
    for key in ('stock_units', 'stock_recovery', 'elasticity_scale_cents'):
        v = t[key]
        if type(v) is not int or isinstance(v, bool) or v <= 0:
            raise ValueError(f'{key} must be a positive int')


# --- exchange ratio ---------------------------------------------------------

def effective_price(w):
    """Cents per unit of supply goods under the current terms.

    Deterministic in the recorded state (no RNG): the nominal price,
    widened by the spread, and -- under the 'diminishing' elasticity --
    rising with the cumulative in-kind value already delivered (the
    received history H), saturating at twice the spread-adjusted
    price. With spread 0 and elasticity 'none' this is exactly the
    nominal supply_price.
    """
    t = terms(w)
    price = t['supply_price'] * (1.0 + float(t['spread']))
    if t['elasticity'] == 'diminishing':
        h = w.get('background_terms_state', {}).get('delivered_cents', 0)
        scale = t['elasticity_scale_cents']
        price *= 1.0 + h / (h + scale)
    return max(1, round(price))


# --- supply stock -----------------------------------------------------------

def _stock(w):
    """Supply units remaining, initialized lazily from the regime."""
    st = w['background_terms_state']
    if st.get('stock_remaining') is None:
        t = terms(w)
        st['stock_remaining'] = UNLIMITED_STOCK \
            if t['stock_regime'] == 'unlimited' else t['stock_units']
    return st['stock_remaining']


def on_prepare(w):
    """Seasonal supply-stock law, called from background.prepare().

    Only the stock changes; the law itself is exogenous (design
    section 3.5.3). 'recovering' adds a fixed amount per season,
    'periodic' adds it only in the first season of each year,
    'depleting' never adds, 'unlimited' needs nothing. No RNG.

    An untouched stock is initialized here first: the recovery is a
    seasonal law, so it accrues from the start of the world whether
    or not a purchase has happened yet. It must not wait for the
    first purchase to initialize the stock (large-review pointer
    182).
    """
    if not enabled(w):
        return
    t = terms(w)
    st = w['background_terms_state']
    regime = t['stock_regime']
    if st.get('stock_remaining') is None:
        st['stock_remaining'] = UNLIMITED_STOCK \
            if regime == 'unlimited' else t['stock_units']
    add = 0
    if regime == 'recovering':
        add = t['stock_recovery']
    elif regime == 'periodic' and (w['period'] + 1) % 4 == 1:
        add = t['stock_recovery']
    if add:
        st['stock_remaining'] += add


# --- settlement ---------------------------------------------------------------

def split_payment(w, paid):
    """Split a purchase amount (cents) into (currency_cents, kind_units).

    The in-kind part is kind_share of the amount, valued at the
    effective price, bounded by the per-season liquidity cap and by
    the supply stock. Deterministic; no RNG. With kind_share 0 the
    split is all currency.
    """
    if paid <= 0 or not enabled(w):
        return paid, 0
    t = terms(w)
    st = w['background_terms_state']
    price = effective_price(w)
    kind_value = int(paid * float(t['kind_share'])) // price * price
    cap = t['kind_cap_cents']
    if cap is not None:
        used = st['period_cents'].get(str(w['period'] + 1), 0)
        kind_value = min(kind_value, max(0, cap - used) // price * price)
    kind_value = min(kind_value, _stock(w) * price)
    units = kind_value // price
    return paid - units * price, units


def deliver(w, api, k, paid, reason):
    """Settle a background purchase of `paid` cents to actor `k`.

    Returns the amount settled (currency + in-kind value), which is
    `paid` whenever the currency leg succeeds. The in-kind leg enters
    at the boundary as an object created by the background and owned
    by the recipient, registered once as owner stock (the engine.make
    form); the currency leg goes through api.pay, keeping the payment
    event and background_flows record in their current form.
    Settlement is immediate: nothing in kind is deferred to settle().
    """
    currency, units = split_payment(w, paid)
    if currency and not api.pay(w, api.BG, k, currency, reason):
        return 0
    settled = currency
    if units:
        # The in-kind leg enters at the boundary as an object created
        # by the background and owned by the recipient (the audit
        # invariant requires object owners to be actors), in the same
        # object record form as engine.make. The holding is registered
        # only as owner stock (objects.units), never also in the
        # recipient's inventory: the two layers are alternative homes
        # for the same units, and writing both double-counts them
        # (a resale through econ_base.transfer_object draws on the
        # stock, so each sale duplicated a unit -- Q8 I02 finding).
        st = w['background_terms_state']
        # The object's recorded price is the effective price at the
        # moment of settlement -- the same per-unit value the
        # settlement itself is valued at below -- not the nominal
        # supply_price (large-review pointer 184; user decision
        # 2026-12-21: record the effective price at settlement).
        price = effective_price(w)
        oid = f"O{len(w['objects']) + 1:07}"
        w['objects'][oid] = {
            'id': oid, 'kind': SUPPLY_KIND, 'topic': '外部供給物',
            'creator': api.BG, 'owner': k, 'units': units,
            'price': price, 'period': w['period'] + 1,
        }
        actor = w['actors'][k]
        if oid not in actor['known_objects']:
            actor['known_objects'].append(oid)
        econ_base.record_object_created(w, oid, units)
        value = units * price
        st['stock_remaining'] -= units
        st['delivered_cents'] += value
        st['delivered_units'] += units
        key = str(w['period'] + 1)
        st['period_cents'][key] = st['period_cents'].get(key, 0) + value
        settled += value
    return settled
