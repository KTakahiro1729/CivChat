"""Measure split (plan 4): need / affordable / consumed kept separate, and
trade volume vs realized movement kept separate.

Section 3.9 case (iii) recording/observation: the structural tests here show
the added records consume no randomness and do not change causal state;
whole-world digest comparison is not used.
"""
import copy
import unittest
from unittest.mock import patch

import engine
import real_economy
import sectors


def make_world():
    w = engine.init(42, 44, 'full')
    engine.begin(w)
    return w


def prime(w, region, household_spent=0, outputs=None):
    m = w['markets'][region]
    m.update(price=1., spent=household_spent, household_spent=household_spent)
    for k, v in m['industries'].items():
        v['price'] = 1.
        v['output'] = (outputs or {}).get(k, 0)
    return m


class BeginNeedAggregation(unittest.TestCase):
    def test_regional_need_is_persons_current_due_only(self):
        w = make_world()
        expected = {}
        all_due = 0
        for a in w['actors'].values():
            if not engine.live(a) or 'due' not in a:
                continue
            all_due += a['due']
            if a['type'] == 'person':
                r = engine.site_region(w, a['location'])
                expected[r] = expected.get(r, 0) + a['due']
        self.assertEqual(w['regional_need'], expected)
        # Organizations exist among the living and their due is excluded.
        self.assertLess(sum(expected.values()), all_due)


class ClearThreeMeasures(unittest.TestCase):
    def test_need_affordable_consumed_are_separate(self):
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
        # unit_price is 1 for every commodity in this fixture.
        self.assertEqual(food['need'], round(100000 * sectors.WEIGHTS['food']))
        self.assertEqual(food['affordable'], round(10000 * sectors.WEIGHTS['food']))
        self.assertEqual(food['consumed'], 100)
        self.assertEqual(len({food['need'], food['affordable'], food['consumed']}), 3)
        # Existing meaning preserved: unmet is affordable minus consumed.
        self.assertEqual(food['unmet'], food['affordable'] - food['consumed'])
        for k, row in rows[region].items():
            self.assertEqual(row['need'], round(100000 * sectors.WEIGHTS[k]))
            self.assertEqual(row['affordable'], round(10000 * sectors.WEIGHTS[k]))
        # Same three measures reach the existing record routes.
        recorded = next(reversed(w['market_history']))[region]['real_flows']['food']
        self.assertEqual(recorded['need'], food['need'])
        self.assertEqual(recorded['affordable'], food['affordable'])
        self.assertEqual(recorded['consumed'], food['consumed'])
        event = [e for e in w['events'] if e['kind'] == 'regional_real_economy' and e['region'] == region][-1]
        self.assertEqual(event['need'], sum(r['need'] for r in rows[region].values()))
        self.assertEqual(event['affordable'], sum(r['affordable'] for r in rows[region].values()))
        self.assertEqual(event['consumed'], sum(r['consumed'] for r in rows[region].values()))


class TradeSplit(unittest.TestCase):
    def test_realized_written_without_politics_and_aggregated(self):
        w = make_world()
        self.assertFalse(__import__('political_history').enabled(w))
        origin, destination = sorted(w['markets'])[:2]
        for r in w['markets']:
            prime(w, r)
        prime(w, origin, outputs={'food': 30})
        w['season_trade_flows'] = [dict(origin=origin, destination=destination, volume=100)]
        real_economy.clear(w, engine)
        flow = w['season_trade_flows'][0]
        self.assertEqual(flow['volume'], 100)
        self.assertEqual(flow['realized'], 30)
        events = {e['region']: e for e in w['events'] if e['kind'] == 'regional_real_economy'}
        self.assertEqual(events[origin]['trade_volume_out'], 100)
        self.assertEqual(events[origin]['trade_realized_out'], 30)
        self.assertEqual(events[destination]['trade_volume_in'], 100)
        self.assertEqual(events[destination]['trade_realized_in'], 30)


class StructuralInvariance(unittest.TestCase):
    def fixture(self):
        w = make_world()
        origin, destination = sorted(w['markets'])[:2]
        for r in w['markets']:
            prime(w, r, household_spent=5000, outputs={'food': 40, 'goods': 10})
        w['season_trade_flows'] = [dict(origin=origin, destination=destination, volume=100)]
        w['market_history'] = [{r: {} for r in w['markets']}]
        return w

    def test_clear_consumes_no_randomness(self):
        w = self.fixture()
        with patch.object(engine, 'rng', wraps=engine.rng) as mock_rng:
            real_economy.clear(w, engine)
        self.assertEqual(mock_rng.call_count, 0)

    def test_need_record_does_not_change_causal_state(self):
        base = self.fixture()
        with_need = copy.deepcopy(base)
        with_need['regional_need'] = {r: 77777 for r in base['markets']}
        without_need = copy.deepcopy(base)
        without_need['regional_need'] = {}
        rows_a = real_economy.clear(with_need, engine)
        rows_b = real_economy.clear(without_need, engine)
        self.assertTrue(any(r['need'] for r in rows_a[sorted(rows_a)[0]].values()))
        self.assertTrue(all(r['need'] == 0 for g in rows_b.values() for r in g.values()))
        strip = lambda rows: {reg: {k: {f: v for f, v in row.items() if f not in ('need', 'affordable', 'unmet_affordability', 'unmet_total')}
                                     for k, row in goods.items()} for reg, goods in rows.items()}
        self.assertEqual(strip(rows_a), strip(rows_b))
        self.assertEqual(with_need['money'], without_need['money'])
        self.assertEqual(with_need['real_stocks'], without_need['real_stocks'])
        self.assertEqual(with_need['actors'], without_need['actors'])
        flows_a = [{k: v for k, v in t.items()} for t in with_need['season_trade_flows']]
        self.assertEqual(flows_a, without_need['season_trade_flows'])
        markets_a = copy.deepcopy(with_need['markets'])
        markets_b = copy.deepcopy(without_need['markets'])
        for markets in (markets_a, markets_b):
            for m in markets.values():
                m.pop('real_flows', None)
        self.assertEqual(markets_a, markets_b)


if __name__ == '__main__':
    unittest.main()
