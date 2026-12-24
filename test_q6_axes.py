"""Regression tests for tools/q6_axes.py (review items 63-69).

Each test builds a minimal final world and a list (or one-shot
generator) of journal events and calls q6_axes._compute_q6
directly, so no run directory or event journal file is needed.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'tools'))

import q6_axes  # noqa: E402

BG = q6_axes.BG
LIVING = q6_axes.LIVING_COST_REASON
BG_PURCHASE = q6_axes.BG_PURCHASE_REASONS[0]
SALE = q6_axes.SALE_REASON


def world(cfg=None, actors=(), money=None, flows=None):
    w = {'law_id': dict(cfg or {}),
         'actors': {k: {'alive': True} for k in actors},
         'money': dict(money or {}),
         'background_flows': flows or {},
         'market_history': [],
         'population_history': [len(actors)]}
    return w


def payment(period, payer, payee, cents=None, reason=LIVING, **kw):
    e = {'kind': 'payment', 'period': period, 'payer': payer,
         'payee': payee, 'reason': reason}
    if cents is not None:
        e['cents'] = cents
    e.update(kw)
    return e


class Item63StartPeriod(unittest.TestCase):
    def test_pre_intervention_sales_are_not_counted(self):
        w = world({'notrade': True, 'started_period': 5})
        events = [{'kind': 'sale', 'period': 3},
                  {'kind': 'sale', 'period': 7},
                  payment(2, 'a', 'b', 10, SALE),
                  payment(6, 'a', 'b', 10, SALE)]
        out = q6_axes._compute_q6(w, events)
        check = out['operation_check']
        self.assertEqual(check['sale_events'], 1)
        self.assertEqual(check['sale_payments'], 1)
        self.assertEqual(out['aggregation_period']['from_period'], 5)

    def test_no_recorded_start_means_no_event_based_check(self):
        w = world({'notrade': True})
        events = [{'kind': 'sale', 'period': 3}]
        out = q6_axes._compute_q6(w, events)
        self.assertIsNone(out['operation_check'])
        self.assertEqual(out['aggregation_period']['source'],
                         'not_recorded')


class Item64MissingFields(unittest.TestCase):
    def test_missing_measure_field_is_none_not_zero(self):
        w = world()
        events = [{'kind': 'regional_real_economy', 'period': 1,
                   'affordable': 10, 'consumed': 4, 'unmet': 6,
                   'trade_volume_out': 3}]
        out = q6_axes._compute_q6(w, events)
        split = out['measure_split']
        self.assertIsNone(split['need'])
        self.assertIsNone(split['purchasing_power_shortfall'])
        self.assertIsNone(split['total_unmet'])
        self.assertEqual(split['supply_shortfall'], 6)
        self.assertEqual(split['field_coverage']['need'],
                         {'recorded': 0, 'events': 1})
        self.assertIsNone(out['trade_split']['trade_realized_out'])

    def test_recorded_zero_is_kept_as_zero(self):
        w = world()
        events = [{'kind': 'regional_real_economy', 'period': 1,
                   'need': 0, 'affordable': 0, 'consumed': 0,
                   'unmet': 0}]
        out = q6_axes._compute_q6(w, events)
        self.assertEqual(out['measure_split']['need'], 0)

    def test_missing_payment_cents_make_the_sum_none(self):
        w = world({'bothstop': True, 'started_period': 0})
        events = [payment(1, BG, 'a', None, BG_PURCHASE),
                  payment(1, BG, 'a', 50, BG_PURCHASE)]
        out = q6_axes._compute_q6(w, events)
        check = out['operation_check']
        self.assertEqual(check['bg_purchase_payments'], 2)
        self.assertIsNone(check['bg_purchase_cents'])


class Item65IndustryAtPaymentTime(unittest.TestCase):
    def test_final_world_industry_is_not_used(self):
        actors = ['p1']
        w = world({'internal': True, 'started_period': 0}, actors)
        # No industry recorded on the payment: the breakdown must
        # not be fabricated from the final world.
        events = [payment(1, 'x', 'p1', 100)]
        out = q6_axes._compute_q6(w, events)
        rec = out['internal_recipients']
        self.assertIsNone(rec['by_industry_cents'])
        self.assertEqual(rec['by_industry_basis'], 'not_recorded')

    def test_recorded_payment_industry_is_used(self):
        w = world({'internal': True, 'started_period': 0}, ['p1'])
        events = [payment(1, 'x', 'p1', 100, payee_industry='food'),
                  payment(2, 'x', 'p1', 30,
                          payee_industry='services')]
        out = q6_axes._compute_q6(w, events)
        self.assertEqual(out['internal_recipients']
                         ['by_industry_cents'],
                         {'food': 100, 'services': 30})


class Item66BackgroundPurchaseIdentity(unittest.TestCase):
    def test_same_reason_from_an_actor_is_not_bg_purchase(self):
        w = world({'bothstop': True, 'started_period': 0})
        events = [payment(1, 'someone', 'a', 70, BG_PURCHASE),
                  payment(1, BG, 'a', 50, BG_PURCHASE),
                  payment(1, None, 'a', 30, BG_PURCHASE)]
        out = q6_axes._compute_q6(w, events)
        check = out['operation_check']
        self.assertEqual(check['bg_purchase_payments'], 1)
        self.assertEqual(check['bg_purchase_cents'], 50)


class Item67AllActorsConcentration(unittest.TestCase):
    def test_zero_recipients_enter_the_all_actors_shares(self):
        actors = [f'a{i}' for i in range(100)]
        w = world({'internal': True, 'started_period': 0}, actors)
        events = [payment(1, 'x', f'a{i}', 100) for i in range(10)]
        out = q6_axes._compute_q6(w, events)
        rec = out['internal_recipients']
        self.assertEqual(rec['recipients'], 10)
        self.assertEqual(rec['actors_without_receipts'], 90)
        # Recipients only: the top 1 of 10 holds 10%.
        self.assertEqual(rec['top_decile_share'], 0.1)
        # All actors: the top 10 of 100 hold everything.
        self.assertEqual(rec['top_decile_share_all_actors'], 1.0)
        self.assertEqual(rec['median_cents_all_actors'], 0)


class Item68Streaming(unittest.TestCase):
    def test_one_shot_generator_of_payments(self):
        w = world({'internal': True, 'started_period': 0},
                  ['p1', 'p2'],
                  money={BG: -30, 'p1': 10, 'p2': 20},
                  flows={'1': {'in': 0, 'out': 30, 'by_reason': {}}})

        def gen():
            yield payment(1, 'x', 'p1', 10)
            yield payment(1, 'x', 'p2', 20)
            yield payment(1, BG, 'p1', 5, BG_PURCHASE)

        out = q6_axes._compute_q6(w, gen())
        self.assertEqual(
            out['internal_recipients']['total_cents'], 30)
        self.assertEqual(
            out['accounting']['payment_cents_percentiles']['p50'],
            10)


class Item69PercentileRule(unittest.TestCase):
    def test_even_sample_median_matches_percentile(self):
        self.assertEqual(q6_axes._percentile([10, 20], 0.5), 15)
        self.assertEqual(q6_axes._percentile([10, 20, 30], 0.5), 20)
        self.assertEqual(q6_axes._percentile([5], 0.9), 5)
        self.assertIsNone(q6_axes._percentile([], 0.5))

    def test_recipient_median_uses_the_same_rule(self):
        w = world({'internal': True, 'started_period': 0},
                  ['p1', 'p2'])
        events = [payment(1, 'x', 'p1', 10),
                  payment(1, 'x', 'p2', 20)]
        out = q6_axes._compute_q6(w, events)
        rec = out['internal_recipients']
        self.assertEqual(rec['median_cents'], 15)
        self.assertIn('inclusive', rec['median_method'])



class Item78MissingJournal(unittest.TestCase):
    def test_missing_journal_is_not_zero_trades(self):
        # Review 78: with no journal, the operation check must not
        # report sale counts of zero as if trades were observed.
        w = world({'notrade': True, 'started_period': 0})
        out = q6_axes._compute_q6(w, (), journal_available=False)
        self.assertFalse(out['journal_available'])
        self.assertIsNone(out['operation_check'])
        self.assertIsNone(out['measure_split'])
        self.assertIsNone(out['internal_recipients'])
        # The same world with a journal that recorded no sales is
        # a measured zero and stays zero.
        out = q6_axes._compute_q6(w, [])
        self.assertTrue(out['journal_available'])
        self.assertEqual(out['operation_check']['sale_events'], 0)


if __name__ == '__main__':
    unittest.main()
