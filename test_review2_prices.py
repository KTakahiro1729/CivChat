"""Review package 3, group 2: price formation and settlement records.

#11 Planned trade volume must not settle into the price uncorrected:
    real_economy.clear recomputes balance/price/sales from the
    realized trade volumes, on the pre-trade basis recorded by
    society.clear.
#12 Paid-but-undelivered amounts are recorded as a claim
    (shortfall_cents / unsettled_cents); this layer mints no money.
#13 'unmet' keeps its meaning (affordable - consumed) and the
    affordability gap is recorded separately.
#23 In a principle world, season-end settlement distributes by the
    principle's weights (capped at claims), not proportionally to
    claims, so it does not cancel the mid-season distribution.
#24 The settlement event records its denomination split
    (currency-only by design).
"""
import unittest

import background
import engine
import real_economy
import sectors
from test_measure_split import make_world, prime
from test_supply_principle import synthetic_world, WORK


class RealizedPriceCorrection(unittest.TestCase):
    def test_price_recomputed_from_realized_trade(self):
        w = make_world()
        origin, destination = sorted(w['markets'])[:2]
        for r in w['markets']:
            prime(w, r)
        prime(w, origin, outputs={'food': 30})
        m = w['markets'][origin]
        for mm in w['markets'].values():
            mm.setdefault('demand', 100)
        # Pre-trade basis as society.clear would have recorded it,
        # with the provisional (planned) price already applied.
        m['balance_pre_trade'] = 500
        m['price_pre_trade'] = m['price']
        m['balance'] = 500 - 100  # planned export of 100 applied
        import society
        society.apply_price(w, origin, m)
        provisional_price = m['price']
        w['season_trade_flows'] = [dict(origin=origin, destination=destination, volume=100)]
        w['market_history'] = [{r: dict(w['markets'][r]) for r in w['markets']}]
        real_economy.clear(w, engine)
        # Only 30 units of stock existed, so only 30 moved; the price
        # must be the one implied by balance 500-30, not 500-100.
        self.assertEqual(w['season_trade_flows'][0]['realized'], 30)
        self.assertEqual(m['balance'], 470)
        expected_sales, expected_price = society.price_sales(
            dict(m, price=m['price_pre_trade']), 470)
        self.assertEqual(m['price'], expected_price)
        self.assertEqual(m['sales'], expected_sales)
        self.assertNotEqual(m['price'], provisional_price)
        snap = w['market_history'][-1][origin]
        self.assertEqual(snap['balance'], 470)
        self.assertEqual(snap['price'], expected_price)
        self.assertEqual(snap['trade_planned_net'], 100)
        self.assertEqual(snap['trade_realized_net'], 30)

    def test_no_correction_when_realized_matches_planned(self):
        w = make_world()
        origin, destination = sorted(w['markets'])[:2]
        for r in w['markets']:
            prime(w, r)
        prime(w, origin, outputs={'food': 100})
        m = w['markets'][origin]
        m['balance_pre_trade'] = 500
        m['price_pre_trade'] = m['price']
        m['balance'] = 400
        price_before = m['price']
        w['season_trade_flows'] = [dict(origin=origin, destination=destination, volume=100)]
        w['market_history'] = [{r: {} for r in w['markets']}]
        real_economy.clear(w, engine)
        self.assertEqual(m['balance'], 400)
        self.assertEqual(m['price'], price_before)
        self.assertNotIn('trade_planned_net', m)


class ShortfallAndUnmetSplit(unittest.TestCase):
    def test_shortfall_recorded_and_unmet_split(self):
        w = make_world()
        region = next(iter(sorted(w['markets'])))
        for r in w['markets']:
            prime(w, r)
        prime(w, region, household_spent=10000, outputs={'food': 100})
        w['regional_need'] = {region: 100000}
        w['market_history'] = [{r: {} for r in w['markets']}]
        w['season_trade_flows'] = []
        rows = real_economy.clear(w, engine)
        food = rows[region]['food']
        # unit_price is 1 in this fixture (see test_measure_split).
        self.assertEqual(food['unmet'], food['affordable'] - food['consumed'])
        self.assertEqual(food['shortfall_cents'], food['unmet'])
        self.assertEqual(food['unmet_affordability'],
                         max(0, food['need'] - food['affordable']))
        self.assertEqual(food['unmet_total'],
                         max(0, food['need'] - food['consumed']))
        self.assertGreater(food['unmet_affordability'], 0)
        event = [e for e in w['events']
                 if e['kind'] == 'regional_real_economy' and e['region'] == region][-1]
        self.assertEqual(event['unsettled_cents'],
                         sum(x['shortfall_cents'] for x in rows[region].values()))
        self.assertEqual(event['unmet_affordability'],
                         sum(x['unmet_affordability'] for x in rows[region].values()))
        self.assertGreater(event['unsettled_cents'], 0)


class StubApi:
    BG = 'BACKGROUND'

    def __init__(self):
        self.events = []

    def pay(self, w, src, dst, n, reason):
        return True

    def log(self, w, kind, **kw):
        self.events.append(dict(kind=kind, **kw))


def settle_world(principle_marker):
    """World whose budget row carries equal claims for two actors
    with very different activity weights (a0 small, a5 large)."""
    w = synthetic_world(principle_marker)
    w['markets']['R']['earnings'] = 0
    background.prepare(w)
    row = w['background_purchase_budget']['regions']['R']
    row['remaining'] = 1000
    row['unfunded'] = 200
    row['wage_claims'] = {'a0': 100, 'a5': 100}
    return w


def settled_events(w):
    api = StubApi()
    background.settle(w, api)
    return {e['actor']: e for e in api.events
            if e['kind'] == 'background_wage_settled'}


class PrincipleSettlement(unittest.TestCase):
    def test_legacy_world_settles_proportionally_to_claims(self):
        settled = settled_events(settle_world(None))
        self.assertEqual({k: e['cents'] for k, e in settled.items()},
                         {'a0': 100, 'a5': 100})
        # Legacy event form is unchanged (no breakdown fields).
        self.assertNotIn('principle', settled['a0'])

    def test_principle_world_settles_by_weights_capped_at_claims(self):
        settled = settled_events(settle_world('need'))
        # Budget (1000) exceeds total claims (200): the claim cap
        # binds, the capped excess is redistributed, and both actors
        # receive exactly their claim -- never more.
        self.assertEqual({k: e['cents'] for k, e in settled.items()},
                         {'a0': 100, 'a5': 100})
        for e in settled.values():
            self.assertEqual(e['principle'], 'need')
            self.assertEqual(e['claim'], 100)
            self.assertEqual(e['currency_cents'], e['cents'])
            self.assertEqual(e['in_kind_cents'], 0)

    def test_principle_world_scarce_budget_follows_weights_not_claims(self):
        w = settle_world('need')
        row = w['background_purchase_budget']['regions']['R']
        row['remaining'] = 70  # less than the 200 claimed in total
        settled = settled_events(w)
        cents = {k: e['cents'] for k, e in settled.items()}
        # Claim-proportional would pay 35/35. The need snapshot in
        # the fixture gives a0 the largest weight and a5 the
        # smallest, so the split leans to a0 and the full budget
        # is paid out.
        self.assertEqual(sum(cents.values()), 70)
        self.assertGreater(cents['a0'], cents['a5'])

    def test_activity_world_keeps_legacy_claim_proportional_settle(self):
        # 'activity' is the legacy basis: an explicit-activity world
        # must stay identical to a legacy world (module guarantee),
        # so its settlement remains claim-proportional.
        w = settle_world('activity')
        row = w['background_purchase_budget']['regions']['R']
        row['remaining'] = 70
        settled = settled_events(w)
        cents = {k: e['cents'] for k, e in settled.items()}
        self.assertEqual(cents, {'a0': 35, 'a5': 35})


if __name__ == '__main__':
    unittest.main()
