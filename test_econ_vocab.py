"""N7: effect vocabulary expansion (next package design section 3.4).

The vocabulary under test is the emergence mechanism's: the causal-rule
effect forms in causal_rules (validation and execution), the PORTABLE
subset for catalog mechanisms, and the contracts-layer claim
assignment underneath. Everything new is gated on the generalized
substrate (econ_base, N3): with the substrate off, the new forms
validate but execute as no-ops.

The acceptance test is the composition experiment at the bottom: a
deferred, labour-denominated credit sale whose claim is then assigned
to a third party and settled to that third party -- a form an observer
could later classify as credit money -- composed entirely from causal
rules, with no cents moving at any point (credit precedes money,
section 7.3 layer 1).
"""
import unittest

import causal_rules as cr
import contracts
import econ_base as eb
import econ_records as er
import emergence
import engine as e


def spec_with(effects, conditions=()):
    return {'schema': 2, 'rules': [{
        'id': 'r1', 'selector': 'origin',
        'conditions': list(conditions), 'effects': effects,
        'outcome': {'effect': 0, 'minimum': 0.5}}]}


class VocabTestCase(unittest.TestCase):
    def make_world(self, records=True, base=True):
        w = e.init(42, 44)
        e.begin(w)
        if records:
            er.configure(w, True)
        if base:
            eb.configure(w, True)
        return w

    def rec(self, actor, rid='n7:test'):
        return {'id': rid, 'actor': actor, 'period': 0}


class ValidationTests(VocabTestCase):
    def test_new_ops_validate(self):
        for ef in ({'op': 'transfer_resource', 'kind': 'equipment',
                    'units': 2},
                   {'op': 'transfer_time', 'hours': 3},
                   {'op': 'assign_claim'},
                   {'op': 'assign_claim', 'kind': 'credit_sale'},
                   {'op': 'pool_contribute',
                    'item': {'type': 'currency', 'cents': 50}},
                   {'op': 'pool_contribute',
                    'item': {'type': 'time', 'hours': 2}},
                   {'op': 'pool_contribute',
                    'item': {'type': 'object', 'kind': 'equipment',
                             'units': 1}},
                   {'op': 'pool_distribute',
                    'item': {'type': 'currency', 'cents': 50},
                    'mode': 'rotation'}):
            self.assertTrue(cr.validate(spec_with([ef])), ef)

    def test_new_ops_reject_bad_shapes(self):
        for ef in ({'op': 'transfer_resource', 'kind': 'equipment',
                    'units': 0},
                   {'op': 'transfer_resource', 'units': 1},
                   {'op': 'transfer_time', 'hours': 0},
                   {'op': 'transfer_time', 'hours': -2},
                   {'op': 'assign_claim', 'kind': 'sale'},
                   {'op': 'pool_contribute',
                    'item': {'type': 'currency', 'cents': 0}},
                   {'op': 'pool_contribute',
                    'item': {'type': 'object', 'kind': 'equipment',
                             'units': 0}},
                   {'op': 'pool_contribute',
                    'item': {'type': 'obligation', 'obligation': 'C1'}},
                   {'op': 'pool_contribute',
                    'item': {'type': 'currency', 'cents': 50},
                    'mode': 'rotation'},
                   {'op': 'pool_distribute',
                    'item': {'type': 'currency', 'cents': 50},
                    'mode': 'random'}):
            with self.assertRaises(ValueError, msg=str(ef)):
                cr.validate(spec_with([ef]))

    def test_denominated_issuance_validates(self):
        for ef in ({'op': 'credit_sale', 'term': 2,
                    'denomination': 'labor',
                    'subject': {'hours': 5}},
                   {'op': 'credit_sale', 'term': 1,
                    'denomination': 'in_kind',
                    'subject': {'object': 'O0000001', 'units': 1}},
                   {'op': 'credit_sale', 'term': 1,
                    'denomination': 'medium'},
                   {'op': 'cash_loan', 'cents': 100, 'term': 3,
                    'denomination': 'labor',
                    'subject': {'hours': 2}}):
            self.assertTrue(cr.validate(spec_with([ef])), ef)

    def test_denominated_issuance_rejects_bad_shapes(self):
        for ef in ({'op': 'loan', 'term': 1, 'denomination': 'currency'},
                   {'op': 'credit_sale', 'term': 1,
                    'denomination': 'score'},
                   {'op': 'credit_sale', 'term': 1,
                    'subject': {'hours': 5}},
                   {'op': 'credit_sale', 'term': 1,
                    'denomination': 'currency',
                    'subject': {'object': 'O0000001', 'units': 1}},
                   {'op': 'credit_sale', 'term': 1,
                    'denomination': 'in_kind',
                    'subject': {'object': 'O0000001', 'units': 0}},
                   {'op': 'cash_loan', 'cents': 100, 'term': 3,
                    'denomination': 'labor',
                    'subject': {'hours': 0}}):
            with self.assertRaises(ValueError, msg=str(ef)):
                cr.validate(spec_with([ef]))

    def test_portable_membership(self):
        for op in ('transfer_resource', 'transfer_time', 'assign_claim'):
            self.assertIn(op, emergence.PORTABLE)
        for op in ('pool_contribute', 'pool_distribute'):
            self.assertNotIn(op, emergence.PORTABLE)

    def test_catalog_mechanism_with_pool_op_is_rejected(self):
        spec = spec_with([{'op': 'pool_contribute',
                           'item': {'type': 'currency', 'cents': 10}}],
                          conditions=[{'field': 'cash', 'op': '>=',
                                       'value': 0}])
        row = {'id': 'pool_attempt', 'spec': spec,
               'source': {'innovation': '1:X', 'sha256': 'a' * 64,
                          'attempts': 3, 'successes': 1}}
        with self.assertRaises(ValueError):
            emergence.validate_mechanism(row)

    def test_catalog_mechanism_with_assign_claim_validates(self):
        spec = spec_with([{'op': 'assign_claim'}],
                         conditions=[{'field': 'cash', 'op': '>=',
                                      'value': 0}])
        row = {'id': 'assign_attempt', 'spec': spec,
               'source': {'innovation': '1:X', 'sha256': 'a' * 64,
                          'attempts': 3, 'successes': 1}}
        self.assertIs(emergence.validate_mechanism(row), row)


class TransferTests(VocabTestCase):
    def test_transfer_resource_moves_units_not_cents(self):
        w = self.make_world()
        oid = e.make(w, '01', 'equipment', 'fixture', 3, 100)
        money_before = dict(w['money'])
        ef = {'op': 'transfer_resource', 'kind': 'equipment', 'units': 2}
        moved = cr.effect(w, self.rec('01'), {}, {}, e, '01', '02', ef)
        self.assertEqual(moved, 2)
        self.assertEqual(w['objects'][oid]['units'], 1)
        self.assertEqual(w['actors']['02']['inventory'][oid], 2)
        self.assertEqual(w['money'], money_before)

    def test_transfer_resource_without_stock_is_zero(self):
        w = self.make_world()
        ef = {'op': 'transfer_resource', 'kind': 'equipment', 'units': 1}
        self.assertEqual(
            cr.effect(w, self.rec('01'), {}, {}, e, '01', '02', ef), 0)

    def test_transfer_time_spends_hours(self):
        w = self.make_world()
        w['actors']['01']['hours'] = 10
        ef = {'op': 'transfer_time', 'hours': 4}
        self.assertEqual(
            cr.effect(w, self.rec('01'), {}, {}, e, '01', '02', ef), 4)
        self.assertEqual(w['actors']['01']['hours'], 6)
        self.assertEqual(
            cr.effect(w, self.rec('01'), {}, {}, e, '01', '02', ef), 4)
        self.assertEqual(w['actors']['01']['hours'], 2)
        self.assertEqual(
            cr.effect(w, self.rec('01'), {}, {}, e, '01', '02', ef), 0)
        self.assertEqual(w['actors']['01']['hours'], 2)


class DenominatedIssuanceTests(VocabTestCase):
    def test_credit_sale_labor_via_effect(self):
        w = self.make_world()
        e.make(w, '01', 'equipment', 'fixture', 1, 100)
        e.relation(w, '02', '01')['trust'] = .8
        ef = {'op': 'credit_sale', 'term': 2, 'denomination': 'labor',
              'subject': {'hours': 5}}
        self.assertEqual(
            cr.effect(w, self.rec('01'), {}, {}, e, '01', '02', ef), 1)
        row = w['contracts']['C1']
        self.assertEqual(row['denomination'], 'labor')
        self.assertEqual(row['due'], 3)
        money_before = dict(w['money'])
        w['actors']['02']['hours'] = 10
        w['period'] = 2
        contracts.settle(w, e)
        self.assertEqual(row['status'], 'paid')
        self.assertEqual(w['actors']['02']['hours'], 5)
        self.assertEqual(w['money'], money_before)

    def test_cash_loan_in_kind_via_effect(self):
        w = self.make_world()
        settle_oid = e.make(w, '02', 'equipment', 'fixture', 5, 10)
        w['actors']['02']['inventory'] = {settle_oid: 2}
        e.relation(w, '02', '01')['trust'] = .8
        ef = {'op': 'cash_loan', 'cents': 300, 'term': 1,
              'denomination': 'in_kind',
              'subject': {'object': settle_oid, 'units': 2}}
        self.assertEqual(
            cr.effect(w, self.rec('01'), {}, {}, e, '01', '02', ef), 1)
        row = w['contracts']['C1']
        self.assertEqual(row['denomination'], 'in_kind')
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(row['status'], 'paid')
        self.assertEqual(w['actors']['02']['inventory'][settle_oid], 0)
        self.assertEqual(w['actors']['01']['inventory'][settle_oid], 2)

    def test_denominated_effect_without_substrate_is_noop(self):
        w = self.make_world(base=False)
        e.make(w, '01', 'equipment', 'fixture', 1, 100)
        e.relation(w, '02', '01')['trust'] = .8
        ef = {'op': 'credit_sale', 'term': 1, 'denomination': 'labor',
              'subject': {'hours': 5}}
        self.assertEqual(
            cr.effect(w, self.rec('01'), {}, {}, e, '01', '02', ef), 0)
        self.assertNotIn('contracts', w)


class AssignmentTests(VocabTestCase):
    def issue_claim(self, w):
        goods = e.make(w, '01', 'equipment', 'fixture', 1, 100)
        e.relation(w, '02', '01')['trust'] = .8
        self.assertTrue(contracts.issue(w, e, '01', '02', goods,
                                        'credit_sale', 2))
        return w['contracts']['C1']

    def test_assign_changes_creditor_and_settle_pays_assignee(self):
        w = self.make_world()
        row = self.issue_claim(w)
        self.assertTrue(contracts.assign(w, e, '01', '03', 'C1'))
        self.assertEqual(row['lender'], '03')
        obs = {r['id']: r for r in er.obligations(w)}
        self.assertEqual(obs['C1']['creditor'], '03')
        assignments = [x for x in er.exchanges(w)
                       if x['form'] == 'assignment']
        self.assertEqual(len(assignments), 1)
        self.assertEqual(assignments[0]['legs'], [
            {'from': '01', 'to': '03',
             'item': {'type': 'obligation', 'obligation': 'C1'}}])
        self.assertEqual(er.check_all_refs(w), [])
        before = e.amount(w, '03')
        w['period'] = 2
        contracts.settle(w, e)
        self.assertEqual(row['status'], 'paid')
        self.assertEqual(e.amount(w, '03'), before + 100)

    def test_assign_rejections(self):
        w = self.make_world()
        row = self.issue_claim(w)
        self.assertFalse(contracts.assign(w, e, '02', '03', 'C1'))
        self.assertFalse(contracts.assign(w, e, '01', '02', 'C1'))
        self.assertFalse(contracts.assign(w, e, '01', '01', 'C1'))
        self.assertFalse(contracts.assign(w, e, '01', '03', 'C99'))
        self.assertEqual(row['lender'], '01')
        w['period'] = 2
        contracts.settle(w, e)
        self.assertFalse(contracts.assign(w, e, '01', '03', 'C1'))

    def test_assign_claim_effect(self):
        w = self.make_world()
        self.issue_claim(w)
        ef = {'op': 'assign_claim'}
        self.assertEqual(
            cr.effect(w, self.rec('01'), {}, {}, e, '01', '03', ef), 1)
        self.assertEqual(w['contracts']['C1']['lender'], '03')
        self.assertEqual(
            cr.effect(w, self.rec('01'), {}, {}, e, '01', '03', ef), 0)


class PoolTests(VocabTestCase):
    def test_currency_pool_round_trip_and_audit(self):
        w = self.make_world()
        state = {}
        rec = self.rec('01')
        before = e.amount(w, '01')
        ef = {'op': 'pool_contribute',
              'item': {'type': 'currency', 'cents': 50}}
        self.assertEqual(cr.effect(w, rec, state, {}, e, '01', None, ef),
                         50)
        self.assertEqual(e.amount(w, '01'), before - 50)
        self.assertEqual(w['money']['pool:n7:test'], 50)
        ef = {'op': 'pool_distribute',
              'item': {'type': 'currency', 'cents': 20}}
        self.assertEqual(cr.effect(w, rec, state, {}, e, '02', None, ef),
                         20)
        self.assertEqual(state['pool']['currency'], 30)
        e.audit(w)

    def test_time_pool_is_a_time_bank(self):
        w = self.make_world()
        state = {}
        rec = self.rec('01')
        w['actors']['01']['hours'] = 10
        w['actors']['02']['hours'] = 0
        ef = {'op': 'pool_contribute', 'item': {'type': 'time', 'hours': 4}}
        self.assertEqual(cr.effect(w, rec, state, {}, e, '01', None, ef),
                         4)
        self.assertEqual(w['actors']['01']['hours'], 6)
        ef = {'op': 'pool_distribute', 'item': {'type': 'time', 'hours': 3}}
        self.assertEqual(cr.effect(w, rec, state, {}, e, '02', None, ef),
                         3)
        self.assertEqual(w['actors']['02']['hours'], 3)
        self.assertEqual(state['pool']['time'], 1)

    def test_object_pool_round_trip(self):
        w = self.make_world()
        state = {}
        rec = self.rec('01')
        oid = e.make(w, '01', 'equipment', 'fixture', 3, 100)
        ef = {'op': 'pool_contribute',
              'item': {'type': 'object', 'kind': 'equipment', 'units': 2}}
        self.assertEqual(cr.effect(w, rec, state, {}, e, '01', None, ef),
                         2)
        self.assertEqual(w['objects'][oid]['units'], 1)
        ef = {'op': 'pool_distribute',
              'item': {'type': 'object', 'kind': 'equipment', 'units': 1}}
        self.assertEqual(cr.effect(w, rec, state, {}, e, '02', None, ef),
                         1)
        pool_oid = cr._pool_object(w, rec, 'equipment')
        self.assertEqual(w['objects'][pool_oid]['units'], 1)
        self.assertEqual(w['actors']['02']['inventory'][pool_oid], 1)
        e.audit(w)

    def test_rotation_distribution(self):
        w = self.make_world()
        state = {'members': ['01', '02']}
        rec = self.rec('01')
        ef = {'op': 'pool_contribute',
              'item': {'type': 'currency', 'cents': 100}}
        cr.effect(w, rec, state, {}, e, '01', None, ef)
        ef = {'op': 'pool_distribute',
              'item': {'type': 'currency', 'cents': 30},
              'mode': 'rotation'}
        self.assertEqual(cr.effect(w, rec, state, {}, e, '02', None, ef),
                         0)
        self.assertEqual(cr.effect(w, rec, state, {}, e, '01', None, ef),
                         30)
        self.assertEqual(cr.effect(w, rec, state, {}, e, '01', None, ef),
                         0)
        self.assertEqual(cr.effect(w, rec, state, {}, e, '02', None, ef),
                         30)
        self.assertEqual(state['pool_turn'], 2)


class CompositionExperimentTests(VocabTestCase):
    """Acceptance: a credit-money-equivalent form, composed from rules.

    A (01) sells equipment to B (02) on deferred, labour-denominated
    credit; A then pays C (03) by assigning the claim on B; at the due
    period B settles in labour to C. The claim itself circulated as
    the means of payment. B holds no money at any point: the whole
    form stands without a medium (credit precedes money).
    """

    def test_credit_money_form_from_rules(self):
        w = self.make_world()
        e.make(w, '01', 'equipment', 'fixture', 1, 100)
        e.relation(w, '02', '01')['trust'] = .8
        e.relation(w, '03', '01')['trust'] = .8
        w['money']['02'] = 0
        money_before = dict(w['money'])
        cash = [{'field': 'cash', 'op': '>=', 'value': 0}]

        # Step 1: deferred, labour-denominated credit sale, A -> B.
        w['neighbors']['01'] = ['02']
        sale = spec_with([{'op': 'credit_sale', 'term': 2,
                           'denomination': 'labor',
                           'subject': {'hours': 6}}],
                          conditions=cash)
        cr.validate(sale)
        cr.run(w, None, self.rec('01', 'n7:comp-sale'), {}, e, sale)
        row = w['contracts']['C1']
        self.assertEqual(row['lender'], '01')
        self.assertEqual(row['borrower'], '02')
        self.assertEqual(row['denomination'], 'labor')
        self.assertEqual(row['due'], 3)

        # Step 2: A pays C with the claim itself (assignment).
        w['neighbors']['01'] = ['03']
        assign = spec_with([{'op': 'assign_claim'}], conditions=cash)
        cr.validate(assign)
        cr.run(w, None, self.rec('01', 'n7:comp-assign'), {}, e, assign)
        self.assertEqual(row['lender'], '03')
        obs = {r['id']: r for r in er.obligations(w)}
        self.assertEqual(obs['C1']['creditor'], '03')

        # Step 3: at the due period, B settles in labour to C.
        w['actors']['02']['hours'] = 10
        w['period'] = 2
        contracts.settle(w, e)
        self.assertEqual(row['status'], 'paid')
        self.assertEqual(w['actors']['02']['hours'], 4)
        self.assertEqual(w['money'], money_before)
        self.assertEqual(er.check_all_refs(w), [])

    def test_vocabulary_inert_without_substrate(self):
        w = self.make_world(base=False)
        e.make(w, '01', 'equipment', 'fixture', 1, 100)
        e.relation(w, '02', '01')['trust'] = .8
        w['neighbors']['01'] = ['02']
        sale = spec_with([{'op': 'credit_sale', 'term': 2,
                           'denomination': 'labor',
                           'subject': {'hours': 6}}],
                         conditions=[{'field': 'cash', 'op': '>=',
                                      'value': 0}])
        cr.validate(sale)
        money_before = dict(w['money'])
        cr.run(w, None, self.rec('01', 'n7:off'), {}, e, sale)
        self.assertNotIn('contracts', w)
        self.assertEqual(w['money'], money_before)


if __name__ == '__main__':
    unittest.main()
