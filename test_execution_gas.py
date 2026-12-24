"""N13 (execution cost as in-world gas) tests.

Acceptance (plan section 1.7, unit N13): at influence zero the
conventional behaviour is reproduced exactly (no hours drawn, no
archive consumption); at raised influence, the running cost of
complex procedures is recorded as in-world resource consumption.
Metering counts only this period's actually performed basic
operations. The machine-side budget cap truncates metering without
stopping the world. Parameter changes leave an intervention trace.
Flag-off equality is checked via tools/flag_baseline (new
'execution_gas' configuration).
"""
import random
import unittest

import engine as e
import execution_gas as gas
import institutions as inst
import quasi_parameters
import structural_evolution as se


def fake_rng(w, key):
    return random.Random(f"{w['seed']}:{key}")


class FakeLog:
    def __call__(self, w, kind, **kw):
        return {'id': 1, 'period': w['period'] + 1, 'kind': kind}


class Api:
    def live(self, actor):
        return actor.get('alive', True)

    def log(self, *args, **kwargs):
        pass


def make_world(influence=0.0, op_cap=None):
    w = e.init(42, 44)
    w['social_dynamics_version'] = 1
    se.configure(w)
    gas.configure(w, True, influence, op_cap)
    e.begin(w)
    inst.found(w, '01', 'a', dict(op='organize', kind='mutual_aid',
                                  dues_cents=10), e.log)
    g = w['institutions']['a']
    g['members'] = ['01', '02']
    for actor in ('01', '02'):
        w['actors'][actor]['hours'] = 10
    w['period'] = 20
    period = w['period'] + 1
    g['motions'] = [
        {'period': period, 'field': 'dues', 'actor': '01',
         'status': 'pending'},
        {'period': period, 'field': 'dues', 'actor': '02',
         'status': 'pending'},
        {'period': period - 1, 'field': 'dues', 'actor': '01',
         'status': 'passed'}]
    return w, g


class Metering(unittest.TestCase):
    def test_counts_only_current_period_operations(self):
        w, _g = make_world()
        out = gas.meter_period(w, fake_rng, FakeLog(), Api())
        row = out['meters'][0]
        self.assertEqual(row['counts']['motion'], 2)
        self.assertEqual(row['operations'], 2)

    def test_zero_influence_charges_nothing(self):
        w, _g = make_world(influence=0.0)
        gas.meter_period(w, fake_rng, FakeLog(), Api())
        self.assertEqual(w['actors']['01']['hours'], 10)
        self.assertEqual(w['actors']['02']['hours'], 10)
        budget = w['execution_gas']['budgets']['a']
        self.assertEqual(budget['time_spent'], 0.0)
        self.assertEqual(budget['archive_used'], 0)

    def test_raised_influence_consumes_time(self):
        w, _g = make_world(influence=1.0)
        out = gas.meter_period(w, fake_rng, FakeLog(), Api())
        row = out['meters'][0]
        self.assertEqual(row['gas'], 2.0)
        self.assertEqual(row['charged_hours'], 2)
        # The charge is recorded as a deficit at metering time; the
        # draw itself happens once, at the next begin (a draw here
        # would be erased by the begin hours reset). One field, one
        # reading: no 'carried_hours' duplicate next to it.
        self.assertNotIn('carried_hours', row)
        total = w['actors']['01']['hours'] + w['actors']['02']['hours']
        self.assertEqual(total, 20)
        self.assertEqual(w['execution_gas']['deficits'], {'a': 2})
        budget = w['execution_gas']['budgets']['a']
        # U-46: levy and payment are separate readings. The levy
        # (time_charged) is recorded at metering time; time_spent
        # is what begin() actually drew, so it is still zero here.
        self.assertEqual(budget['time_charged'], 2.0)
        self.assertEqual(budget['time_spent'], 0.0)

    def test_op_cap_truncates_metering_not_the_world(self):
        w, _g = make_world(influence=1.0, op_cap=1)
        out = gas.meter_period(w, fake_rng, FakeLog(), Api())
        row = out['meters'][0]
        self.assertTrue(row['budget_exceeded'])
        self.assertEqual(row['operations'], 1)


class PersistenceAcrossBegin(unittest.TestCase):
    """N13 fix (external audit round 2, finding 1): a season-end
    draw would be erased by the next begin's hours reset, so the
    charge is recorded as a deficit and applied by
    execution_gas.begin after the reset. Category-A lever check
    (plan section 3.6): at positive influence the charge bites
    across the boundary; at influence zero nothing is recorded
    and begin is inert."""

    def test_charge_bites_at_next_begin(self):
        w, _g = make_world(influence=1.0)
        out = gas.meter_period(w, fake_rng, FakeLog(), Api())
        self.assertEqual(out['meters'][0]['charged_hours'], 2)
        # No draw at metering time: hours are untouched until the
        # boundary draw.
        self.assertEqual(w['actors']['01']['hours'], 10)
        self.assertEqual(w['actors']['02']['hours'], 10)
        self.assertEqual(w['execution_gas']['deficits'], {'a': 2})
        # The begin boundary: hours are reset (as engine.begin
        # does), then the deficit is drawn again, before any
        # behaviour reads them.
        for actor in ('01', '02'):
            w['actors'][actor]['hours'] = 900
        applied = gas.begin(w)
        self.assertEqual(applied['deficits_applied'], {'a': 2})
        self.assertEqual(w['actors']['01']['hours'], 899)
        self.assertEqual(w['actors']['02']['hours'], 899)
        self.assertEqual(w['execution_gas']['deficits'], {})
        # U-46: the payment is persisted in the world (budget
        # time_spent and the applied_log), not only returned.
        budget = w['execution_gas']['budgets']['a']
        self.assertEqual(budget['time_spent'], 2.0)
        self.assertEqual(budget['time_charged'], 2.0)
        log_entries = w['execution_gas']['applied_log']
        self.assertEqual(len(log_entries), 1)
        self.assertEqual(log_entries[0]['institution'], 'a')
        self.assertEqual(log_entries[0]['hours'], 2)
        self.assertEqual(log_entries[0]['priority'],
                         gas.DEFICIT_PRIORITY)

    def test_uncovered_charge_carries_further(self):
        w, g = make_world(influence=1.0)
        period = w['period'] + 1
        g['motions'] = [{'period': period, 'field': 'dues',
                         'actor': '01', 'status': 'pending'}
                        for _ in range(2000)]
        gas.meter_period(w, fake_rng, FakeLog(), Api())
        self.assertEqual(w['execution_gas']['deficits'], {'a': 2000})
        for actor in ('01', '02'):
            w['actors'][actor]['hours'] = 900
        gas.begin(w)
        # 1800 hours are available at the boundary; 200 stay
        # outstanding and carry to later seasons.
        self.assertEqual(w['actors']['01']['hours'], 0)
        self.assertEqual(w['actors']['02']['hours'], 0)
        self.assertEqual(w['execution_gas']['deficits'], {'a': 200})

    def test_fraction_below_one_hour_carries_to_next_period(self):
        # External review 2026-12-20, finding 8: int(gas) truncated
        # the sub-hour fraction every period, so one operation at
        # influence 0.5 never charged anything. The fraction now
        # carries: period 1 charges 0 and holds 0.5, period 2
        # reaches a whole hour and charges 1.
        w, g = make_world(influence=0.5)
        period = w['period'] + 1
        g['motions'] = [{'period': period, 'field': 'dues',
                         'actor': '01', 'status': 'pending'}]
        out = gas.meter_period(w, fake_rng, FakeLog(), Api())
        self.assertEqual(out['meters'][0]['gas'], 0.5)
        self.assertEqual(out['meters'][0]['charged_hours'], 0)
        self.assertNotIn('deficits', w['execution_gas'])
        self.assertEqual(w['execution_gas']['fraction_carry'],
                         {'a': 0.5})
        w['period'] += 1
        period = w['period'] + 1
        g['motions'] = [{'period': period, 'field': 'dues',
                         'actor': '01', 'status': 'pending'}]
        out = gas.meter_period(w, fake_rng, FakeLog(), Api())
        self.assertEqual(out['meters'][0]['charged_hours'], 1)
        self.assertEqual(w['execution_gas']['deficits'], {'a': 1})
        self.assertEqual(w['execution_gas']['fraction_carry'],
                         {'a': 0.0})

    def test_zero_influence_records_no_deficit(self):
        w, _g = make_world(influence=0.0)
        gas.meter_period(w, fake_rng, FakeLog(), Api())
        self.assertNotIn('deficits', w['execution_gas'])
        for actor in ('01', '02'):
            w['actors'][actor]['hours'] = 900
        self.assertEqual(gas.begin(w), {})
        self.assertEqual(w['actors']['01']['hours'], 900)
        self.assertEqual(w['actors']['02']['hours'], 900)


class ParameterTrace(unittest.TestCase):
    def test_change_leaves_trace_and_registers_as_quasi_parameter(self):
        w, _g = make_world()
        gas.configure(w, True, 0.5)
        history = w['execution_gas']['param_history']
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]['before']['influence'], 0.0)
        self.assertEqual(history[0]['after']['influence'], 0.5)
        quasi_parameters.record(w)
        row = w['quasi_parameter_history'][str(w['period'] + 1)]
        self.assertEqual(row['execution_gas_influence'], 0.5)


def add_archive_ops(w, g, n_stance=1, n_transition=1):
    period = w['period'] + 1
    g.setdefault('stances', {})['s'] = {
        'versions': [{'period': period} for _ in range(n_stance)]}
    w['institution_links'] = {'executions': [
        {'institution': 'a', 'period': period}
        for _ in range(n_transition)]}
    return period


class ArchiveConsumption(unittest.TestCase):
    """U-47/U-48: archive consumption is proportional to
    influence and bounded by a capacity when one applies."""

    def test_archive_proportional_to_influence(self):
        w, g = make_world(influence=0.5)
        add_archive_ops(w, g, n_stance=2, n_transition=2)
        out = gas.meter_period(w, fake_rng, FakeLog(), Api())
        row = out['meters'][0]
        # (2 stance versions + 2 transitions) x 0.5, not the raw 4.
        self.assertEqual(row['archive_charged'], 2.0)
        budget = w['execution_gas']['budgets']['a']
        self.assertEqual(budget['archive_used'], 2.0)
        self.assertEqual(budget['archive_overflow'], 0.0)

    def test_archive_capacity_sheds_overflow(self):
        w, g = make_world(influence=1.0)
        add_archive_ops(w, g, n_stance=2, n_transition=1)
        gas.configure(w, True, 1.0, None, archive_capacity=2)
        out = gas.meter_period(w, fake_rng, FakeLog(), Api())
        row = out['meters'][0]
        self.assertEqual(row['archive_capacity'], 2)
        self.assertEqual(row['archive_charged'], 2.0)
        self.assertEqual(row['archive_overflow'], 1.0)
        budget = w['execution_gas']['budgets']['a']
        self.assertEqual(budget['archive_used'], 2.0)
        self.assertEqual(budget['archive_overflow'], 1.0)

    def test_world_history_capacity_applies_by_default(self):
        w, g = make_world(influence=1.0)
        add_archive_ops(w, g, n_stance=1, n_transition=1)
        w['history_archive_capacity'] = 1
        out = gas.meter_period(w, fake_rng, FakeLog(), Api())
        row = out['meters'][0]
        self.assertEqual(row['archive_charged'], 1.0)
        self.assertEqual(row['archive_overflow'], 1.0)


class OpCapConsistency(unittest.TestCase):
    """U-49: after an op_cap truncation every charged quantity in
    the row is computed from the same charged counts."""

    def test_charged_counts_sum_to_cap_and_drive_archive(self):
        w, g = make_world(influence=1.0, op_cap=2)
        add_archive_ops(w, g, n_stance=2, n_transition=0)
        # Performed: 2 motions + 2 stance versions = 4; cap 2.
        out = gas.meter_period(w, fake_rng, FakeLog(), Api())
        row = out['meters'][0]
        self.assertTrue(row['budget_exceeded'])
        self.assertEqual(sum(row['counts'].values()), 4)
        self.assertEqual(sum(row['charged_counts'].values()), 2)
        self.assertEqual(row['operations'], 2)
        self.assertEqual(row['gas'], 2.0)
        # Archive follows the charged counts, not performed ones.
        self.assertEqual(row['archive_charged'],
                         float(row['charged_counts']['stance_version']))


class NonNegativeHours(unittest.TestCase):
    """U-50: a draw never drives a member's hours below zero."""

    def test_fractional_hours_are_not_drawn(self):
        w, _g = make_world(influence=1.0)
        gas.meter_period(w, fake_rng, FakeLog(), Api())
        self.assertEqual(w['execution_gas']['deficits'], {'a': 2})
        for actor in ('01', '02'):
            w['actors'][actor]['hours'] = 0.5
        applied = gas.begin(w)
        self.assertEqual(applied, {'deficits_applied': {}})
        self.assertEqual(w['actors']['01']['hours'], 0.5)
        self.assertEqual(w['actors']['02']['hours'], 0.5)
        self.assertEqual(w['execution_gas']['deficits'], {'a': 2})
        budget = w['execution_gas']['budgets']['a']
        self.assertEqual(budget['time_spent'], 0.0)


class CollectionPriority(unittest.TestCase):
    """U-51: the collection order is the declared priority --
    sorted institution id first -- and is recorded as such."""

    def test_sorted_institution_priority_is_recorded(self):
        w, g = make_world(influence=1.0)
        inst.found(w, '02', 'b', dict(op='organize', kind='mutual_aid',
                                      dues_cents=10), e.log)
        w['institutions']['b']['members'] = ['01']
        w['execution_gas']['deficits'] = {'b': 1, 'a': 1}
        w['actors']['01']['hours'] = 1
        applied = gas.begin(w)
        # The single available hour goes to 'a' (sorted first).
        self.assertEqual(applied['deficits_applied'], {'a': 1})
        self.assertEqual(w['execution_gas']['deficits'], {'b': 1})
        entry = w['execution_gas']['applied_log'][0]
        self.assertEqual(entry['institution'], 'a')
        self.assertEqual(entry['priority'], 'sorted_institution_then_sorted_member')


class IncrementalScan(unittest.TestCase):
    """U-52: metering counts only entries appended since the
    previous metering, and agrees with the full-scan reference."""

    def test_incremental_matches_full_scan(self):
        w, g = make_world(influence=0.0)
        gas.meter_period(w, fake_rng, FakeLog(), Api())
        # Append an old-period motion (must not be counted) and a
        # current-period one after advancing the period.
        w['period'] += 1
        period = w['period'] + 1
        g['motions'].append({'period': period - 2, 'field': 'dues',
                             'actor': '01', 'status': 'passed'})
        g['motions'].append({'period': period, 'field': 'dues',
                             'actor': '01', 'status': 'pending'})
        out = gas.meter_period(w, fake_rng, FakeLog(), Api())
        row = out['meters'][0]
        self.assertEqual(row['counts']['motion'], 1)
        self.assertEqual(row['counts'],
                         gas.count_operations(w, 'a', g, period))

    def test_shrunk_source_falls_back_to_full_scan(self):
        w, g = make_world(influence=0.0)
        gas.meter_period(w, fake_rng, FakeLog(), Api())
        period = w['period'] + 1
        g['motions'] = [{'period': period, 'field': 'dues',
                         'actor': '01', 'status': 'pending'}]
        out = gas.meter_period(w, fake_rng, FakeLog(), Api())
        self.assertEqual(out['meters'][0]['counts']['motion'], 1)


class SavedFormatMigration(unittest.TestCase):
    """Finding 13: a budget saved before the levy/payment split
    carries the levy in 'time_spent' and has no 'time_charged'.
    Reading it must restore the identity charged = spent +
    outstanding deficit + fraction carry, not restart the levy
    at zero."""

    def test_pre_split_budget_is_migrated_on_read(self):
        w, _g = make_world(influence=0.0)
        state = w['execution_gas']
        state['budgets']['a'] = {'time_spent': 5.5,
                                 'archive_used': 3.0}
        state['fraction_carry'] = {'a': 0.5}
        state['deficits'] = {'a': 2}
        gas.meter_period(w, fake_rng, FakeLog(), Api())
        budget = state['budgets']['a']
        self.assertEqual(budget['time_charged'], 5.5)
        # Whole hours levied 5.0 (= 5.5 - 0.5 fraction), of
        # which 2 are still outstanding: 3.0 was actually paid.
        self.assertEqual(budget['time_spent'], 3.0)
        self.assertEqual(
            budget['time_charged'],
            budget['time_spent'] + state['deficits']['a']
            + state['fraction_carry']['a'])

    def test_migration_runs_once_and_begin_keeps_identity(self):
        w, _g = make_world(influence=0.0)
        state = w['execution_gas']
        state['budgets']['a'] = {'time_spent': 5.5,
                                 'archive_used': 0.0}
        state['fraction_carry'] = {'a': 0.5}
        state['deficits'] = {'a': 2}
        for actor in ('01', '02'):
            w['actors'][actor]['hours'] = 900
        gas.begin(w)
        budget = state['budgets']['a']
        self.assertEqual(budget['time_charged'], 5.5)
        self.assertEqual(budget['time_spent'], 5.0)
        self.assertEqual(state['deficits'], {})
        # A second read does not migrate again.
        gas.begin(w)
        self.assertEqual(budget['time_charged'], 5.5)
        self.assertEqual(budget['time_spent'], 5.0)

    def test_split_format_budget_is_untouched(self):
        w, _g = make_world(influence=0.0)
        state = w['execution_gas']
        state['budgets']['a'] = {'time_charged': 4.0,
                                 'time_spent': 1.5,
                                 'archive_used': 0.0,
                                 'archive_overflow': 0.0}
        state['deficits'] = {'a': 2}
        gas.meter_period(w, fake_rng, FakeLog(), Api())
        budget = state['budgets']['a']
        self.assertEqual(budget['time_charged'], 4.0)
        self.assertEqual(budget['time_spent'], 1.5)


class ArchiveCapacityShrink(unittest.TestCase):
    """Finding 14: the capacity bounds recorded use, so
    shrinking it sheds the excess already recorded into
    archive_overflow instead of leaving use above the bound."""

    def test_configure_shrink_sheds_existing_use(self):
        w, g = make_world(influence=1.0)
        add_archive_ops(w, g, n_stance=2, n_transition=1)
        gas.configure(w, True, 1.0, None, archive_capacity=5)
        gas.meter_period(w, fake_rng, FakeLog(), Api())
        budget = w['execution_gas']['budgets']['a']
        self.assertEqual(budget['archive_used'], 3.0)
        gas.configure(w, True, 1.0, None, archive_capacity=2)
        self.assertEqual(budget['archive_used'], 2.0)
        self.assertEqual(budget['archive_overflow'], 1.0)

    def test_world_capacity_shrink_applies_at_next_metering(self):
        w, g = make_world(influence=1.0)
        add_archive_ops(w, g, n_stance=2, n_transition=1)
        gas.meter_period(w, fake_rng, FakeLog(), Api())
        budget = w['execution_gas']['budgets']['a']
        self.assertEqual(budget['archive_used'], 3.0)
        w['history_archive_capacity'] = 1
        gas.meter_period(w, fake_rng, FakeLog(), Api())
        self.assertEqual(budget['archive_used'], 1.0)
        self.assertEqual(budget['archive_overflow'], 2.0)


class BaselineConfigCausal(unittest.TestCase):
    """U-54: a baseline configuration exercises the causal
    mechanism at influence 1.0, not only the influence-0 meter."""

    def test_execution_gas_influence_config_exists(self):
        import flag_declarations as fd
        configs = dict(fd.derive_baseline_configs())
        argv = configs['execution_gas_influence']
        self.assertIn('--execution-gas', argv)
        idx = argv.index('--execution-gas-influence')
        self.assertEqual(argv[idx + 1], '1.0')


class FlagOff(unittest.TestCase):
    def test_inert(self):
        w = e.init(42, 44)
        self.assertEqual(gas.season_end(w, fake_rng, FakeLog(), Api()), {})
        self.assertNotIn('execution_gas', w)


if __name__ == '__main__':
    unittest.main()
