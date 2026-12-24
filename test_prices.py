"""N6 (generalized prices and activity costs) tests.

Acceptance (plan section 1.7, unit N6): with no price instrument
(the default) the current fixed-price behaviour is unchanged --
checked via tools/flag_baseline (the new 'prices' configuration and
the invariance of all other configurations). A price is an exchange
condition between objects; a single-medium price table is readable
only under a medium designation, and only in that medium (the type
guarantee). Costs are denominated requirements payable in cash,
objects or time.
"""
import unittest

import engine as e
import institutions as inst
import media
import prices
import stances
import structural_evolution as se


class MoneyApi:
    def live(self, actor):
        return actor.get('alive', True)

    def amount(self, w, k):
        return w['money'].get(k, 0)

    def pay(self, w, a, b, n, reason):
        if self.amount(w, a) < n:
            return False
        w['money'][a] -= n
        w['money'][b] = w['money'].get(b, 0) + n
        return True

    def log(self, *args, **kwargs):
        pass


def make_world(media_on=False):
    w = e.init(42, 44)
    w['social_dynamics_version'] = 1
    se.configure(w)
    prices.configure(w, True)
    if media_on:
        stances.configure(w, True)
        media.configure(w, True)
    e.begin(w)
    return w


class PriceRecords(unittest.TestCase):
    def test_record_and_reciprocal_rate(self):
        w = make_world()
        prices.record_price(w, 'world', 'grain', 'shell', 3.0)
        self.assertEqual(prices.exchange_rate(w, 'world', 'grain', 'shell'),
                         3.0)
        self.assertEqual(prices.exchange_rate(w, 'world', 'shell', 'grain'),
                         round(1 / 3.0, 6))
        self.assertIsNone(prices.exchange_rate(w, 'world', 'grain', 'tool'))

    def test_flag_off_records_nothing(self):
        w = e.init(42, 44)
        self.assertIsNone(prices.exchange_rate(w, 'world', 'a', 'b'))
        with self.assertRaises(ValueError):
            prices.record_price(w, 'world', 'a', 'b', 1.0)
        self.assertNotIn('prices', w)

    def test_supply_demand_rule(self):
        w = make_world()
        prices.record_price(w, 'world', 'grain', 'shell', 2.0)
        new = prices.adjust_for_supply_demand(w, 'world', 'grain', 'shell',
                                              offered=10, wanted=30)
        self.assertEqual(new, 6.0)
        capped = prices.adjust_for_supply_demand(w, 'world', 'grain',
                                                 'shell', offered=1,
                                                 wanted=1000)
        self.assertEqual(capped, 24.0)

    def test_latest_reverse_record_supersedes_older_direct(self):
        # Finding 134: newness is compared across directions.
        w = make_world()
        prices.record_price(w, 'world', 'grain', 'shell', 2.0)
        prices.record_price(w, 'world', 'shell', 'grain', 0.25)
        self.assertEqual(prices.exchange_rate(w, 'world', 'grain', 'shell'),
                         4.0)
        self.assertEqual(prices.exchange_rate(w, 'world', 'shell', 'grain'),
                         0.25)
        prices.record_price(w, 'world', 'grain', 'shell', 3.0)
        self.assertEqual(prices.exchange_rate(w, 'world', 'grain', 'shell'),
                         3.0)
        self.assertEqual(prices.unit_prices(w, 'world', 'shell'),
                         {'grain': 3.0})

    def test_tiny_positive_rate_is_not_rounded_to_zero(self):
        # Finding 135: 1e-7 used to be stored as 0.0, and reading
        # it in reverse divided by zero. Non-finite rates were
        # accepted too.
        w = make_world()
        row = prices.record_price(w, 'world', 'grain', 'shell', 0.0000001)
        self.assertGreater(row['rate'], 0)
        self.assertEqual(prices.exchange_rate(w, 'world', 'grain', 'shell'),
                         0.0000001)
        self.assertEqual(prices.exchange_rate(w, 'world', 'shell', 'grain'),
                         10000000.0)
        for bad in (0, -1.0, float('nan'), float('inf'), True, 'x'):
            with self.assertRaises(ValueError):
                prices.record_price(w, 'world', 'grain', 'shell', bad)
        # A legacy record already stored as 0.0 is not a usable
        # condition and must not reach a division either.
        w['prices']['records'].append(
            {'scope': 'world', 'give': 'tool', 'get': 'shell',
             'rate': 0.0, 'period': 1})
        self.assertIsNone(prices.exchange_rate(w, 'world', 'shell', 'tool'))

    def test_settle_at_price_moves_both_legs(self):
        w = make_world()
        api = MoneyApi()
        w['actors']['01']['inventory'] = {'grain': 10}
        w['actors']['02']['inventory'] = {'shell': 100}
        prices.record_price(w, 'world', 'grain', 'shell', 3.0)
        got = prices.settle_at_price(w, api, '01', '02', 'grain', 4, 'world')
        self.assertEqual(got, 12)
        self.assertEqual(w['actors']['01']['inventory']['grain'], 6)
        self.assertEqual(w['actors']['01']['inventory']['shell'], 12)
        self.assertEqual(w['actors']['02']['inventory']['grain'], 4)
        self.assertEqual(w['actors']['02']['inventory']['shell'], 88)

    def test_settle_counter_object_is_the_callers_intent(self):
        # Finding 137: with conditions against two counter-objects,
        # the last recorded one used to win regardless of intent.
        w = make_world()
        api = MoneyApi()
        w['actors']['01']['inventory'] = {'grain': 10}
        w['actors']['02']['inventory'] = {'shell': 100, 'coin': 100}
        prices.record_price(w, 'world', 'grain', 'shell', 3.0)
        prices.record_price(w, 'world', 'grain', 'coin', 5.0)
        # Unspecified and ambiguous: nothing moves.
        self.assertIsNone(prices.settle_at_price(
            w, api, '01', '02', 'grain', 4, 'world'))
        self.assertEqual(w['actors']['01']['inventory'], {'grain': 10})
        # Specified: the named condition is the one that settles.
        got = prices.settle_at_price(w, api, '01', '02', 'grain', 4,
                                     'world', get_object='shell')
        self.assertEqual(got, 12)
        self.assertEqual(w['actors']['01']['inventory']['shell'], 12)
        self.assertNotIn('coin', w['actors']['01']['inventory'])

    def test_settle_uses_latest_condition_in_either_direction(self):
        w = make_world()
        api = MoneyApi()
        w['actors']['01']['inventory'] = {'grain': 10}
        w['actors']['02']['inventory'] = {'shell': 100}
        prices.record_price(w, 'world', 'grain', 'shell', 2.0)
        prices.record_price(w, 'world', 'shell', 'grain', 0.25)
        got = prices.settle_at_price(w, api, '01', '02', 'grain', 4,
                                     'world', get_object='shell')
        self.assertEqual(got, 16)


class MediumTable(unittest.TestCase):
    def _world_with_designation(self):
        w = make_world(media_on=True)
        inst.found(w, '01', 'a', dict(op='organize', kind='mutual_aid',
                                      dues_cents=10), e.log)
        g = w['institutions']['a']
        g['members'] = ['01', '02']
        stances.apply_stance(w, g, {
            'action': 'adopt', 'type': 'medium',
            'content': {'designations': [{'object': 'shell',
                                          'functions': ['settle']}]}},
            0.5)
        return w, g

    def test_table_only_in_designated_medium(self):
        w, _g = self._world_with_designation()
        prices.record_price(w, 'a', 'grain', 'shell', 3.0)
        self.assertEqual(prices.unit_prices(w, 'a', 'shell'),
                         {'grain': 3.0})
        with self.assertRaises(ValueError):
            prices.unit_prices(w, 'a', 'coin')

    def test_settlement_must_use_the_designated_medium(self):
        # Finding 136: settle_at_price had no medium argument and
        # used the last recorded condition, designated or not.
        w, _g = self._world_with_designation()
        api = MoneyApi()
        w['actors']['01']['inventory'] = {'grain': 10, 'coin': 50}
        w['actors']['02']['inventory'] = {'shell': 100, 'tool': 100}
        prices.record_price(w, 'a', 'grain', 'shell', 3.0)
        prices.record_price(w, 'a', 'grain', 'coin', 5.0)
        # Neither leg is the designated medium: nothing moves,
        # even though a grain -> coin condition is recorded last.
        self.assertIsNone(prices.settle_at_price(
            w, api, '01', '02', 'grain', 4, 'a', get_object='coin'))
        self.assertEqual(w['actors']['01']['inventory']['grain'], 10)
        # Unspecified settles in the designated medium.
        got = prices.settle_at_price(w, api, '01', '02', 'grain', 4, 'a')
        self.assertEqual(got, 12)
        self.assertEqual(w['actors']['01']['inventory']['shell'], 12)
        # Paying in the designated medium is the other leg.
        prices.record_price(w, 'a', 'shell', 'tool', 2.0)
        got = prices.settle_at_price(w, api, '01', '02', 'shell', 3, 'a',
                                     get_object='tool')
        self.assertEqual(got, 6)
        self.assertEqual(w['actors']['01']['inventory']['tool'], 6)

    def test_no_designation_no_invented_table(self):
        w = make_world()
        prices.record_price(w, 'world', 'grain', 'shell', 3.0)
        self.assertEqual(prices.unit_prices(w, 'world', 'shell'),
                         {'grain': 3.0})
        self.assertEqual(prices.unit_prices(w, 'world', 'coin'), {})


class Costs(unittest.TestCase):
    def test_validate(self):
        self.assertTrue(prices.validate_cost({'kind': 'cash', 'amount': 5}))
        self.assertTrue(prices.validate_cost(
            {'kind': 'object', 'object': 'grain', 'amount': 2}))
        self.assertTrue(prices.validate_cost({'kind': 'time', 'amount': 3}))
        self.assertFalse(prices.validate_cost({'kind': 'object',
                                               'amount': 2}))
        self.assertFalse(prices.validate_cost({'kind': 'cash',
                                               'amount': -1}))
        self.assertFalse(prices.validate_cost({'kind': 'land', 'amount': 1}))

    def test_pay_each_denomination(self):
        w = make_world()
        api = MoneyApi()
        w['money']['01'] = 1000
        w['money']['02'] = 0
        self.assertTrue(prices.pay_cost(w, api, '01', '02',
                                        {'kind': 'cash', 'amount': 300}))
        self.assertEqual(w['money']['02'], 300)
        w['actors']['01']['inventory'] = {'grain': 5}
        self.assertTrue(prices.pay_cost(
            w, api, '01', '02', {'kind': 'object', 'object': 'grain',
                                 'amount': 2}))
        self.assertEqual(w['actors']['02']['inventory']['grain'], 2)
        w['actors']['01']['hours'] = 6
        self.assertTrue(prices.pay_cost(w, api, '01', '02',
                                        {'kind': 'time', 'amount': 4}))
        self.assertEqual(w['actors']['01']['hours'], 2)
        self.assertFalse(prices.pay_cost(w, api, '01', '02',
                                         {'kind': 'time', 'amount': 9}))

    def test_dues_cost_reads_integer_as_default_medium(self):
        self.assertEqual(prices.dues_cost({'dues': 25}),
                         {'kind': 'cash', 'amount': 25})


if __name__ == '__main__':
    unittest.main()
