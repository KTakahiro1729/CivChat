"""Q6 law-identification experiments (preregistration 2026-12-20).

Each condition is an independent boolean flag stored in the world as
w['law_id'] (species (i) experimental variable). A world without the
key must behave exactly as before; each condition's operation check
(the preregistration's section 5.3 shape, at smoke scale) is asserted
on a short run: (a) no living-cost collection and no arrears
accrual, with the household-spent accounting kept; (b) living-cost
payments reach producers, not (only) the background sector, and the
total paid is conserved; (c) the food industry is absent at creation
and does not return through entry; (d) no sale events or sale
payments, while exchanges still happen.
"""
import unittest

import engine as e
import law_id
import sectors

LIVING = '通常生活・組織運営費'
SALE = '物品・利用権の購入'
BG_PURCHASE = ('労働・標準事業の成果購入', '背景読者の購入',
               '季末未使用需要の精算')


def run_periods(w, n):
    p = None
    for _ in range(n):
        p, ok = e.step(w, p)
        assert ok
    return p


def payments(w, reason=None):
    return [ev for ev in w['events'] if ev['kind'] == 'payment'
            and (reason is None or ev.get('reason') == reason)]


class Q6Conditions(unittest.TestCase):
    def test_configure_requires_a_condition(self):
        w = {}
        with self.assertRaises(ValueError):
            law_id.configure(w)
        law_id.configure(w, bothstop=True)
        self.assertEqual(w['law_id'], {'bothstop': True})
        self.assertTrue(law_id.no_living_cost(w))
        self.assertFalse(law_id.notrade(w))

    def test_bothstop_collects_nothing_and_accrues_no_arrears(self):
        w = e.init(42, 44, 'full')
        w['background_strength'] = 0.0
        law_id.configure(w, bothstop=True)
        run_periods(w, 4)
        self.assertEqual(payments(w, LIVING), [])
        for reason in BG_PURCHASE:
            self.assertEqual(payments(w, reason), [], reason)
        for a in w['actors'].values():
            self.assertEqual(a['arrears'], 0)
        # J4 (ii): the household-spent accounting is kept, so the
        # measure split still records need and affordable > 0.
        flows = [m[r].get('real_flows') for m in w['market_history']
                 for r in m]
        self.assertTrue(any(f for f in flows if f))
        need = sum(x['need'] for f in flows if f
                   for x in f.values())
        affordable = sum(x['affordable'] for f in flows if f
                         for x in f.values())
        self.assertGreater(need, 0)
        self.assertGreater(affordable, 0)
        e.audit(w)

    def test_internal_pays_producers_and_conserves_total(self):
        w = e.init(42, 44, 'full')
        w['background_strength'] = 0.0
        law_id.configure(w, internal=True)
        run_periods(w, 4)
        living = payments(w, LIVING)
        self.assertTrue(living)
        to_actors = [ev for ev in living if ev['payee'] != e.BG]
        self.assertTrue(to_actors)
        for ev in to_actors:
            self.assertNotIn(ev['payee'], law_id.PUBLIC)
        # Every payment is accounted for: total money is conserved.
        self.assertEqual(sum(w['money'].values()), w['money_initial'])
        e.audit(w)

    def test_internal_shares_sum_to_total_without_public(self):
        w = e.init(42, 44)
        e.begin(w)
        law_id.configure(w, internal=True)
        payer = next(k for k, a in w['actors'].items()
                     if a['type'] == 'person')
        shares, bg = law_id.internal_shares(w, payer, 100003)
        self.assertEqual(sum(shares.values()) + bg, 100003)
        self.assertNotIn(payer, shares)
        for k in shares:
            self.assertNotIn(k, law_id.PUBLIC)

    def test_configure_adds_conditions_without_dropping_earlier_ones(self):
        # Finding 16: adding a condition must not erase a condition
        # stored by an earlier configure() call.
        w = {}
        law_id.configure(w, noprof=True)
        w['law_id']['excluded_actors'] = 3
        law_id.configure(w, notrade=True)
        self.assertEqual(w['law_id'], {'noprof': True, 'notrade': True,
                                       'excluded_actors': 3})
        self.assertEqual(law_id.excluded_industry(w), 'food')
        self.assertTrue(law_id.notrade(w))

    def test_configure_rejects_bothstop_and_internal_together(self):
        # Finding 88: the two conditions prescribe different handling
        # of the same payment, so naming both is refused, in one call
        # and across calls.
        w = {}
        with self.assertRaises(ValueError):
            law_id.configure(w, bothstop=True, internal=True)
        self.assertNotIn('law_id', w)
        law_id.configure(w, bothstop=True)
        with self.assertRaises(ValueError):
            law_id.configure(w, internal=True)
        self.assertEqual(w['law_id'], {'bothstop': True})

    @staticmethod
    def _shares_world(actors, prev):
        return {'actors': actors, 'q6_prod_prev': prev}

    @staticmethod
    def _actor(industry, receipts):
        return {'market': 'R', 'industry': industry, 'alive': True,
                'finances': {'annual_receipts': receipts}}

    def test_recorded_zero_output_keeps_zero_weight(self):
        # Finding 8: a recorded previous output of 0 is not replaced
        # by the planned output; only a missing record is.
        actors = {'P': self._actor('mining', 0),
                  'A': self._actor('food', 100),
                  'B': self._actor('food', 0)}
        w = self._shares_world(actors, {'A': 0, 'B': 100})
        shares, bg = law_id.internal_shares(w, 'P', 10000)
        # The food amount (35% of 10000) goes entirely to B.
        self.assertEqual(shares, {'B': 3500})
        self.assertEqual(sum(shares.values()) + bg, 10000)
        # With no record for A, its planned output (100 x 25) is the
        # weight instead, and A takes the larger share of the food
        # amount: 3500 * 2500/2600 = 3365 (plus the remainder cent).
        w = self._shares_world(actors, {'B': 100})
        shares, bg = law_id.internal_shares(w, 'P', 10000)
        self.assertEqual(shares, {'A': 3365, 'B': 135})
        self.assertEqual(sum(shares.values()) + bg, 10000)

    def test_all_zero_weights_fall_back_to_background(self):
        # Finding 9: producers exist but every weight is 0, so the
        # industry amount goes to the background sector and the
        # parts still sum to the total.
        actors = {'P': self._actor('mining', 0),
                  'A': self._actor('food', 0),
                  'B': self._actor('food', 0)}
        w = self._shares_world(actors, {'A': 0, 'B': 0})
        shares, bg = law_id.internal_shares(w, 'P', 10000)
        self.assertEqual(shares, {})
        self.assertEqual(bg, 10000)

    def test_sole_producer_payer_keeps_own_share(self):
        # Finding 199: the payer is the region's only food producer,
        # so the food amount is the payer's own share and does not
        # go to the background sector.
        actors = {'P': self._actor('food', 100)}
        w = self._shares_world(actors, {'P': 500})
        shares, bg = law_id.internal_shares(w, 'P', 10000)
        self.assertEqual(shares, {'P': 3500})
        self.assertEqual(bg, 6500)
        self.assertEqual(sum(shares.values()) + bg, 10000)

    def test_noprof_excludes_food_and_gates_entry(self):
        w = e.init(42, 44, 'full')
        before = sum(w['money'].values())
        law_id.configure(w, noprof=True)
        events_before = w['event_seq']
        removed = law_id.apply_exclusion(w, e)
        self.assertTrue(removed)
        self.assertEqual(sum(w['money'].values()), before)
        # The exclusion is an initial condition applied before the
        # event journal segment starts: it must not log events, but
        # the background inflow is recorded for the money audit
        # (review110 B-16).
        self.assertEqual(w['event_seq'], events_before)
        flows = w.get('background_flows', {})
        self.assertTrue(any(
            tag.get('in', 0) > 0
            for row in flows.values()
            for reason, tag in row['by_reason'].items()
            if reason == '産業除外に伴う背景世帯移管'))
        for a in w['actors'].values():
            self.assertNotEqual(law_id.industry_of(a), 'food')
        run_periods(w, 4)
        for a in w['actors'].values():
            if e.live(a):
                self.assertNotEqual(
                    sectors.classify(a), 'food')
        e.audit(w)

    def test_notrade_stops_sales_but_not_exchanges(self):
        w = e.init(42, 44, 'full')
        law_id.configure(w, notrade=True)
        run_periods(w, 4)
        self.assertEqual([ev for ev in w['events']
                          if ev['kind'] == 'sale'], [])
        self.assertEqual(payments(w, SALE), [])
        self.assertTrue([ev for ev in w['events']
                         if ev['kind'] == 'exchange'])
        e.audit(w)

    def test_legacy_run_has_sales(self):
        # Sanity for the notrade zero above: the same seed without
        # the condition does sell, so the zero is the condition's
        # effect, not an empty fixture.
        w = e.init(42, 44, 'full')
        run_periods(w, 4)
        self.assertTrue([ev for ev in w['events']
                         if ev['kind'] == 'sale'])
        self.assertNotIn('law_id', w)


if __name__ == '__main__':
    unittest.main()
