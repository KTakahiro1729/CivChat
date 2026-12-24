"""New review (110 findings) group 2: settlement and transfer
correctness, B-02 / B-08 / B-10 / B-11 / B-12.
"""
import pathlib
import subprocess
import sys
import unittest

import econ_records as er
import engine as e
import flag_declarations
import prices
import structural_evolution as se


class SettleAtPriceRounding(unittest.TestCase):
    """B-02: float truncation shaved a unit off the counter amount."""

    def test_rate_057_times_100_is_57(self):
        w = e.init(42, 44)
        w['social_dynamics_version'] = 1
        se.configure(w)
        prices.configure(w, True)
        e.begin(w)
        w['actors']['01']['inventory'] = {'grain': 100}
        w['actors']['02']['inventory'] = {'shell': 100}
        prices.record_price(w, 'world', 'grain', 'shell', 0.57)
        got = prices.settle_at_price(w, None, '01', '02', 'grain', 100,
                                     'world')
        self.assertEqual(got, 57)
        self.assertEqual(w['actors']['01']['inventory']['shell'], 57)


class NoSideEffectsInAssert(unittest.TestCase):
    """B-08: payments and transfers must run under python -O too."""

    def test_no_assert_wrapped_payments_in_run_path(self):
        root = pathlib.Path(__file__).parent
        for name in ('engine.py', 'future_resources.py', 'mining_lab.py',
                     'early_mining.py', 'governance.py'):
            src = (root / name).read_text()
            for marker in ('assert spend(', 'assert api.pay(',
                           'assert econ_base.'):
                self.assertNotIn(marker, src, f'{name}: {marker}')

    def test_audit_raises_under_dash_O(self):
        code = (
            "import engine as e\n"
            "w = e.init(42, 44)\n"
            "e.begin(w)\n"
            "w['money']['01'] += 1\n"
            "try:\n"
            "    e.audit(w)\n"
            "except AssertionError:\n"
            "    print('raised')\n"
            "else:\n"
            "    print('silent')\n")
        out = subprocess.run([sys.executable, '-O', '-c', code],
                             capture_output=True, text=True,
                             cwd=str(pathlib.Path(__file__).parent))
        self.assertEqual(out.stdout.strip(), 'raised', out.stderr)


class FlagHelpStatesLayerOnly(unittest.TestCase):
    """B-10: --prices still enables a layer only, and the help must
    say so. --media is wired into dues collection when the
    designation states dues_units, and its help must say that
    instead (2026-12-22 decision)."""

    def test_help_says_no_run_path_settlement(self):
        helps = {f.dest: f.help for f in flag_declarations.FLAGS}
        self.assertIn('dues_units', helps['media'])
        self.assertIn('media.settle', helps['media'])
        self.assertIn('no run-path settlement', helps['prices'])


class MiningLabEligibilityBeforeSpend(unittest.TestCase):
    """B-11: the workflow/inspection period-49 condition is decided
    before spend(), so a failed condition cannot leave a paid,
    unrecorded attempt."""

    def test_condition_precedes_spend_in_upgrade_loop(self):
        src = (pathlib.Path(__file__).parent / 'mining_lab.py').read_text()
        loop = src[src.index("for node in axes:"):]
        cond = loop.index("axis in ('workflow','inspection')")
        spend = loop.index("spend(cost*(1+tech[axis]),'prototype')")
        self.assertLess(cond, spend)


class TimeLegHasNoDestination(unittest.TestCase):
    """B-12: time is spent, not received; only a time leg may carry
    'to': None, and other legs still need two parties."""

    def _record(self, legs):
        return {'version': er.VERSION, 'id': 'X1', 'period': 1,
                'form': 'settlement', 'legs': legs, 'obligation': None,
                'refs': []}

    def test_time_leg_to_none_validates(self):
        rec = self._record([er.leg('02', None,
                                   {'type': 'time', 'hours': 5})])
        self.assertIs(er.validate_exchange(rec), rec)

    def test_currency_leg_to_none_rejected(self):
        rec = self._record([er.leg('02', None, er.currency_item(100))])
        with self.assertRaises(ValueError):
            er.validate_exchange(rec)


if __name__ == '__main__':
    unittest.main()
