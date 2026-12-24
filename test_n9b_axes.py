"""N9b axes 9-13 (tools/n9a_axes.py extension) tests.

Definitions: CivChat_N9b事前登録_2026-12-20.md section 2. Each axis
reads one institution-group layer from the final world; a world
without the layer reports None for that axis (the layer is absent),
not a zero-filled record. Axes 1-8 keep their N9a behaviour: the
last test class pins their output on a synthetic world.
"""
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'tools'))

import cognitive_interface as ci
import execution_gas
import institution_links
import institution_slots
import learning
import n9a_axes
import procedure_versions
import stances


def base_world():
    return {'period': 3, 'institutions': {}, 'actors': {},
            'money': {}}


def add_institution(w, rid, kind, **extra):
    g = {'kind': kind, 'members': [], 'account': f'{rid}:account'}
    g.update(extra)
    w['institutions'][rid] = g
    return g


class AbsentLayers(unittest.TestCase):
    def test_empty_world_reports_none_for_all_new_axes(self):
        axes = n9a_axes.compute_institution_axes(base_world())
        self.assertEqual(axes, {
            'slot_usage': None, 'link_transitions': None,
            'procedure_versions': None, 'execution_gas': None,
            'cognitive_trust': None})


class SlotUsage(unittest.TestCase):
    def make_world(self):
        w = base_world()
        institution_slots.configure(w, True)
        add_institution(w, 'a', 'mutual_aid')
        add_institution(w, 'b', 'practice_network', practice='care')
        return w

    def test_preset_institution_is_not_irregular(self):
        axis = n9a_axes.compute_institution_axes(
            self.make_world())['slot_usage']
        self.assertEqual(axis['institutions'], 2)
        self.assertEqual(axis['slot_choices']['membership'],
                         {'trust_or_solidarity': 1, 'trust': 1})
        self.assertEqual(axis['slot_choices']['scope'],
                         {'members': 2})

    def test_practice_parameter_makes_configuration_irregular(self):
        # describe() fills the practice parameter, so the filled
        # composition no longer equals any preset exactly.
        axis = n9a_axes.compute_institution_axes(
            self.make_world())['slot_usage']
        self.assertEqual(axis['irregular_count'], 1)
        self.assertEqual(axis['irregular_share'], 0.5)

    def test_relations_counted_by_kind(self):
        w = self.make_world()
        institution_slots.record_relation(w, 'a', 'b', 'recognizes')
        institution_slots.record_relation(w, 'a', 'b', 'priority')
        institution_slots.record_relation(w, 'b', 'a', 'recognizes')
        axis = n9a_axes.compute_institution_axes(w)['slot_usage']
        self.assertEqual(axis['relations_by_kind'],
                         {'recognizes': 2, 'priority': 1,
                          'exit_effect': 0})
        self.assertEqual(axis['relations_total'], 3)

    def test_slot_override_makes_configuration_irregular(self):
        w = self.make_world()
        institution_links.configure(w, True)
        institution_links.execute_transition(
            w, 'a', [{'op': 'set_slot', 'slot': 'enforcement',
                      'choice': 'none', 'params': {}}])
        axis = n9a_axes.compute_institution_axes(w)['slot_usage']
        self.assertEqual(axis['slot_choices']['enforcement'],
                         {'exclusion_after_arrears': 1, 'none': 1})
        self.assertEqual(axis['irregular_count'], 2)


class LinkTransitions(unittest.TestCase):
    def make_world(self):
        w = base_world()
        institution_slots.configure(w, True)
        institution_links.configure(w, True)
        add_institution(w, 'a', 'mutual_aid')
        w['actors'] = {'01': {'alive': True}, '02': {'alive': True}}
        w['money'] = {'01': 100, '02': 0}
        # transfer_asset goes through engine.pay, which records a
        # payment event; give the synthetic world the log fields an
        # engine world carries.
        w.update(event_seq=0, event_counts={}, annual_counts={},
                 events=[], config={'log_mode': 'full'})
        return w

    def test_absent_without_slots(self):
        w = base_world()
        # configure() now refuses to enable links without slots (the
        # entry point validates its precondition), but a world can
        # still carry links state without slots -- e.g. a loaded save --
        # and the axis must report absent for it. Build that state
        # directly, exactly as configure() would write it.
        w['institution_links_version'] = institution_links.VERSION
        w['institution_links'] = {
            'version': institution_links.VERSION, 'rules': [],
            'executions': [], 'rights': {}, 'duties': {},
            'slot_overrides': {}, 'lineage': [],
            'legitimacy': {kind: [] for kind in
                           institution_links.LEGITIMACY_KINDS},
            'seq': 0, 'inheritance_seen': []}
        self.assertIsNone(n9a_axes.compute_institution_axes(
            w)['link_transitions'])

    def test_counts(self):
        w = self.make_world()
        institution_links.register_rule(
            w, 'a', None,
            [{'op': 'grant_right', 'holder': '01', 'right': 'read'}])
        institution_links.execute_transition(w, 'a', [
            {'op': 'grant_right', 'holder': '01', 'right': 'read'},
            {'op': 'impose_duty', 'holder': '02', 'duty': 'keep'},
            {'op': 'transfer_asset', 'from': '01', 'to': '02',
             'amount': 30}])
        institution_links.record_lineage(w, '02', ['01'], 'inherit')
        institution_links.record_lineage(w, '03', ['01'], 'found')
        institution_links.record_legitimacy(w, 'a', 'social', 'vote')
        institution_links.record_legitimacy(w, 'a', 'social', 'vote2')
        axis = n9a_axes.compute_institution_axes(w)['link_transitions']
        self.assertEqual(axis['rules'], 1)
        self.assertEqual(axis['executions'], 1)
        self.assertEqual(axis['executions_by_operation'], {
            'set_slot': 0, 'transfer_asset': 1, 'grant_right': 1,
            'revoke_right': 0, 'impose_duty': 1, 'drop_duty': 0})
        self.assertEqual(axis['lineage_by_kind'], {
            'found': 1, 'split': 0, 'merge': 0, 'inherit': 1})
        self.assertEqual(axis['legitimacy_by_kind'], {
            'genealogical': 0, 'procedural': 0, 'social': 2})
        self.assertEqual(axis['rights_holders'], 1)
        self.assertEqual(axis['rights_total'], 1)
        self.assertEqual(axis['duties_holders'], 1)
        self.assertEqual(axis['duties_total'], 1)


def procedure_chain(*thresholds):
    return {'versions': [
        {'action': 'adopt', 'version': i + 1, 'period': 10 + i,
         'content': {'vote_threshold': t},
         'procedure': {'vote_threshold': 0.5}}
        for i, t in enumerate(thresholds)]}


class ProcedureVersionsAxis(unittest.TestCase):
    def make_world(self):
        w = base_world()
        stances.configure(w, True)
        procedure_versions.configure(w, True)
        return w

    def test_counts_and_multi_version(self):
        w = self.make_world()
        add_institution(w, 'a', 'mutual_aid',
                        stances={'procedure': procedure_chain(0.6, 0.7)})
        add_institution(w, 'b', 'mutual_aid',
                        stances={'procedure': procedure_chain(0.6)})
        add_institution(w, 'c', 'mutual_aid')
        axis = n9a_axes.compute_institution_axes(
            w)['procedure_versions']
        self.assertEqual(axis['institutions'], 3)
        self.assertEqual(axis['version_counts']['count'], 3)
        self.assertEqual(axis['version_counts']['max'], 2)
        self.assertEqual(axis['multi_version_institutions'], 1)

    def test_archive_losses_and_mirrors(self):
        w = self.make_world()
        add_institution(w, 'a', 'mutual_aid')
        w['procedure_versions']['archive_mirror'] = {'a': [1, 2],
                                                     'b': []}
        w['procedure_versions']['archive_losses'] = [
            {'institution': 'a', 'version': 3, 'period': 9,
             'kind': 'version.lost'}]
        axis = n9a_axes.compute_institution_axes(
            w)['procedure_versions']
        self.assertEqual(axis['archive_losses'], 1)
        self.assertEqual(axis['archive_mirror_institutions'], 1)


class ExecutionGasAxis(unittest.TestCase):
    def test_totals(self):
        w = base_world()
        execution_gas.configure(w, True, influence=0.5)
        state = w['execution_gas']
        state['meters'] = [
            {'institution': 'a', 'period': 4,
             'counts': {'motion': 2, 'stance_version': 1,
                        'enforcement': 0, 'transition': 3},
             'operations': 6, 'gas': 3.0, 'charged_hours': 3,
             'budget_exceeded': False},
            {'institution': 'a', 'period': 5,
             'counts': {'motion': 1, 'stance_version': 0,
                        'enforcement': 2, 'transition': 0},
             'operations': 3, 'gas': 1.5, 'charged_hours': 1,
             'budget_exceeded': True},
        ]
        state['budgets'] = {'a': {'time_spent': 4.5,
                                  'archive_used': 4}}
        axis = n9a_axes.compute_institution_axes(w)['execution_gas']
        self.assertEqual(axis['gas_by_operation'], {
            'motion': 1.5, 'stance_version': 0.5,
            'enforcement': 1.0, 'transition': 1.5})
        self.assertEqual(axis['gas_total'], 4.5)
        self.assertEqual(axis['charged_hours_total'], 4)
        self.assertEqual(axis['budget_exceeded_rows'], 1)
        self.assertEqual(axis['budgets_time_spent_total'], 4.5)
        self.assertEqual(axis['budgets_archive_used_total'], 4)
        self.assertEqual(axis['influence_final'], 0.5)
        # configure() with a changed influence records one entry.
        self.assertEqual(axis['param_history_count'], 1)


class CognitiveTrustAxis(unittest.TestCase):
    def make_world(self):
        w = base_world()
        stances.configure(w, True)
        learning.configure(w, True)
        ci.configure(w, True)
        return w

    def test_trust_distribution_and_applied(self):
        w = self.make_world()
        state = w['cognitive_interface']
        state['trust'] = {
            '01|a': {'success': 3.0, 'failure': 1.0, 'last_season': 3},
            '02|a': {'success': 0.0, 'failure': 2.0, 'last_season': 3},
            '03|a': {'success': 0.0, 'failure': 0.0, 'last_season': 3},
        }
        state['applied'] = [
            {'member': '01', 'institution': 'a', 'period': 4,
             'bias': 0.125},
            {'member': '02', 'institution': 'a', 'period': 4,
             'bias': -0.25},
        ]
        axis = n9a_axes.compute_institution_axes(w)['cognitive_trust']
        self.assertEqual(axis['trust_entries'], 3)
        self.assertEqual(axis['trust_mean']['median'], 0.0)
        self.assertEqual(axis['trust_positive'], 1)
        self.assertEqual(axis['trust_negative'], 1)
        self.assertEqual(axis['trust_zero'], 1)
        self.assertEqual(axis['applied_total'], 2)
        self.assertEqual(axis['applied_bias_abs_mean'], 0.1875)
        self.assertEqual(axis['applied_bias_nonzero_share'], 1.0)


class AxesOneToEightUnchanged(unittest.TestCase):
    def test_compute_axes_keeps_n9a_keys_and_values(self):
        import run as run_module
        w = base_world()
        add_institution(w, 'a', 'mutual_aid')
        original = run_module.load
        run_module.load = lambda root: (w, None)
        try:
            axes = n9a_axes.compute_axes(Path('/nonexistent-run'))
        finally:
            run_module.load = original
        for key in ('medium_concentration', 'settlement_time',
                    'record_dependence', 'institution_dependence',
                    'exchange_range', 'transfer_composition',
                    'issuance_concentration',
                    'institution_reversibility',
                    'slot_usage', 'link_transitions',
                    'procedure_versions', 'execution_gas',
                    'cognitive_trust'):
            self.assertIn(key, axes)
        self.assertIsNone(axes['medium_concentration'])
        # Review 78: no journal -> event-based axes are None, not
        # zero-filled records (this run directory does not exist).
        for key in ('settlement_time', 'institution_dependence',
                    'exchange_range', 'transfer_composition',
                    'issuance_concentration',
                    'institution_reversibility'):
            self.assertIsNone(axes[key], key)
        self.assertIsNone(axes['slot_usage'])



class SettlementCounting(unittest.TestCase):
    # New review F-03: settlements are counted once, by the
    # denomination actually settled in; a loan return is an
    # in-kind settlement and ends the obligation.
    def compute(self, rows):
        import event_journal
        import run as run_module
        w = base_world()
        original = run_module.load
        run_module.load = lambda root: (w, None)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'events.sqlite').write_bytes(b'fake')
                with mock.patch.object(
                        event_journal, 'iter_events',
                        return_value=iter(rows)):
                    return n9a_axes.compute_axes(root)
        finally:
            run_module.load = original

    def test_settlements_counted_once_by_denomination(self):
        rows = [
            {'id': 1, 'kind': 'contract_issued', 'period': 1,
             'contract': 'C1', 'category': 'loan', 'actor': 'a',
             'due': 3},
            {'id': 2, 'kind': 'contract_returned', 'period': 4,
             'contract': 'C1', 'category': 'loan',
             'denomination': 'in_kind'},
            {'id': 3, 'kind': 'contract_issued', 'period': 1,
             'contract': 'C2', 'category': 'credit_sale',
             'actor': 'a', 'due': 3},
            {'id': 4, 'kind': 'payment', 'period': 2, 'cents': 500,
             'reason': '後払い決済'},
            {'id': 5, 'kind': 'contract_paid', 'period': 2,
             'contract': 'C2', 'category': 'credit_sale',
             'denomination': 'currency', 'cents': 500},
            {'id': 6, 'kind': 'contract_issued', 'period': 1,
             'contract': 'C3', 'category': 'cash_loan',
             'actor': 'a', 'due': 3},
            {'id': 7, 'kind': 'payment', 'period': 1, 'cents': 700,
             'reason': '現金信用貸出'},
            {'id': 8, 'kind': 'payment', 'period': 2, 'cents': 700,
             'reason': '現金信用返済'},
            {'id': 9, 'kind': 'contract_paid', 'period': 2,
             'contract': 'C3', 'category': 'cash_loan',
             'denomination': 'currency', 'cents': 700},
            {'id': 10, 'kind': 'contract_issued', 'period': 1,
             'contract': 'C4', 'category': 'credit_sale',
             'actor': 'a', 'due': 3},
            {'id': 11, 'kind': 'contract_paid', 'period': 2,
             'contract': 'C4', 'category': 'credit_sale',
             'denomination': 'in_kind'},
            {'id': 12, 'kind': 'contract_issued', 'period': 1,
             'contract': 'C5', 'category': 'loan', 'actor': 'a',
             'due': 3},
            {'id': 13, 'kind': 'contract_damaged', 'period': 4,
             'contract': 'C5', 'category': 'loan',
             'denomination': 'in_kind'},
            {'id': 14, 'kind': 'contract_issued', 'period': 1,
             'contract': 'C6', 'category': 'cash_loan',
             'actor': 'a', 'due': 3},
        ]
        axes = self.compute(rows)
        medium = axes['medium_concentration']
        self.assertEqual(medium['settlement_events'], 4)
        self.assertEqual(medium['currency_count'], 2)
        self.assertEqual(medium['in_kind_count'], 2)
        self.assertEqual(medium['currency_cents'], 1200)
        self.assertEqual(medium['denomination_counts'],
                         {'in_kind': 2, 'currency': 2})
        timing = axes['settlement_time']
        self.assertEqual(timing['issued'], 6)
        self.assertEqual(timing['duration']['count'], 5)
        self.assertEqual(timing['unsettled_at_end'], 1)
        self.assertEqual(timing['settled_after_due'], 1)
        transfer = axes['transfer_composition']['counts']
        self.assertEqual(transfer['obligation_settlement'], 4)
        # Issuance payment + damaged loan; settlement payments
        # are not counted a second time.
        self.assertEqual(transfer['other'], 2)

    def test_old_journal_without_denomination_falls_back(self):
        rows = [
            {'id': 1, 'kind': 'contract_issued', 'period': 1,
             'contract': 'C1', 'category': 'loan', 'actor': 'a',
             'due': 3},
            {'id': 2, 'kind': 'contract_returned', 'period': 2,
             'contract': 'C1'},
            {'id': 3, 'kind': 'contract_issued', 'period': 1,
             'contract': 'C2', 'category': 'credit_sale',
             'actor': 'a', 'due': 3},
            {'id': 4, 'kind': 'payment', 'period': 2, 'cents': 500,
             'reason': '後払い決済'},
            {'id': 5, 'kind': 'contract_paid', 'period': 2,
             'contract': 'C2'},
        ]
        medium = self.compute(rows)['medium_concentration']
        self.assertEqual(medium['currency_count'], 1)
        self.assertEqual(medium['in_kind_count'], 1)
        self.assertEqual(medium['currency_cents'], 500)



class JournalReader(unittest.TestCase):
    # Reviews 77/78: the axes read through the common journal
    # reader, and a missing journal is not zero events.
    def test_missing_journal_raises_instead_of_yielding_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(n9a_axes.journal_available(Path(tmp)))
            with self.assertRaises(FileNotFoundError):
                list(n9a_axes._iter_events(Path(tmp), ('payment',)))

    def test_events_come_through_common_reader_in_journal_order(self):
        import event_journal
        rows = [{'id': 1, 'kind': 'payment'},
                {'id': 2, 'kind': 'sale'},
                {'id': 3, 'kind': 'payment'}]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'events.sqlite').write_bytes(b'fake')
            self.assertTrue(n9a_axes.journal_available(root))
            with mock.patch.object(
                    event_journal, 'iter_events',
                    return_value=iter(rows)) as reader:
                got = list(n9a_axes._iter_events(root, ('payment',)))
            reader.assert_called_once_with(root)
            self.assertEqual([e['id'] for e in got], [1, 3])

    def test_journal_gap_from_common_reader_propagates(self):
        import event_journal
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'events.sqlite').write_bytes(b'fake')
            with mock.patch.object(
                    event_journal, 'iter_events',
                    side_effect=ValueError('journal ancestry gap')):
                with self.assertRaises(ValueError):
                    list(n9a_axes._iter_events(root, ('payment',)))


if __name__ == '__main__':
    unittest.main()
