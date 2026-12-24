"""N4: separation of the background sector (plan section 1.7).

Supply capacity (the seasonal envelope law in background.prepare)
stays exogenous; the consideration terms (background_terms.py) are
experimental variables. Level B0 -- flag off -- must reproduce the
pre-N4 behaviour exactly, including the N3 substrate behaviour.
Level B1 settles a purchase in currency and in kind through the
generalized substrate, under the liquidity cap, the spread and the
deferral block. No new RNG is consumed.
"""
import copy
import random
import unittest

import background
import background_terms as bt
import econ_base as eb
import econ_records as er
import engine as e

WORK = '労働・標準事業の成果購入'
ELECTIVE = '背景読者の購入'


def terms_world(overrides=None):
    w = e.init(42, 44)
    e.begin(w)
    er.configure(w, True)
    eb.configure(w, True)
    bt.configure(w, True, overrides)
    return w


def plain_world():
    w = e.init(42, 44)
    e.begin(w)
    return w


class FlagTests(unittest.TestCase):
    def test_flag_and_validation(self):
        w = {}
        self.assertFalse(bt.enabled(w))
        bt.configure(w, True)
        self.assertTrue(bt.enabled(w))
        self.assertEqual(w['background_terms_version'], bt.VERSION)
        self.assertEqual(w['background_terms']['level'], 'B1')
        bt.configure(w, False)
        self.assertNotIn('background_terms_version', w)
        for bad in ({'level': 'B2'}, {'stock_regime': 'x'},
                    {'kind_share': 1.5}, {'supply_price': 0},
                    {'spread': 1.0}, {'delay': 'deferred'},
                    {'unknown_key': 1}):
            with self.assertRaises(ValueError, msg=str(bad)):
                bt.configure({}, True, bad)
        with self.assertRaises(ValueError):
            bt.configure({}, 1)

    def test_split_requires_terms(self):
        w = plain_world()
        self.assertEqual(bt.split_payment(w, 1000), (1000, 0))


class SettlementTests(unittest.TestCase):
    def test_kind_share_zero_is_currency_only(self):
        w = terms_world({'kind_share': 0.0})
        k = '01'
        before = e.amount(w, k)
        paid = background.purchase(w, e, k, 200, WORK)
        self.assertEqual(paid, 200)
        self.assertEqual(e.amount(w, k), before + 200)
        self.assertEqual(w['background_terms_state']['delivered_units'], 0)
        self.assertNotIn(bt.SUPPLY_KIND,
                         [o['kind'] for o in w['objects'].values()])

    def test_b1_split_settles_through_substrate(self):
        w = terms_world()  # share .5, price 100
        k = '01'
        money_before = e.amount(w, k)
        paid = background.purchase(w, e, k, 200, WORK)
        self.assertEqual(paid, 200)
        # 100 cents in currency, 1 unit of supply goods in kind.
        self.assertEqual(e.amount(w, k), money_before + 100)
        oid = next(o for o, obj in w['objects'].items()
                   if obj['kind'] == bt.SUPPLY_KIND)
        obj = w['objects'][oid]
        # The delivered unit is registered once, as owner stock (the
        # engine.make form); the recipient's inventory carries no
        # second copy (Q8 double-registration fix).
        self.assertEqual(obj['units'], 1)
        self.assertEqual(w['actors'][k].get('inventory', {}).get(oid, 0), 0)
        # Boundary creation: created by the background, owned by the
        # recipient (engine.audit requires owners to be actors).
        self.assertEqual(obj['creator'], e.BG)
        self.assertEqual(obj['owner'], k)
        st = w['background_terms_state']
        self.assertEqual(st['delivered_cents'], 100)
        self.assertEqual(st['delivered_units'], 1)
        self.assertEqual(st['period_cents'], {str(w['period'] + 1): 100})
        # Conservation: currency moved through the payment path.
        flows = w['background_flows'][str(w['period'] + 1)]['by_reason'][WORK]
        self.assertEqual(flows['out'], 100)

    def test_liquidity_cap_bounds_kind_per_season(self):
        w = terms_world({'kind_cap_cents': 100})
        k = '01'
        background.purchase(w, e, k, 1000, WORK)
        background.purchase(w, e, k, 1000, WORK)
        st = w['background_terms_state']
        self.assertEqual(st['period_cents'][str(w['period'] + 1)], 100)
        self.assertEqual(st['delivered_cents'], 100)

    def test_stock_regime_bounds_delivery(self):
        w = terms_world({'stock_regime': 'depleting', 'stock_units': 2})
        k = '01'
        background.purchase(w, e, k, 1000, WORK)
        background.purchase(w, e, k, 1000, WORK)
        self.assertEqual(w['background_terms_state']['delivered_units'], 2)

    def test_spread_and_elasticity_raise_ratio_deterministically(self):
        w = terms_world({'spread': 0.5})
        self.assertEqual(bt.effective_price(w), 150)
        w2 = terms_world({'elasticity': 'diminishing',
                          'elasticity_scale_cents': 100})
        self.assertEqual(bt.effective_price(w2), 100)
        w2['background_terms_state']['delivered_cents'] = 100
        self.assertEqual(bt.effective_price(w2), 150)
        w2['background_terms_state']['delivered_cents'] = 10 ** 9
        self.assertEqual(bt.effective_price(w2), 200)

    def test_settle_never_carries_kind(self):
        # Wage claims are created when work purchases are underpaid;
        # settle() pays them in currency only (deferral block).
        w = terms_world()
        k = '01'
        region = w['actors'][k]['market']
        row = w['background_purchase_budget']['regions'][region]
        row['wage_claims'][k] = 500
        row['remaining'] = 500
        inv_before = copy.deepcopy(w['actors'][k].get('inventory', {}))
        money_before = e.amount(w, k)
        background.settle(w, e)
        self.assertEqual(w['actors'][k].get('inventory', {}), inv_before)
        self.assertEqual(e.amount(w, k), money_before + 500)

    def test_strength_zero_still_blocks_terms(self):
        w = terms_world()
        background.configure(w, 0.0)
        background.prepare(w)
        self.assertEqual(background.purchase(w, e, '01', 200, WORK), 0)
        self.assertEqual(w['background_terms_state']['delivered_units'], 0)

    def test_recovery_regimes(self):
        w = terms_world({'stock_regime': 'recovering', 'stock_units': 5,
                         'stock_recovery': 3})
        k = '01'
        background.purchase(w, e, k, 500, WORK)  # draws on the stock
        left = w['background_terms_state']['stock_remaining']
        background.prepare(w)
        self.assertEqual(w['background_terms_state']['stock_remaining'],
                         left + 3)
        w2 = terms_world({'stock_regime': 'depleting', 'stock_units': 5})
        background.purchase(w2, e, k, 500, WORK)
        left2 = w2['background_terms_state']['stock_remaining']
        background.prepare(w2)
        self.assertEqual(w2['background_terms_state']['stock_remaining'],
                         left2)


class EquivalenceTests(unittest.TestCase):
    def test_recovery_accrues_before_first_purchase(self):
        # Pointer 182: the seasonal recovery is a law of the world,
        # not something the first purchase starts. With no purchase
        # at all, prepare() initializes the stock and the recovery
        # accrues from the first season.
        w = terms_world({'stock_regime': 'recovering', 'stock_units': 5,
                         'stock_recovery': 3})
        self.assertIsNone(w['background_terms_state']['stock_remaining'])
        background.prepare(w)
        self.assertEqual(w['background_terms_state']['stock_remaining'], 8)
        background.prepare(w)
        self.assertEqual(w['background_terms_state']['stock_remaining'], 11)

    def test_delivered_object_records_effective_price(self):
        # Pointer 184 (user decision 2026-12-21): the delivered
        # object's recorded price is the effective price at
        # settlement, not the nominal supply_price.
        w = terms_world({'spread': 0.5})
        self.assertEqual(bt.effective_price(w), 150)
        background.purchase(w, e, '01', 1000, WORK)
        objs = [o for o in w['objects'].values()
                if o['kind'] == bt.SUPPLY_KIND]
        self.assertTrue(objs)
        for o in objs:
            self.assertEqual(o['price'], 150)


class EquivalenceTests(unittest.TestCase):
    def test_flag_off_matches_plain_world(self):
        a = plain_world()
        b = plain_world()
        er.configure(b, True)
        eb.configure(b, True)
        # Terms configured then disabled: no residue, same purchases.
        bt.configure(b, True)
        bt.configure(b, False)
        for w in (a, b):
            background.purchase(w, e, '01', 200, WORK)
            background.purchase(w, e, '02', 300, ELECTIVE, unit=10)
        self.assertEqual(a['money'], b['money'])
        self.assertNotIn('background_terms', b)
        self.assertNotIn('background_terms_state', b)

    def test_prepare_and_purchase_sequence_flag_off(self):
        # The B0 control at the unit level (flag_baseline covers the
        # digest level): prepare + purchases over two periods are
        # identical whether the terms module was never configured or
        # was configured and disabled again.
        a = plain_world()
        er.configure(a, True)
        eb.configure(a, True)
        b = copy.deepcopy(a)
        bt.configure(b, True)
        bt.configure(b, False)
        for w in (a, b):
            for _ in range(2):
                background.prepare(w)
                background.purchase(w, e, '01', 200, WORK)
                background.purchase(w, e, '02', 300, ELECTIVE, unit=10)
                w['period'] += 1
        self.assertEqual(a['money'], b['money'])
        self.assertEqual(a['background_purchase_budget'],
                         b['background_purchase_budget'])
        self.assertEqual(a.get('background_flows'),
                         b.get('background_flows'))


class ConservationTests(unittest.TestCase):
    """Q8 follow-up: delivered supply goods are registered exactly once.

    The conservation law for every object is
        objects.units + sum(inventory) + sum(borrowed_equipment)
        == units created / delivered.
    Before the fix, deliver() wrote the delivered units into both the
    owner stock and the recipient's inventory, so the law was already
    broken at delivery, and a resale (econ_base.transfer_object draws
    on the owner stock only) duplicated one more unit per sale.
    """

    def _held(self, w, oid):
        stock = w['objects'][oid]['units']
        inv = sum(a.get('inventory', {}).get(oid, 0)
                  for a in w['actors'].values())
        borrowed = sum(a.get('borrowed_equipment', {}).get(oid, 0)
                       for a in w['actors'].values())
        return stock + inv + borrowed

    def _supply_oid(self, w):
        return next(o for o, obj in w['objects'].items()
                    if obj['kind'] == bt.SUPPLY_KIND)

    def test_delivery_registers_units_once(self):
        w = terms_world()  # share .5, price 100
        k = '01'
        background.purchase(w, e, k, 1000, WORK)  # 500 cents -> 5 units
        oid = self._supply_oid(w)
        self.assertEqual(w['background_terms_state']['delivered_units'], 5)
        self.assertEqual(self._held(w, oid), 5)
        # The holding lives in the owner stock only (engine.make form);
        # the recipient's inventory carries no second copy.
        self.assertEqual(w['objects'][oid]['units'], 5)
        self.assertEqual(w['actors'][k].get('inventory', {}).get(oid, 0), 0)

    def test_resale_conserves_units(self):
        w = terms_world()
        k, j = '01', '02'
        background.purchase(w, e, k, 1000, WORK)  # 5 units to k
        oid = self._supply_oid(w)
        self.assertTrue(e.sell(w, k, j, random.Random(1),
                               kind=bt.SUPPLY_KIND, only=[oid]))
        self.assertEqual(w['objects'][oid]['units'], 4)
        self.assertEqual(w['actors'][j]['inventory'][oid], 1)
        self.assertEqual(w['actors'][k].get('inventory', {}).get(oid, 0), 0)
        self.assertEqual(self._held(w, oid), 5)


if __name__ == '__main__':
    unittest.main()
