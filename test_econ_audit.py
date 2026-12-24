"""Review110 group 2: economy audit and record foundations.

- B-15: a dead minor with no surviving carer leaves its balance to
  the background sector (the sink inheritance uses for an estate
  with no taker), not stranded in the dead minor's account.
- B-16: objects reconcile per id (created + moved_in == homes +
  worn + background_sold + moved_out) and money reconciles beyond
  the grand total (background balance against recorded flows, dead
  accounts empty, no negative non-background balance).
- B-18: holdings are read through econ_base.holding/has_holding/
  holdings, which name every home a unit can sit in.
- B-21: the record layer's time validation matches the behaviour
  layer's: bool, NaN, infinity and negative hours are refused.
"""
import math
import random
import unittest

import child_mortality as cmo
import contracts
import econ_base as eb
import econ_records as er
import engine as e


def small_world():
    w = e.init(40001, 44, 'full')
    e.begin(w)
    return w


class DeadMinorEstate(unittest.TestCase):
    def kill(self, w, cid):
        w['period'] = 3
        c = w['children'][cid]
        c['age'] = 0
        c.pop('born', None)
        return cmo.year(w, lambda w, k: 0., lambda w, r: 1., e.pay,
                        e.log, e.live, lambda loc: 'R')

    def test_orphan_balance_goes_to_background(self):
        w = small_world()
        cid = next(i for i, c in w['children'].items()
                   if not c.get('adult'))
        for parent in w['children'][cid]['parents']:
            if parent in w['actors']:
                w['actors'][parent]['alive'] = False
        w['money'][cid] = w['money'].get(cid, 0) + 777
        w['money'][e.BG] -= 777  # keep the total where it was
        before = w['money'][e.BG]
        self.kill(w, cid)
        self.assertEqual(w['children'][cid]['adult'], 'dead')
        self.assertEqual(w['money'][cid], 0)
        self.assertEqual(w['money'][e.BG], before + 777)

    def test_carer_still_receives_the_balance(self):
        w = small_world()
        cid = next(i for i, c in w['children'].items()
                   if not c.get('adult')
                   and any(p in w['actors'] and e.live(w['actors'][p])
                           for p in c['parents']))
        carer = next(p for p in w['children'][cid]['parents']
                     if p in w['actors'] and e.live(w['actors'][p]))
        w['money'][cid] = w['money'].get(cid, 0) + 500
        w['money'][e.BG] -= 500
        before = w['money'][carer]
        self.kill(w, cid)
        self.assertEqual(w['money'][cid], 0)
        self.assertEqual(w['money'][carer], before + 500)


class TimeValidation(unittest.TestCase):
    def test_record_layer_refuses_what_behaviour_layer_refuses(self):
        for bad in (True, False, math.nan, math.inf, -math.inf, -1,
                    -0.5, '3', None):
            with self.assertRaises(ValueError, msg=repr(bad)):
                er.time_item(bad)
            with self.assertRaises(ValueError, msg=repr(bad)):
                er._validate_item({'type': 'time', 'hours': bad})
            with self.assertRaises(ValueError, msg=repr(bad)):
                eb.time_item(bad)

    def test_ordinary_hours_still_pass(self):
        for good in (0, 3, 2.5):
            self.assertEqual(er.time_item(good),
                             {'type': 'time', 'hours': good})
            self.assertEqual(
                er._validate_item({'type': 'time', 'hours': good}),
                {'type': 'time', 'hours': good})


class ObjectLedger(unittest.TestCase):
    def test_make_sell_wear_background_sale_reconcile(self):
        w = small_world()
        oid = e.make(w, '01', 'equipment', 'fixture', 5, 100)
        self.assertTrue(e.sell(w, '01', '02', random.Random(1),
                               only={oid}))
        self.assertEqual(eb.holding(w, '02', oid)['inventory'], 1)
        self.assertEqual(eb.consume_holding(w, '02', oid), 'inventory')
        eb.record_object_background_sale(w, oid, 2)
        w['objects'][oid]['units'] -= 2
        entry = w['object_ledger'][oid]
        self.assertEqual(entry, {'created': 5, 'worn': 1,
                                 'background_sold': 2, 'moved_in': 0,
                                 'moved_out': 0})
        self.assertEqual(eb.total_units(w, oid), 2)
        eb.audit_objects(w, e.BG)

    def test_tampered_home_is_caught(self):
        w = small_world()
        oid = e.make(w, '01', 'equipment', 'fixture', 3, 100)
        eb.audit_objects(w, e.BG)
        w['actors']['02'].setdefault('inventory', {})[oid] = 1
        with self.assertRaises(AssertionError):
            eb.audit_objects(w, e.BG)

    def test_unknown_object_in_a_home_is_caught(self):
        w = small_world()
        w['actors']['02'].setdefault('inventory', {})['O9999999'] = 1
        with self.assertRaises(AssertionError):
            eb.audit_objects(w, e.BG)

    def test_holdings_name_every_home(self):
        w = small_world()
        oid = e.make(w, '01', 'equipment', 'fixture', 6, 100)
        w['objects'][oid]['units'] = 1
        w['actors']['02'].setdefault('inventory', {})[oid] = 2
        w['actors']['03'].setdefault('borrowed_equipment', {})[oid] = 1
        w['background_inventory'] = {oid: 1}
        w.setdefault('institutions', {})['inst'] = {
            'account': 'institution:inst', 'medium_stock': {oid: 1}}
        h = eb.holdings(w, oid)
        self.assertEqual(h['owner_stock'], 1)
        self.assertEqual(h['inventory'], {'02': 2})
        self.assertEqual(h['borrowed'], {'03': 1})
        self.assertEqual(h['background_inventory'], 1)
        self.assertEqual(h['medium_stock'], {'institution:inst': 1})
        self.assertEqual(eb.total_units(w, oid), 6)
        eb.audit_objects(w, e.BG)
        self.assertTrue(eb.has_holding(w, '03', oid))
        self.assertFalse(eb.has_holding(w, '03', oid,
                                        include_borrowed=False))

    def test_loan_assignment_split_and_return_reconcile(self):
        w = small_world()
        oid = e.make(w, '01', 'equipment', 'fixture', 3, 100)
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.issue(w, e, '01', '02', oid, 'loan'))
        self.assertTrue(contracts.assign(w, e, '01', '03', 'C1'))
        eb.audit_objects(w, e.BG)
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'returned')
        eb.audit_objects(w, e.BG)
        self.assertEqual(sum(eb.total_units(w, o) for o in w['objects']
                             if o in w['object_ledger']),
                         sum(entry['created'] - entry['worn']
                             - entry['background_sold']
                             for entry in w['object_ledger'].values()))

    def test_legacy_world_seeds_opening_at_first_change(self):
        w = small_world()
        oid = e.make(w, '01', 'equipment', 'fixture', 4, 100)
        del w['object_ledger']  # a world saved before the ledger
        eb.audit_objects(w, e.BG)  # structure only, no history to check
        self.assertEqual(eb.consume_holding(w, '01', oid), 'owner_stock')
        self.assertEqual(w['object_ledger'][oid]['created'], 4)
        self.assertEqual(w['object_ledger'][oid]['worn'], 1)
        eb.audit_objects(w, e.BG)


class MoneyAudit(unittest.TestCase):
    def test_running_world_reconciles(self):
        w = small_world()
        for _ in range(4):
            e.step(w, None, False)
            e.audit(w)

    def test_bypass_of_payment_entrance_is_caught(self):
        w = small_world()
        e.step(w, None, False)
        eb.audit_money(w, e.BG, e.live)
        # Total preserved, so the old grand-total check passed this.
        w['money'][e.BG] -= 100
        w['money']['01'] += 100
        self.assertEqual(sum(w['money'].values()), w['money_initial'])
        with self.assertRaises(AssertionError):
            eb.audit_money(w, e.BG, e.live)

    def test_dead_actor_balance_is_caught(self):
        w = small_world()
        w['actors']['01']['alive'] = False
        self.assertGreater(w['money']['01'], 0)
        with self.assertRaises(AssertionError):
            eb.audit_money(w, e.BG, e.live)

    def test_dead_minor_balance_is_caught(self):
        w = small_world()
        cid = next(i for i, c in w['children'].items()
                   if not c.get('adult'))
        w['children'][cid]['adult'] = 'dead'
        w['money'][cid] = w['money'].get(cid, 0) + 10
        w['money'][e.BG] -= 10
        with self.assertRaises(AssertionError):
            eb.audit_money(w, e.BG, e.live)

    def test_negative_non_background_balance_is_caught(self):
        w = small_world()
        w['money']['01'] = -1
        w['money'][e.BG] += 1
        with self.assertRaises(AssertionError):
            eb.audit_money(w, e.BG, e.live)

    def test_negative_latent_balance_is_allowed(self):
        # B-06 (merged main): a latent payer is not capped by its
        # balance, so the money audit must not reject a negative
        # latent account while still rejecting other negatives.
        w = small_world()
        w['money']['latent:01'] = -1
        w['money']['01'] += 1
        eb.audit_money(w, e.BG, e.live)

    def test_background_flows_by_reason_mismatch_is_caught(self):
        w = small_world()
        e.step(w, None, False)
        row = next(iter(w['background_flows'].values()))
        tag = next(iter(row['by_reason'].values()))
        tag['in'] += 1
        with self.assertRaises(AssertionError):
            eb.audit_money(w, e.BG, e.live)


if __name__ == '__main__':
    unittest.main()
