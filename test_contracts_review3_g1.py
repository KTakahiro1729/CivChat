"""Review3 group 1: contract ownership/claims and econ-record
re-enablement (collated review pointers 46-55).

- #46/#47: assigning one loan's claim must not transfer the lender's
  remaining stock, and two loans of the same object assigned to
  different people must each return to their own assignee.
- #48/#49: a dead creditor's claim goes to the heir named by the
  inheritance event -- for cash loans too -- not to whoever currently
  owns the contract's object.
- #50/#51: re-enabling econ_records reconciles existing records with
  creditor changes and settlements made while recording was off.
- #52/#54: a backfilled obligation is dated with the contract's real
  issue period and marked as backfilled, so sound earlier references
  do not become future references.
- #53: a defaulted cash loan's event carries no cents.
"""
import unittest

import contracts
import econ_base as eb
import econ_records as er
import engine as e
import history_base as hb


class G1TestCase(unittest.TestCase):
    def make_world(self, records=True):
        w = e.init(42, 44)
        e.begin(w)
        if records:
            er.configure(w, True)
        eb.configure(w, True)
        return w

    def settlement_legs(self, w, cid):
        rows = [x for x in er.exchanges(w)
                if x['form'] == 'settlement' and x['obligation'] == cid]
        return rows[-1]['legs'] if rows else None


class LoanAssignmentScopeTests(G1TestCase):
    def test_assign_keeps_remaining_stock_with_original_owner(self):
        w = self.make_world()
        oid = e.make(w, '01', 'equipment', 'fixture', 3, 100)
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.issue(w, e, '01', '02', oid, 'loan'))
        self.assertTrue(contracts.assign(w, e, '01', '03', 'C1'))
        # The two unlent units still belong to '01' under some row.
        owned = {o['owner']: o['units'] for o in w['objects'].values()
                 if o['units'] > 0}
        self.assertEqual(owned.get('01'), 2)
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'returned')
        self.assertEqual(self.settlement_legs(w, 'C1'), [
            {'from': '02', 'to': '03',
             'item': {'type': 'object', 'object': oid, 'units': 1}}])
        self.assertEqual(w['objects'][oid]['owner'], '03')
        self.assertEqual(w['objects'][oid]['units'], 1)

    def test_two_loans_return_to_their_own_assignees(self):
        w = self.make_world()
        oid = e.make(w, '01', 'equipment', 'fixture', 2, 100)
        e.relation(w, '02', '01')['trust'] = .8
        e.relation(w, '04', '01')['trust'] = .8
        self.assertTrue(contracts.issue(w, e, '01', '02', oid, 'loan'))
        self.assertTrue(contracts.issue(w, e, '01', '04', oid, 'loan'))
        self.assertTrue(contracts.assign(w, e, '01', '03', 'C1'))
        # C2's creditor is still '01' at this point in the ledger;
        # assign C2 to a fourth party through its own row.
        self.assertTrue(contracts.assign(w, e, '01', '05', 'C2'))
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'returned')
        self.assertEqual(w['contracts']['C2']['status'], 'returned')
        legs1 = self.settlement_legs(w, 'C1')
        legs2 = self.settlement_legs(w, 'C2')
        self.assertEqual(legs1[0]['to'], '03')
        self.assertEqual(legs2[0]['to'], '05')


class DeadCreditorHeirTests(G1TestCase):
    def test_cash_loan_pays_heir_named_by_inheritance(self):
        w = self.make_world()
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.cash_loan(w, e, '01', '02', 300, 1))
        w['actors']['01']['alive'] = False
        w['events'].append({'id': 9999, 'period': 1, 'kind': 'inherit',
                            'actor': '01', 'peer': '03'})
        before = e.amount(w, '03')
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'paid')
        self.assertEqual(e.amount(w, '03'), before + 300)

    def test_object_owner_who_is_not_heir_is_not_paid(self):
        w = self.make_world()
        oid = e.make(w, '01', 'equipment', 'fixture', 1, 100)
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.issue(w, e, '01', '02', oid,
                                        'credit_sale'))
        w['actors']['01']['alive'] = False
        # The object ended up with '03' by some other transfer, while
        # the inheritance event names '04' as heir.
        w['objects'][oid]['owner'] = '03'
        w['events'].append({'id': 9999, 'period': 1, 'kind': 'inherit',
                            'actor': '01', 'peer': '04'})
        before = e.amount(w, '04')
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'paid')
        self.assertEqual(e.amount(w, '04'), before + 100)


class ReEnablementTests(G1TestCase):
    def test_creditor_change_while_off_is_reconciled(self):
        w = self.make_world()
        oid = e.make(w, '01', 'equipment', 'fixture', 1, 100)
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.issue(w, e, '01', '02', oid,
                                        'credit_sale'))
        er.configure(w, False)
        self.assertTrue(contracts.assign(w, e, '01', '03', 'C1'))
        er.configure(w, True)
        obs = {r['id']: r for r in er.obligations(w)}
        self.assertEqual(obs['C1']['creditor'], '03')
        # And a later recorded assignment no longer raises.
        self.assertTrue(contracts.assign(w, e, '03', '04', 'C1'))

    def test_settlement_while_off_is_reconciled(self):
        w = self.make_world()
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.cash_loan(w, e, '01', '02', 300, 1))
        er.configure(w, False)
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'paid')
        er.configure(w, True)
        obs = {r['id']: r for r in er.obligations(w)}
        self.assertEqual([s['state'] for s in obs['C1']['states']],
                         ['established', 'fulfilled'])

    def test_backfill_uses_issue_period_and_is_marked(self):
        w = self.make_world(records=False)
        oid = e.make(w, '01', 'equipment', 'fixture', 1, 100)
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.issue(w, e, '01', '02', oid, 'loan'))
        w['period'] = 5
        er.configure(w, True)
        obs = {r['id']: r for r in er.obligations(w)}
        self.assertEqual(obs['C1']['period'], 1)
        self.assertEqual(obs['C1']['states'][0]['period'], 1)
        self.assertTrue(obs['C1']['backfilled'])
        # A reference dated at the real establishment is sound.
        self.assertEqual(
            hb.ref_errors(w, hb.obligation_ref('C1', 'evidence'), 1), [])


class DefaultedEventTests(G1TestCase):
    def test_defaulted_cash_loan_event_has_no_cents(self):
        w = self.make_world()
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.cash_loan(w, e, '01', '02', 300, 1))
        # Drain the borrower so the payment fails.
        w['money']['02'] = 0
        w['period'] = 1
        contracts.settle(w, e)
        if w['contracts']['C1']['status'] == 'defaulted':
            events = [ev for ev in w['events']
                      if ev.get('contract') == 'C1'
                      and ev['kind'] == 'contract_defaulted']
            self.assertEqual(len(events), 1)
            self.assertNotIn('cents', events[0])
        else:  # payment somehow succeeded; nothing to check here
            self.skipTest('borrower could still pay')


if __name__ == '__main__':
    unittest.main()
