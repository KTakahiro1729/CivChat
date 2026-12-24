"""New-review group 4, emergence/institutions pointers D-03..D-16.

D-03/D-04 are covered in physics/test_engine.py and physics/README.md;
D-06 in test_governance_evidence.py (merge evidence self/other).
"""
import unittest
from pathlib import Path

import diplomacy
import engine as e
import institution_links as links
import precedent as pr
from test_institution_links import make_world

ROOT = Path(__file__).parent


class PrecedentCategorical(unittest.TestCase):
    def test_precedent_at_current_value_contributes_nothing(self):
        # D-08: categorical fields follow the numeric rule.
        self.assertIsNone(pr._same_direction('mandate', 'X', 'Y', 'X'))
        self.assertIsNone(pr._same_direction('mandate', 'Y', 'X', 'X'))
        self.assertTrue(pr._same_direction('mandate', 'Y', 'Y', 'X'))
        self.assertFalse(pr._same_direction('mandate', 'Z', 'Y', 'X'))


class ScopeCondition(unittest.TestCase):
    def test_scope_clause_evaluates_against_kind(self):
        # D-15
        w, g = make_world()
        self.assertEqual(links.slot_choice(w, g, 'scope'), 'members')
        self.assertTrue(links.evaluate_condition(
            w, g, {'all': [{'slot': 'scope', 'equals': 'members'}]}))
        self.assertFalse(links.evaluate_condition(
            w, g, {'all': [{'slot': 'scope', 'equals': 'site'}]}))
        # equals=None and unknown scope kinds never validate/hold.
        self.assertFalse(links.evaluate_condition(
            w, g, {'all': [{'slot': 'scope', 'equals': None}]}))
        with self.assertRaises(ValueError):
            links.register_rule(
                w, 'a', {'all': [{'slot': 'scope', 'equals': 'everyone'}]},
                [{'op': 'grant_right', 'holder': '01', 'right': 'audit'}])
        # A scope override is visible to conditions too.
        links.execute_transition(w, 'a', [{'op': 'set_slot',
                                           'slot': 'scope',
                                           'kind': 'site'}])
        self.assertTrue(links.evaluate_condition(
            w, g, {'all': [{'slot': 'scope', 'equals': 'site'}]}))


class TransferAssetRecord(unittest.TestCase):
    def test_transfer_leaves_payment_record(self):
        # D-10
        w, g = make_world()
        w['config']['log_mode'] = 'full'
        w['money']['01'] = 500
        w['money']['02'] = 0
        before = len(w['events'])
        record = links.execute_transition(w, 'a', [
            {'op': 'transfer_asset', 'from': '01', 'to': '02',
             'amount': 200}])
        self.assertEqual(record['outcome'], 'applied')
        payments = [ev for ev in w['events'][before:]
                    if ev['kind'] == 'payment']
        self.assertEqual(len(payments), 1)
        self.assertEqual((payments[0]['payer'], payments[0]['payee'],
                          payments[0]['cents']), ('01', '02', 200))

    def test_background_side_leaves_background_flow(self):
        w, g = make_world()
        w['money'][e.BG] = 500
        w['money']['02'] = 0
        links.execute_transition(w, 'a', [
            {'op': 'transfer_asset', 'from': e.BG, 'to': '02',
             'amount': 200}])
        flows = w['background_flows'][str(w['period'] + 1)]
        self.assertEqual(
            flows['by_reason']['制度移行の資産移転']['out'], 200)


class DiplomacyFoodUnit(unittest.TestCase):
    def test_deliver_pays_unit_price(self):
        # D-14: buyer cash 250 buys at most 2 units at 100 cents.
        import political_history
        w = e.init(42, 44)
        e.begin(w)
        political_history.configure(w)
        diplomacy.configure(w)
        regions = list(political_history.GOVERNMENTS)
        seller, buyer = regions[0], regions[1]
        key = diplomacy.key(seller, buyer)
        w['diplomacy']['issues'][key]['treaty'] = dict(
            id='D1', buyer=buyer, seller=seller, quantity=10,
            until=w['period'] + 4, delivered=0, missed=0)
        w['markets'] = {r: dict(capacity=1000, household_spent=0,
                                price=1.0,
                                industries={'food': {'price': 1.0}})
                        for r in regions}
        rows = {r: {'food': dict(available=100, exports=0, imports=0)}
                for r in regions}
        buyer_account = political_history.GOVERNMENTS[buyer]
        seller_account = political_history.GOVERNMENTS[seller]
        w['money'][buyer_account] = 250
        w['money'][seller_account] = 0
        flows = diplomacy.deliver(w, e, rows, {key: 100}, 1.0)
        self.assertEqual(flows[0]['volume'], 2)
        self.assertEqual(w['money'][buyer_account], 50)
        self.assertEqual(w['money'][seller_account], 200)


class RelocationLeaveRecord(unittest.TestCase):
    def test_relocated_member_leaves_record(self):
        # D-07
        import institutions as inst
        w, g = make_world()
        w['config']['log_mode'] = 'full'
        g['members'] = ['01', '02']
        g['site'] = w['actors']['01']['location']
        w['actors']['02']['location'] = 'elsewhere'
        inst.run(w, e.pay, e.log, e.rng, e.live)
        self.assertNotIn('02', g['members'])
        leaves = [ev for ev in w['events']
                  if ev['kind'] == 'institution_leave'
                  and ev.get('actor') == '02']
        self.assertEqual(len(leaves), 1)
        self.assertEqual(leaves[0]['reason'], 'relocation')


class DocsMatchImplementation(unittest.TestCase):
    def test_catalog_default_wording(self):
        # D-11
        text = (ROOT / 'docs/cumulative-emergence.md').read_text()
        self.assertIn('empty\nmechanism catalog by default', text)
        self.assertNotIn('bundled default catalog contains five', text)

    def test_isolated_examples_carry_experimental(self):
        # D-12
        for name, flag in [('causal-opportunities.md',
                            '--causal-opportunities'),
                           ('opaque-dynamics.md', '--opaque-dynamics'),
                           ('conditional-history.md',
                            '--conditional-history')]:
            text = (ROOT / 'docs' / name).read_text()
            examples = [line for line in text.splitlines()
                        if 'run.py advance' in line and flag in line]
            self.assertTrue(examples, name)
            for line in examples:
                self.assertIn('--experimental', line, (name, line))

    def test_substrate_off_wording(self):
        # D-16
        import causal_rules
        self.assertIn('not unchanged', causal_rules.__doc__)
        self.assertIn('trial', causal_rules.__doc__)


if __name__ == '__main__':
    unittest.main()
