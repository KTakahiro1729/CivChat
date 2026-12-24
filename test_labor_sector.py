"""Labour settlement with a designated sector (design unit
"labour settlement's designated act", 2026-12-22).

subject {hours} keeps its meaning: the debtor's time is spent and
nothing lands on the recipient side. subject {hours, sector}
designates the act -- work in one of the five sectors -- and at
settlement, inside the settlement itself, the creditor's market
gains output in that sector, converted at the debtor's own income
rate (annual receipts over the annual hours budget). The
settlement event records the designated sector and the output
actually added; that pair is the reading under which an observer
may say labour service was provided. With no creditor market (the
background sector) a sector-designated settlement defaults and no
hours are spent, while a sectorless one still settles as before.
"""
import unittest

import causal_rules as cr
import contracts
import econ_base as eb
import econ_records as er
import engine as e
import sectors


def spec_with(effects):
    return {'schema': 2, 'rules': [{
        'id': 'r1', 'selector': 'origin', 'conditions': [],
        'effects': effects, 'outcome': {'effect': 0, 'minimum': 0.5}}]}


class LaborSectorTestCase(unittest.TestCase):
    def make_world(self):
        w = e.init(42, 44)
        e.begin(w)
        er.configure(w, True)
        eb.configure(w, True)
        return w

    def issue_labor(self, w, subject, term=1):
        e.relation(w, '02', '01')['trust'] = .8
        return contracts.cash_loan(
            w, e, '01', '02', 300, term, denomination='labor',
            subject=subject)

    def settle_events(self, w, cid='C1'):
        return [ev for ev in w['events']
                if ev.get('contract') == cid
                and ev['kind'] in ('contract_paid', 'contract_defaulted')]


class IssueValidationTests(LaborSectorTestCase):
    def test_sector_subject_issues(self):
        w = self.make_world()
        self.assertTrue(self.issue_labor(w, {'hours': 5, 'sector': 'food'}))
        self.assertEqual(w['contracts']['C1']['subject'],
                         {'hours': 5, 'sector': 'food'})

    def test_unknown_sector_refused_at_issue(self):
        w = self.make_world()
        with self.assertRaises(ValueError):
            self.issue_labor(w, {'hours': 5, 'sector': 'mining'})
        self.assertEqual(w.get('contracts', {}), {})

    def test_extra_subject_keys_refused(self):
        w = self.make_world()
        with self.assertRaises(ValueError):
            self.issue_labor(w, {'hours': 5, 'sector': 'food',
                                 'action': 'harvest'})

    def test_rule_vocabulary_validates_sector(self):
        for sector in sectors.SECTORS:
            ef = {'op': 'cash_loan', 'cents': 100, 'term': 3,
                  'denomination': 'labor',
                  'subject': {'hours': 2, 'sector': sector}}
            self.assertTrue(cr.validate(spec_with([ef])), ef)
        # Rules saved before the sector existed carry {hours} and
        # still validate unchanged: no migration is needed.
        ef = {'op': 'cash_loan', 'cents': 100, 'term': 3,
              'denomination': 'labor', 'subject': {'hours': 2}}
        self.assertTrue(cr.validate(spec_with([ef])))

    def test_rule_vocabulary_rejects_unknown_sector(self):
        ef = {'op': 'cash_loan', 'cents': 100, 'term': 3,
              'denomination': 'labor',
              'subject': {'hours': 2, 'sector': 'mining'}}
        with self.assertRaises(ValueError):
            cr.validate(spec_with([ef]))


class SettlementEffectTests(LaborSectorTestCase):
    def test_sector_settlement_adds_output_at_debtor_rate(self):
        w = self.make_world()
        self.assertTrue(self.issue_labor(w, {'hours': 90, 'sector': 'food'}))
        debtor = w['actors']['02']
        creditor = w['actors']['01']
        market = w['markets'][creditor['market']]
        row = market['industries']['food']
        output_before, market_before = row['output'], market['output']
        hours_before = debtor['hours']
        expected = round(90 * debtor['finances']['annual_receipts']
                         * 25 / 900)
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'paid')
        self.assertEqual(debtor['hours'], hours_before - 90)
        self.assertEqual(row['output'], output_before + expected)
        self.assertEqual(market['output'], market_before + expected)
        events = self.settle_events(w)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['sector'], 'food')
        self.assertEqual(events[0]['output_added'], expected)
        self.assertNotIn('cents', events[0])

    def test_sectorless_settlement_unchanged(self):
        w = self.make_world()
        self.assertTrue(self.issue_labor(w, {'hours': 5}))
        w['actors']['02']['hours'] = 10
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'paid')
        self.assertEqual(w['actors']['02']['hours'], 5)
        events = self.settle_events(w)
        self.assertNotIn('sector', events[0])
        self.assertNotIn('output_added', events[0])

    def test_sector_settlement_to_background_defaults(self):
        w = self.make_world()
        self.assertTrue(self.issue_labor(w, {'hours': 5, 'sector': 'food'}))
        w['actors']['01']['alive'] = False
        w['actors']['02']['hours'] = 10
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'defaulted')
        # No hours are spent on an act with nowhere to land.
        self.assertEqual(w['actors']['02']['hours'], 10)
        events = self.settle_events(w)
        self.assertEqual(events[0]['sector'], 'food')
        self.assertNotIn('output_added', events[0])

    def test_insufficient_hours_defaults_without_output(self):
        w = self.make_world()
        self.assertTrue(self.issue_labor(w, {'hours': 90, 'sector': 'food'}))
        creditor = w['actors']['01']
        row = w['markets'][creditor['market']]['industries']['food']
        output_before = row['output']
        w['actors']['02']['hours'] = 10
        w['period'] = 1
        contracts.settle(w, e)
        self.assertEqual(w['contracts']['C1']['status'], 'defaulted')
        self.assertEqual(row['output'], output_before)
        events = self.settle_events(w)
        self.assertEqual(events[0]['sector'], 'food')
        self.assertNotIn('output_added', events[0])


if __name__ == '__main__':
    unittest.main()
