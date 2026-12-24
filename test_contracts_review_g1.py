"""Review2 group 1: contract records vs. actual settlement.

Regression tests for the collated review, package 3, items #1, #5,
#6 and #8 (CivChat_大規模レビュー照合_2026-12-20.md):

- #1: an assigned equipment loan returned the object into the
  original lender's stock while the record layer's settlement leg
  named the assignee as recipient.
- #5: the settlement destination on a creditor's death differed by
  contract kind (credit sales diverted to the object's owner, cash
  loans paid the dead account).
- #6: a cash loan settled in kind or in labour still logged its
  face amount as `cents` on the legacy settlement event.
- #8: enabling econ_records mid-life (cli_commands/advance) left
  pre-existing contracts unrecorded, so their settlement or
  assignment raised ValueError in the record layer.

Item #2 (the labour subject's `action` was validated but never
executed) was resolved separately by decision (B): the field
itself was removed, so labour subjects are now {hours} only
(labor-action-removal-2026-12-21). The labour fixtures below use
the new shape.
"""
import unittest

import contracts
import econ_base as eb
import econ_records as er
import engine as e


class G1TestCase(unittest.TestCase):
    def make_world(self, records=True, base=True):
        w = e.init(42, 44)
        e.begin(w)
        if records:
            er.configure(w, True)
        if base:
            eb.configure(w, True)
        return w

    def settlement_legs(self, w, cid):
        rows = [x for x in er.exchanges(w)
                if x['form'] == 'settlement' and x['obligation'] == cid]
        return rows[-1]['legs'] if rows else None


class LoanAssignmentTests(G1TestCase):
    """#1: the loan's return and its record name the same recipient."""

    def test_assigned_loan_returns_to_assignee(self):
        w = self.make_world()
        oid = e.make(w, '01', 'equipment', 'fixture', 1, 100)
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.issue(w, e, '01', '02', oid, 'loan'))
        self.assertTrue(contracts.assign(w, e, '01', '03', 'C1'))
        # Ownership follows the claim, so the owner stock the object
        # returns into is the assignee's.
        self.assertEqual(w['objects'][oid]['owner'], '03')
        w['period'] = 1
        contracts.settle(w, e)
        row = w['contracts']['C1']
        self.assertEqual(row['status'], 'returned')
        self.assertEqual(w['objects'][oid]['units'], 1)
        self.assertEqual(w['objects'][oid]['owner'], '03')
        self.assertEqual(self.settlement_legs(w, 'C1'), [
            {'from': '02', 'to': '03',
             'item': {'type': 'object', 'object': oid, 'units': 1}}])
        self.assertEqual(er.check_all_refs(w), [])

    def test_unassigned_loan_record_matches_return(self):
        w = self.make_world()
        oid = e.make(w, '01', 'equipment', 'fixture', 1, 100)
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.issue(w, e, '01', '02', oid, 'loan'))
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'returned')
        self.assertEqual(self.settlement_legs(w, 'C1'), [
            {'from': '02', 'to': '01',
             'item': {'type': 'object', 'object': oid, 'units': 1}}])

    def test_loan_record_names_owner_after_creditor_death(self):
        w = self.make_world()
        oid = e.make(w, '01', 'equipment', 'fixture', 1, 100)
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.issue(w, e, '01', '02', oid, 'loan'))
        # Creditor dies; inheritance moves the object to an heir.
        w['actors']['01']['alive'] = False
        w['objects'][oid]['owner'] = '03'
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'returned')
        self.assertEqual(self.settlement_legs(w, 'C1'), [
            {'from': '02', 'to': '03',
             'item': {'type': 'object', 'object': oid, 'units': 1}}])


class DeadCreditorTests(G1TestCase):
    """#5: one settlement-destination rule on the creditor's death."""

    def cash_world(self):
        w = self.make_world()
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.cash_loan(w, e, '01', '02', 300, 1))
        return w

    def test_cash_loan_dead_creditor_pays_background(self):
        w = self.cash_world()
        dead_before = e.amount(w, '01')
        bg_before = e.amount(w, e.BG)
        w['actors']['01']['alive'] = False
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'paid')
        self.assertEqual(e.amount(w, '01'), dead_before)
        self.assertEqual(e.amount(w, e.BG), bg_before + 300)
        self.assertEqual(self.settlement_legs(w, 'C1'), [
            {'from': '02', 'to': e.BG,
             'item': {'type': 'currency', 'cents': 300}}])

    def test_cash_loan_live_creditor_unchanged(self):
        w = self.cash_world()
        before = e.amount(w, '01')
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'paid')
        self.assertEqual(e.amount(w, '01'), before + 300)
        self.assertEqual(self.settlement_legs(w, 'C1'), [
            {'from': '02', 'to': '01',
             'item': {'type': 'currency', 'cents': 300}}])

    def test_credit_sale_dead_creditor_pays_object_heir(self):
        w = self.make_world()
        oid = e.make(w, '01', 'equipment', 'fixture', 1, 100)
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.issue(w, e, '01', '02', oid,
                                        'credit_sale'))
        # Creditor dies; inheritance moves the object to an heir.
        w['actors']['01']['alive'] = False
        w['objects'][oid]['owner'] = '03'
        before = e.amount(w, '03')
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'paid')
        self.assertEqual(e.amount(w, '03'), before + 100)
        self.assertEqual(self.settlement_legs(w, 'C1'), [
            {'from': '02', 'to': '03',
             'item': {'type': 'currency', 'cents': 100}}])

    def test_credit_sale_dead_creditor_no_heir_pays_background(self):
        w = self.make_world()
        oid = e.make(w, '01', 'equipment', 'fixture', 1, 100)
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.issue(w, e, '01', '02', oid,
                                        'credit_sale'))
        dead_before = e.amount(w, '01')
        bg_before = e.amount(w, e.BG)
        w['actors']['01']['alive'] = False
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'paid')
        self.assertEqual(e.amount(w, '01'), dead_before)
        self.assertEqual(e.amount(w, e.BG), bg_before + 100)

    def test_labour_cash_loan_dead_creditor_still_settles(self):
        w = self.make_world()
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.cash_loan(
            w, e, '01', '02', 300, 1, denomination='labor',
            subject={'hours': 5}))
        w['actors']['01']['alive'] = False
        w['actors']['02']['hours'] = 10
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'paid')
        self.assertEqual(w['actors']['02']['hours'], 5)
        self.assertEqual(self.settlement_legs(w, 'C1'), [
            {'from': '02', 'to': None,
             'item': {'type': 'time', 'hours': 5}}])


class AltSettlementCentsTests(G1TestCase):
    """#6: no face-amount cents on non-currency settlement events."""

    def settle_events(self, w, cid):
        return [ev for ev in w['events']
                if ev.get('contract') == cid
                and ev['kind'].startswith('contract_')]

    def test_labour_settlement_event_has_no_cents(self):
        w = self.make_world()
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.cash_loan(
            w, e, '01', '02', 300, 1, denomination='labor',
            subject={'hours': 5}))
        w['actors']['02']['hours'] = 10
        w['period'] = 1
        contracts.settle(w, e)
        events = [ev for ev in self.settle_events(w, 'C1')
                  if ev['kind'] == 'contract_paid']
        self.assertEqual(len(events), 1)
        self.assertNotIn('cents', events[0])

    def test_currency_settlement_event_keeps_cents(self):
        w = self.make_world()
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.cash_loan(w, e, '01', '02', 300, 1))
        w['period'] = 1
        contracts.settle(w, e)
        events = [ev for ev in self.settle_events(w, 'C1')
                  if ev['kind'] == 'contract_paid']
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['cents'], 300)


class MidLifeEnablementTests(G1TestCase):
    """#8: contracts issued unrecorded settle after enablement."""

    def unrecorded_world(self):
        w = self.make_world(records=False, base=True)
        loan_oid = e.make(w, '01', 'equipment', 'fixture', 1, 100)
        sale_oid = e.make(w, '01', 'creative_work', 'fixture', 1, 100)
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.issue(w, e, '01', '02', loan_oid,
                                        'loan'))
        self.assertTrue(contracts.issue(w, e, '01', '02', sale_oid,
                                        'credit_sale'))
        self.assertTrue(contracts.cash_loan(w, e, '01', '02', 300, 1))
        return w

    def test_configure_backfills_open_contracts(self):
        w = self.unrecorded_world()
        self.assertEqual(er.counts(w)['obligations'], 0)
        er.configure(w, True)
        obs = {r['id']: r for r in er.obligations(w)}
        self.assertEqual(sorted(obs), ['C1', 'C2', 'C3'])
        self.assertEqual(obs['C1']['kind'], 'loan')
        self.assertEqual(obs['C1']['denomination'], 'in_kind')
        self.assertEqual(obs['C3']['subject'],
                         {'type': 'currency', 'cents': 300,
                          'action': 'pay'})
        for row in obs.values():
            self.assertEqual([s['state'] for s in row['states']],
                             ['established'])
            # No fabricated evidence for a pre-layer issue event.
            self.assertEqual(row['refs'], [])
        # No establishing exchanges are invented either.
        self.assertEqual(er.counts(w)['exchanges'], 0)
        self.assertEqual(er.check_all_refs(w), [])
        # Idempotent: a second configure changes nothing.
        er.configure(w, True)
        self.assertEqual(er.counts(w)['obligations'], 3)

    def test_settle_and_assign_after_enablement(self):
        w = self.unrecorded_world()
        er.configure(w, True)
        self.assertTrue(contracts.assign(w, e, '01', '03', 'C2'))
        w['period'] = 1
        contracts.settle(w, e)  # must not raise ValueError
        statuses = {cid: row['status']
                    for cid, row in w['contracts'].items()}
        self.assertEqual(statuses, {'C1': 'returned', 'C2': 'paid',
                                    'C3': 'paid'})
        obs = {r['id']: r for r in er.obligations(w)}
        self.assertEqual(obs['C2']['creditor'], '03')
        for row in obs.values():
            self.assertEqual([s['state'] for s in row['states']],
                             ['established', 'fulfilled'])
        self.assertEqual(er.check_all_refs(w), [])

    def test_settled_rows_are_not_backfilled(self):
        w = self.unrecorded_world()
        w['period'] = 1
        contracts.settle(w, e)
        er.configure(w, True)
        self.assertEqual(er.counts(w)['obligations'], 0)

    def test_record_settle_stays_strict_without_migration(self):
        # The record layer itself still rejects a settle for an
        # obligation it has never seen; the fix is the migration in
        # configure, not a silent catch in record_settle.
        w = self.make_world()
        row = dict(id='C9', kind='cash_loan', status='paid')
        with self.assertRaises(ValueError):
            er.record_settle(w, row, {'id': 1, 'period': 1}, [])


if __name__ == '__main__':
    unittest.main()
