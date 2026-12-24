import copy
import unittest
from copy import deepcopy

import contracts
import econ_base as eb
import econ_records as er
import engine as e
import history_base as hb
import observation_metrics as om
import run_compare


def changed_table():
    table = deepcopy(om.DEFAULT_CONVERSION_TABLE)
    table['version'] = 'observation-conversion-test-v2'
    table['cash']['index_units_per_source_unit'] = 0.02
    return table


class BaseTestCase(unittest.TestCase):
    def make_world(self, records=False, base=False):
        w = e.init(42, 44)
        e.begin(w)
        if records:
            er.configure(w, True)
        if base:
            eb.configure(w, True)
        return w


class FlagAndVocabularyTests(BaseTestCase):
    def test_flag(self):
        w = self.make_world()
        self.assertNotIn('econ_base_version', w)
        self.assertFalse(eb.enabled(w))
        eb.configure(w, True)
        self.assertTrue(eb.enabled(w))
        self.assertEqual(w['econ_base_version'], eb.VERSION)
        eb.configure(w, False)
        self.assertNotIn('econ_base_version', w)
        for bad in (1, 0, 'yes', None):
            with self.assertRaises(ValueError):
                eb.configure({}, bad)

    def test_vocabulary(self):
        self.assertEqual(eb.DENOMINATIONS, er.DENOMINATIONS)
        self.assertEqual(eb.DEFAULT_MEDIUM, 'currency')
        self.assertEqual(eb.resolve_medium('medium'), 'currency')
        self.assertEqual(eb.resolve_medium('in_kind'), 'in_kind')
        self.assertEqual(eb.resolve_medium('labor'), 'labor')
        self.assertEqual(eb.default_denomination('loan'), 'in_kind')
        self.assertEqual(eb.default_denomination('credit_sale'),
                         'currency')
        self.assertEqual(eb.default_denomination('cash_loan'), 'currency')


class TransferTests(BaseTestCase):
    def test_currency_leg_matches_pay(self):
        off = self.make_world()
        on = self.make_world(base=True)
        moves = [('01', '02', 100, 'テスト支払い'),
                 (e.BG, '01', 50, '背景からの移管')]
        for frm, to, cents, reason in moves:
            self.assertTrue(e.pay(off, frm, to, cents, reason))
            self.assertTrue(eb.transfer(on, e, frm, to,
                                        er.currency_item(cents), reason))
        self.assertEqual(off['money'], on['money'])
        self.assertEqual(off.get('background_flows'),
                         on.get('background_flows'))
        self.assertEqual(off['events'], on['events'])

    def test_transfer_object(self):
        w = self.make_world(base=True)
        oid = e.make(w, '01', 'equipment', 'fixture', 3, 100)
        self.assertTrue(eb.transfer_object(w, '01', '02', oid, 2))
        self.assertEqual(w['objects'][oid]['units'], 1)
        self.assertEqual(w['actors']['02']['inventory'][oid], 2)
        self.assertIn(oid, w['actors']['02']['known_objects'])
        # Insufficient stock: False, and nothing moves.
        self.assertFalse(eb.transfer_object(w, '01', '02', oid, 2))
        self.assertEqual(w['objects'][oid]['units'], 1)
        self.assertEqual(w['actors']['02']['inventory'][oid], 2)
        # Owner mismatch: '02' holds inventory but does not own stock.
        self.assertFalse(eb.transfer_object(w, '02', '01', oid, 1))

    def test_transfer_inventory(self):
        w = self.make_world(base=True)
        oid = e.make(w, '01', 'equipment', 'fixture', 3, 100)
        self.assertTrue(eb.transfer_object(w, '01', '02', oid, 2))
        self.assertTrue(eb.transfer_inventory(w, '02', '01', oid, 1))
        self.assertEqual(w['actors']['02']['inventory'][oid], 1)
        self.assertEqual(w['actors']['01']['inventory'][oid], 1)
        self.assertFalse(eb.transfer_inventory(w, '02', '01', oid, 2))
        self.assertEqual(w['actors']['02']['inventory'][oid], 1)

    def test_transfer_object_to_missing_actor_moves_nothing(self):
        w = self.make_world(base=True)
        oid = e.make(w, '01', 'equipment', 'fixture', 3, 100)
        self.assertNotIn('ZZ', w['actors'])
        with self.assertRaises(KeyError):
            eb.transfer_object(w, '01', 'ZZ', oid, 2)
        # The owner's stock is untouched: the failed transfer must
        # not consume units that never arrived anywhere.
        self.assertEqual(w['objects'][oid]['units'], 3)
        # Same through the generic transfer entrance (object leg).
        with self.assertRaises(KeyError):
            eb.transfer(w, e, '01', 'ZZ',
                        {'type': 'object', 'object': oid, 'units': 1},
                        '物の移転')
        self.assertEqual(w['objects'][oid]['units'], 3)

    def test_transfer_inventory_to_missing_actor_moves_nothing(self):
        w = self.make_world(base=True)
        oid = e.make(w, '01', 'equipment', 'fixture', 3, 100)
        self.assertTrue(eb.transfer_object(w, '01', '02', oid, 2))
        self.assertNotIn('ZZ', w['actors'])
        with self.assertRaises(KeyError):
            eb.transfer_inventory(w, '02', 'ZZ', oid, 1)
        # Settlement in kind to a missing recipient leaves the
        # sender's holding exactly as it was.
        self.assertEqual(w['actors']['02']['inventory'][oid], 2)
        # A missing sender likewise raises before the recipient's
        # holding is touched.
        with self.assertRaises(KeyError):
            eb.transfer_inventory(w, 'ZZ', '01', oid, 1)
        self.assertNotIn(oid, w['actors']['01'].get('inventory', {}))

    def test_time_leg_and_obligation_leg(self):
        w = self.make_world(base=True)
        w['actors']['01']['hours'] = 10
        self.assertEqual(eb.time_item(3), {'type': 'time', 'hours': 3})
        self.assertTrue(eb.transfer(w, e, '01', '02', eb.time_item(3),
                                    '労働'))
        self.assertEqual(w['actors']['01']['hours'], 7)
        self.assertFalse(eb.transfer(w, e, '01', '02', eb.time_item(8),
                                     '労働'))
        self.assertEqual(w['actors']['01']['hours'], 7)
        with self.assertRaises(ValueError):
            eb.time_item(-1)
        with self.assertRaises(ValueError):
            eb.transfer(w, e, '01', '02', er.obligation_item('C1'), '請求')

    def test_nonpositive_units_are_rejected_at_the_entrances(self):
        w = self.make_world(base=True)
        oid = e.make(w, '01', 'equipment', 'fixture', 3, 100)
        self.assertTrue(eb.transfer_object(w, '01', '02', oid, 2))
        for bad in (0, -1, -3, 1.5, True):
            with self.subTest(units=bad):
                with self.assertRaises(ValueError):
                    eb.transfer_object(w, '01', '02', oid, bad)
                with self.assertRaises(ValueError):
                    eb.transfer_inventory(w, '02', '01', oid, bad)
                with self.assertRaises(ValueError):
                    eb.transfer(w, e, '01', '02',
                                {'type': 'object', 'object': oid,
                                 'units': bad}, '物量の移転')
        # Nothing moved in either direction for any rejected count:
        # a negative count must not run the transfer backwards.
        self.assertEqual(w['objects'][oid]['units'], 1)
        self.assertEqual(w['actors']['02']['inventory'][oid], 2)
        self.assertNotIn(oid, w['actors']['01'].get('inventory', {}))

    def test_nonfinite_hours_are_rejected(self):
        w = self.make_world(base=True)
        w['actors']['01']['hours'] = 10
        for bad in (float('nan'), float('inf'), float('-inf')):
            with self.subTest(hours=bad):
                with self.assertRaises(ValueError):
                    eb.time_item(bad)
                with self.assertRaises(ValueError):
                    eb.transfer(w, e, '01', '02',
                                {'type': 'time', 'hours': bad}, '労働')
        self.assertEqual(w['actors']['01']['hours'], 10)


class DenominatedSettlementTests(BaseTestCase):
    def credit_world(self):
        w = self.make_world(records=True, base=True)
        goods = e.make(w, '01', 'equipment', 'fixture', 1, 100)
        settle_oid = e.make(w, '02', 'equipment', 'fixture', 5, 10)
        e.relation(w, '02', '01')['trust'] = .8
        return w, goods, settle_oid

    def test_credit_sale_in_kind_paid(self):
        w, goods, settle_oid = self.credit_world()
        w['actors']['02']['inventory'] = {settle_oid: 2}
        self.assertTrue(contracts.issue(
            w, e, '01', '02', goods, 'credit_sale',
            denomination='in_kind',
            subject={'object': settle_oid, 'units': 2}))
        row = w['contracts']['C1']
        self.assertEqual(row['denomination'], 'in_kind')
        self.assertEqual(row['subject'],
                         {'object': settle_oid, 'units': 2})
        self.assertEqual(row['amount'], 100)
        obs = {r['id']: r for r in er.obligations(w)}
        self.assertEqual(obs['C1']['denomination'], 'in_kind')
        self.assertEqual(obs['C1']['subject'],
                         {'type': 'object', 'object': settle_oid,
                          'units': 2, 'action': 'pay'})
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(row['status'], 'paid')
        self.assertEqual(w['actors']['02']['inventory'][settle_oid], 0)
        self.assertEqual(w['actors']['01']['inventory'][settle_oid], 2)
        settlements = [x for x in er.exchanges(w)
                       if x['form'] == 'settlement']
        self.assertEqual(settlements[-1]['legs'], [
            {'from': '02', 'to': '01',
             'item': {'type': 'object', 'object': settle_oid,
                      'units': 2}}])
        self.assertEqual(er.check_all_refs(w), [])

    def test_credit_sale_in_kind_defaulted(self):
        w, goods, settle_oid = self.credit_world()
        w['actors']['02']['inventory'] = {settle_oid: 1}
        self.assertTrue(contracts.issue(
            w, e, '01', '02', goods, 'credit_sale',
            denomination='in_kind',
            subject={'object': settle_oid, 'units': 2}))
        trust_before = e.relation(w, '01', '02')['trust']
        w['period'] = 1
        contracts.settle(w, e)
        row = w['contracts']['C1']
        self.assertEqual(row['status'], 'defaulted')
        self.assertLess(e.relation(w, '01', '02')['trust'], trust_before)
        self.assertEqual(w['actors']['02']['inventory'][settle_oid], 1)
        self.assertNotIn('settlement',
                         [x['form'] for x in er.exchanges(w)])

    def cash_world(self):
        w = self.make_world(records=True, base=True)
        e.relation(w, '02', '01')['trust'] = .8
        return w

    def test_cash_loan_labor_paid(self):
        w = self.cash_world()
        self.assertTrue(contracts.cash_loan(
            w, e, '01', '02', 300, 1, denomination='labor',
            subject={'hours': 5}))
        row = w['contracts']['C1']
        self.assertEqual(row['denomination'], 'labor')
        obs = {r['id']: r for r in er.obligations(w)}
        self.assertEqual(obs['C1']['denomination'], 'labor')
        self.assertEqual(obs['C1']['subject'],
                         {'type': 'time', 'hours': 5})
        w['actors']['02']['hours'] = 10
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(row['status'], 'paid')
        self.assertEqual(w['actors']['02']['hours'], 5)
        settlements = [x for x in er.exchanges(w)
                       if x['form'] == 'settlement']
        self.assertEqual(settlements[-1]['legs'], [
            {'from': '02', 'to': None,
             'item': {'type': 'time', 'hours': 5}}])

    def test_cash_loan_labor_defaulted(self):
        w = self.cash_world()
        self.assertTrue(contracts.cash_loan(
            w, e, '01', '02', 300, 1, denomination='labor',
            subject={'hours': 5}))
        w['actors']['02']['hours'] = 3
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'defaulted')
        self.assertEqual(w['actors']['02']['hours'], 3)

    def test_denomination_requires_base(self):
        w = self.make_world(records=True, base=False)
        goods = e.make(w, '01', 'equipment', 'fixture', 1, 100)
        other = e.make(w, '02', 'equipment', 'fixture', 5, 10)
        e.relation(w, '02', '01')['trust'] = .8
        with self.assertRaises(ValueError):
            contracts.issue(w, e, '01', '02', goods, 'credit_sale',
                            denomination='in_kind',
                            subject={'object': other, 'units': 1})
        with self.assertRaises(ValueError):
            contracts.cash_loan(w, e, '01', '02', 300, 1,
                                denomination='labor',
                                subject={'hours': 5})

    def test_denomination_rejected_for_loan_and_bad_shapes(self):
        w = self.make_world(records=True, base=True)
        goods = e.make(w, '01', 'equipment', 'fixture', 1, 100)
        e.relation(w, '02', '01')['trust'] = .8
        with self.assertRaises(ValueError):
            contracts.issue(w, e, '01', '02', goods, 'loan',
                            denomination='currency')
        with self.assertRaises(ValueError):
            contracts.issue(w, e, '01', '02', goods, 'credit_sale',
                            denomination='score')
        with self.assertRaises(ValueError):
            contracts.issue(w, e, '01', '02', goods, 'credit_sale',
                            denomination='in_kind',
                            subject={'object': 'O9999999', 'units': 1})
        with self.assertRaises(ValueError):
            contracts.issue(w, e, '01', '02', goods, 'credit_sale',
                            denomination='in_kind',
                            subject={'object': goods, 'units': 0})
        with self.assertRaises(ValueError):
            contracts.issue(w, e, '01', '02', goods, 'credit_sale',
                            denomination='labor',
                            subject={'hours': 0})
        for bad_hours in (float('nan'), float('inf')):
            with self.subTest(hours=bad_hours):
                with self.assertRaises(ValueError):
                    contracts.issue(w, e, '01', '02', goods, 'credit_sale',
                                    denomination='labor',
                                    subject={'hours': bad_hours})
        with self.assertRaises(ValueError):
            contracts.issue(w, e, '01', '02', goods, 'credit_sale',
                            denomination='currency',
                            subject={'object': goods, 'units': 1})


class ReproductionTests(BaseTestCase):
    """In-process intermediate gate, plus the two additional tests."""

    def steps(self, w):
        box = {}

        def make_phase1():
            box['loan_oid'] = e.make(w, '01', 'equipment', 'fixture',
                                     1, 100)
            box['sale_oid'] = e.make(w, '01', 'creative_work', 'fixture',
                                     1, 100)
            e.make(w, '01', 'equipment', 'fixture', 1, 100)
            e.relation(w, '02', '01')['trust'] = .8

        def issue_phase1():
            self.assertTrue(contracts.issue(w, e, '01', '02',
                                            box['loan_oid'], 'loan'))
            self.assertTrue(contracts.issue(w, e, '01', '02',
                                            box['sale_oid'],
                                            'credit_sale'))
            self.assertTrue(contracts.cash_loan(w, e, '01', '02',
                                                300, 1))

        def sell_step():
            self.assertTrue(e.sell(w, '01', '02', e.rng(w, 'econ-test')))

        def settle_phase1():
            w['period'] = 1
            contracts.settle(w, e)

        def make_phase2():
            box['loan2_oid'] = e.make(w, '01', 'equipment', 'fixture',
                                      1, 100)

        def issue_phase2():
            self.assertTrue(contracts.issue(w, e, '01', '02',
                                            box['loan2_oid'], 'loan'))
            self.assertTrue(contracts.cash_loan(w, e, '01', '02',
                                                300, 1))

        def sabotage():
            w['actors']['02']['borrowed_equipment'][box['loan2_oid']] = 0
            w['money']['02'] = 0

        def settle_phase2():
            w['period'] = 2
            contracts.settle(w, e)

        return [make_phase1, issue_phase1, sell_step, settle_phase1,
                make_phase2, issue_phase2, sabotage, settle_phase2]

    def drive(self, w, observe=None):
        for step in self.steps(w):
            step()
            if observe is not None:
                observe(w)
        return w

    def test_reproduction_defaults_only(self):
        off = self.drive(self.make_world(records=True, base=False))
        on = self.drive(self.make_world(records=True, base=True))
        # The failing paths were really exercised.
        statuses = sorted(r['status'] for r in on['contracts'].values())
        self.assertEqual(statuses, ['damaged', 'defaulted', 'paid',
                                    'paid', 'returned'])
        events = run_compare.compare_events(off['events'], on['events'])
        self.assertTrue(events['equal'], events)
        world = run_compare.compare_worlds(
            copy.deepcopy(off), copy.deepcopy(on),
            exclude=('econ_base_version',))
        self.assertTrue(world['equal'], world)

    def test_observation_invariance(self):
        plain = self.drive(self.make_world(records=True, base=True))
        observed_default = self.drive(
            self.make_world(records=True, base=True),
            observe=lambda w: om.snapshot(
                w, [om.DEFAULT_CONVERSION_TABLE]))
        observed_changed = self.drive(
            self.make_world(records=True, base=True),
            observe=lambda w: om.snapshot(w, [changed_table()]))
        for observed in (observed_default, observed_changed):
            events = run_compare.compare_events(plain['events'],
                                                observed['events'])
            self.assertTrue(events['equal'], events)
            world = run_compare.compare_worlds(
                copy.deepcopy(plain), copy.deepcopy(observed),
                exclude=('econ_base_version',))
            self.assertTrue(world['equal'], world)
        # The yardstick really changed: the converted median moves
        # while the world above does not.
        base = om.snapshot(plain)['converted'][0]
        changed = om.snapshot(plain, [changed_table()])['converted'][0]
        self.assertNotEqual(base['converted_cash_balance_median'],
                            changed['converted_cash_balance_median'])


class ObligationRefTests(unittest.TestCase):
    def world(self):
        return {'period': 5, 'event_seq': 10, 'events': [],
                'institutions': {}, 'beliefs': {},
                'contracts': {'C1': {'id': 'C1', 'kind': 'cash_loan',
                                     'status': 'open'}},
                'econ_obligations': {'C2': {'id': 'C2', 'period': 7}}}

    def test_obligation_ref_shape(self):
        ref = hb.obligation_ref('C1', 'evidence')
        self.assertEqual(ref, {'target_kind': 'obligation',
                               'target': 'C1', 'type': 'evidence',
                               'lineage': 'epistemic'})
        hb.validate_ref_shape(ref)

    def test_obligation_ref_soundness(self):
        w = self.world()
        self.assertEqual(
            hb.check_refs(w, [hb.obligation_ref('C1', 'evidence')], 5),
            [])
        self.assertTrue(
            hb.check_refs(w, [hb.obligation_ref('C9', 'evidence')], 5))
        # Recorded in the vessel layer, but dated after the horizon.
        self.assertTrue(
            hb.check_refs(w, [hb.obligation_ref('C2', 'evidence')], 5))
        self.assertEqual(
            hb.check_refs(w, [hb.obligation_ref('C2', 'evidence')], 7),
            [])


if __name__ == '__main__':
    unittest.main()
