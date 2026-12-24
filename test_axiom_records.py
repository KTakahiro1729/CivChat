"""C-0 axiom additional records (axiom_record_version=1) tests.

Design: CivChat_公理検査_C-0_追加記録の設計_2026-12-24.md sections
3-6 and the B05 yearly snapshot (B-3 report section 3.4). The layer
is observation only: the last test class pins that enabling it does
not change the trajectory of a small world.
"""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'tools'))

import axiom_records
import contracts
import econ_base
import engine
import n9a_axes
import stances


def world():
    w = {'period': 0, 'phase': 'ready', 'actors': {}, 'objects': {},
         'money': {}, 'ties': {}, 'event_seq': 0, 'event_counts': {},
         'annual_counts': {}, 'events': [],
         'config': {'log_mode': 'full'}}
    axiom_records.configure(w, True)
    return w


class ChoiceAggregates(unittest.TestCase):
    def test_pairs_presented_and_regret(self):
        w = world()
        axiom_records.record_choice(w, 'a', 'purchase', [
            {'key': 'equipment', 'feasible': True, 'evaluation': 10,
             'price_cents': 100},
            {'key': 'publication', 'feasible': True, 'evaluation': 50,
             'price_cents': 80},
            {'key': 'club_material', 'feasible': False,
             'evaluation': -5, 'price_cents': 10,
             'infeasible_category': 'unaffordable'},
        ], 'equipment')
        state = w['axiom_records']
        self.assertEqual(
            state['choice_pairs']['a|purchase|equipment|publication'],
            [1, 0, 0])
        presented = state['choice_presented'][
            'a|purchase|equipment|publication']
        self.assertEqual(presented, [1, 1, 0, 0, 0])
        # regret = best feasible evaluation (50) - chosen (10)
        self.assertEqual(state['choice_regret']['a|purchase'],
                         [1, 0, 40, 40, 1])
        self.assertEqual(state['choice_rules']['purchase'],
                         'uniform_random')

    def test_no_choice_deferred_only_counts_feasible(self):
        w = world()
        axiom_records.record_choice(w, 'a', 'life_goal', [
            {'key': 'security', 'feasible': True, 'evaluation': 1},
            {'key': 'rest', 'feasible': True, 'evaluation': 2},
        ], None, none_category='deferred')
        state = w['axiom_records']
        self.assertEqual(
            state['choice_none']['a|life_goal|deferred|rest,security'],
            1)
        presented = state['choice_presented'][
            'a|life_goal|rest|security']
        self.assertEqual(presented, [1, 0, 0, 0, 1])

    def test_activity_aggregation_per_period(self):
        w = world()
        w['phase'] = 'running'
        axiom_records.record_activity_attempt(
            w, 'a', 'work', True, True, 0.9, 10)
        axiom_records.record_activity_attempt(
            w, 'a', 'learn', False, True, 0.5, 10)
        axiom_records.record_activity_attempt(
            w, 'a', 'trade', False, False, 0.5, 10, 'unaffordable')
        axiom_records.flush_activity(w)
        state = w['axiom_records']
        self.assertIn('a|activity|work|learn', state['choice_pairs'])
        self.assertEqual(state['choice_regret']['a|activity'][0], 1)
        self.assertEqual(state['pending_activity'], {})

    def test_disabled_records_nothing(self):
        w = {'period': 0, 'phase': 'ready'}
        axiom_records.record_choice(w, 'a', 'purchase', [
            {'key': 'x', 'feasible': True, 'evaluation': 1},
            {'key': 'y', 'feasible': True, 'evaluation': 2}], 'x')
        self.assertNotIn('axiom_records', w)


class ContractOffers(unittest.TestCase):
    def make_world(self):
        w = world()
        w['actors'] = {
            'a': {'alive': True, 'location': 's', 'known_objects': []},
            'b': {'alive': True, 'location': 's', 'known_objects': []},
        }
        w['objects'] = {'O1': {'id': 'O1', 'kind': 'equipment',
                               'owner': 'a', 'units': 2, 'price': 500}}
        w['ties'] = {'b:a': {'trust': 0.9}}
        w['money'] = {'a': 10000, 'b': 0}
        return w

    def test_accepted_and_infeasible_offers(self):
        w = self.make_world()
        self.assertTrue(contracts.issue(
            w, engine, 'a', 'b', 'O1', 'credit_sale', term=4))
        self.assertFalse(contracts.issue(
            w, engine, 'a', 'b', 'O1', 'credit_sale', term=4))
        offers = w['axiom_records']['contract_offers']
        self.assertEqual(offers['credit_sale|4|accepted'], [1, 500])
        self.assertEqual(
            offers['credit_sale|4|infeasible_other'], [1, 0])
        by_actor = w['axiom_records']['contract_offers_by_actor']
        self.assertEqual(
            by_actor['a|lender|credit_sale|4|accepted'], [1, 500])
        self.assertEqual(
            by_actor['b|borrower|credit_sale|4|accepted'], [1, 500])

    def test_cash_loan_offer(self):
        w = self.make_world()
        self.assertTrue(contracts.cash_loan(
            w, engine, 'a', 'b', 300, term=2))
        offers = w['axiom_records']['contract_offers']
        self.assertEqual(offers['cash_loan|2|accepted'], [1, 300])


class HoldingChanges(unittest.TestCase):
    def test_replay_reproduces_final_holdings(self):
        w = world()
        w['actors'] = {
            'a': {'inventory': {}, 'known_objects': ['O1']},
            'b': {'inventory': {}, 'known_objects': []},
        }
        w['objects'] = {'O1': {'id': 'O1', 'kind': 'equipment',
                               'owner': 'a', 'units': 3, 'price': 100}}
        axiom_records.opening_holdings(w)
        self.assertTrue(econ_base.transfer_object(
            w, 'a', 'b', 'O1', 1, reason='sale'))
        self.assertTrue(econ_base.move_owner_stock(
            w, 'a', 'b', 'O1', 1, dest='borrowed_equipment'))
        self.assertEqual(econ_base.consume_holding(w, 'b', 'O1'),
                         'inventory')
        state = w['axiom_records']
        self.assertEqual(axiom_records.replay_holdings(state),
                         axiom_records.current_holdings(w))
        reasons = [row[6] for row in state['holding_change']]
        self.assertIn('borrow', reasons)
        self.assertIn('worn', reasons)

    def test_nothing_recorded_before_opening_on_cli_path(self):
        # Warmup grafting happens after configure(started=False) and
        # before the first begin(): its holding changes must not be
        # recorded, or replay would double-count against the opening
        # snapshot (CodeRabbit review on fork#100).
        w = world()
        axiom_records.configure(w, True, started=False)
        w['actors'] = {'a': {'inventory': {}, 'known_objects': ['O1']},
                       'b': {'inventory': {}, 'known_objects': []}}
        w['objects'] = {'O1': {'id': 'O1', 'kind': 'equipment',
                               'owner': 'a', 'units': 2, 'price': 100}}
        self.assertTrue(econ_base.transfer_object(
            w, 'a', 'b', 'O1', 1, reason='sale'))
        self.assertEqual(w['axiom_records']['holding_change'], [])
        axiom_records.opening_holdings(w)
        self.assertEqual(
            axiom_records.replay_holdings(w['axiom_records']),
            axiom_records.current_holdings(w))


class PreferenceSnapshots(unittest.TestCase):
    def test_year_boundary_snapshot(self):
        w = world()
        w['actors'] = {
            'a': {'preferences': {'work': 0.5, 'learn': 0.7},
                  'life': {'goal': 'curiosity'}},
            'b': {'preferences': {'work': 0.4, 'learn': 0.3}},
        }
        axiom_records.snapshot_preferences(w)
        axiom_records.snapshot_preferences(w)  # once per period
        state = w['axiom_records']
        self.assertEqual(state['preference_keys'], ['learn', 'work'])
        snapshot = state['preference_snapshots']['0']
        self.assertEqual(snapshot['a']['preferences'], [0.7, 0.5])
        self.assertEqual(snapshot['a']['goal'], 'curiosity')
        self.assertIsNone(snapshot['b']['goal'])
        w['period'] = 1
        axiom_records.snapshot_preferences(w)
        self.assertNotIn('1', state['preference_snapshots'])


class AdditionalObservations(unittest.TestCase):
    def test_counts(self):
        w = {'institutions': {}, 'contracts': {
            'C1': {'status': 'open'}, 'C2': {'status': 'paid'}}}
        stances.configure(w, True)
        w['institutions']['g1'] = {
            'status': 'active', 'account': 'g1:account',
            'stances': {'medium': {'versions': [
                {'action': 'adopt', 'version': 1, 'period': 1,
                 'scope': {},
                 'content': {'designations': [
                     {'object': 'O9', 'functions': ['settle'],
                      'dues_units': 2}]}}]}}}
        w['dissonance_version'] = 1
        w['dissonance'] = {'events': [
            {'status': 'open', 'resolution': None},
            {'status': 'closed', 'resolution': 'belief_change'},
            {'status': 'closed', 'resolution': 'death'}]}
        w['constraint_tools_version'] = 1
        w['constraint_tools'] = {
            'enforcements': [{'kind': 'automatic'},
                             {'kind': 'discretionary'}],
            'cases': [{}], 'handled_cases': ['x']}
        events = [
            {'kind': 'institution_dues_medium', 'object': 'O9',
             'units': 2},
            {'kind': 'payment', 'reason': '自主制度会費',
             'payee': 'g1:account'},
            {'kind': 'contract_issued'},
            {'kind': 'contract_paid', 'denomination': 'labor',
             'sector': 'food', 'output_added': 30},
            {'kind': 'contract_defaulted', 'denomination': 'labor'},
        ]
        out = n9a_axes.compute_additional_observations(w, events)
        self.assertEqual(out['dissonance']['total'], 3)
        self.assertEqual(out['dissonance']['open'], 1)
        self.assertEqual(
            out['dissonance']['closed_by_resolution']
            ['belief_change'], 1)
        self.assertEqual(out['dissonance']['closed_other_resolution'], 1)
        self.assertEqual(out['constraint_tools']['cases'], 1)
        self.assertEqual(
            out['premise_events']['by_type']['medium']
            ['current_stance_institutions'], 1)
        self.assertEqual(out['media_dues']['medium_payments'], 1)
        self.assertEqual(
            out['media_dues']
            ['cash_dues_to_dues_units_institutions_final']['count'], 1)
        self.assertEqual(
            out['labor_settlement']['output_added_by_sector'],
            {'food': 30})
        self.assertEqual(
            out['labor_settlement']['labor_without_sector']
            ['contract_defaulted'], 1)
        self.assertEqual(out['contracts']['open_in_final_world'], 1)
        self.assertEqual(
            out['contracts']['unsettled_issued_minus_terminal'], -1)


class TrajectoryInvariance(unittest.TestCase):
    def run_world(self, axiom_on):
        w = engine.init(40001, actors=60, log_mode='full')
        if axiom_on:
            axiom_records.configure(w, True)
        for _ in range(4):
            engine.step(w)
        return w

    def test_enabling_records_does_not_change_trajectory(self):
        plain = self.run_world(False)
        recorded = self.run_world(True)
        self.assertIn('axiom_records', recorded)
        self.assertTrue(recorded['axiom_records']['choice_pairs'])
        self.assertTrue(recorded['axiom_records']['holding_change'])
        self.assertIn('0', recorded['axiom_records']
                      ['preference_snapshots'])
        stripped = copy.deepcopy(recorded)
        stripped.pop('axiom_records')
        stripped.pop('axiom_record_version')
        for event in stripped.get('events', []):
            for field in ('source_layer', 'pool_units_before',
                          'pool_units_after'):
                event.pop(field, None)
        self.assertEqual(stripped, plain)


if __name__ == '__main__':
    unittest.main()
