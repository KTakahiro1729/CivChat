"""Derivation guards for flag_declarations (unification, proposal B).

The point of the declaration table is that the hand-written lists it
replaced can no longer drift silently: membership in the isolated
(--experimental) list and in all_on is declared per flag, and the
order tables must match those declarations exactly.
"""
import argparse
import unittest
from types import SimpleNamespace

import flag_declarations as fd


class DeclarationTest(unittest.TestCase):
    def test_dests_and_options_unique(self):
        self.assertEqual(len(fd.FLAGS), len(fd.BY_DEST))
        self.assertEqual(len(fd.FLAGS), len(fd.BY_OPTION))

    def test_every_flag_declares_species_and_membership(self):
        for f in fd.FLAGS:
            # 'i' alone: a flag whose species the owning unit has
            # finally classified as (i) experimental variable
            # (first case: --supply-principle, Q7, 2026-12-20; the
            # Q6 law-identification flags follow the same shape).
            self.assertIn(f.species, ('i', 'i/ii', 'iii', 'iv'), f.dest)
            self.assertIsInstance(f.isolated, bool, f.dest)
            self.assertTrue(f.all_on is None or isinstance(f.all_on, tuple),
                            f.dest)

    def test_isolated_order_matches_declarations(self):
        declared = {f.dest for f in fd.FLAGS if f.isolated}
        self.assertEqual(declared, set(fd.ISOLATED_ORDER))
        self.assertEqual(len(declared), len(fd.ISOLATED_ORDER))

    def test_all_on_order_matches_declarations(self):
        declared = {f.dest for f in fd.FLAGS if f.all_on is not None}
        self.assertEqual(declared, set(fd.ALL_ON_ORDER))
        self.assertEqual(len(declared), len(fd.ALL_ON_ORDER))

    def test_year_zero_order_matches_declarations(self):
        declared = {f.dest for f in fd.FLAGS if f.year_zero_only}
        self.assertEqual(declared, set(fd.YEAR_ZERO_ORDER))
        self.assertEqual(len(declared), len(fd.YEAR_ZERO_ORDER))

    def test_year_zero_names_uses_declaration(self):
        ns = SimpleNamespace(**{f.dest: (False if f.action == 'store_true'
                                         else None) for f in fd.FLAGS})
        self.assertEqual(fd.year_zero_names(ns), [])
        ns.separation_window = ('a', 'b', '2', '4')
        self.assertEqual(fd.year_zero_names(ns), ['--separation-window'])
        ns.learning = True
        self.assertEqual(fd.year_zero_names(ns),
                         ['--learning', '--separation-window'])

    def test_year_zero_value_counts_follow_argparse_shape(self):
        counts = fd.year_zero_value_counts()
        self.assertEqual(counts['--separation-window'], 4)
        self.assertEqual(counts['--history-archive-capacity'], 1)
        self.assertEqual(counts['--learning'], 0)
        self.assertEqual(set(counts), set(fd.year_zero_options()))

    def test_isolated_names_uses_declaration(self):
        ns = SimpleNamespace(**{f.dest: (False if f.action == 'store_true'
                                         else None) for f in fd.FLAGS})
        self.assertEqual(fd.isolated_names(ns), [])
        ns.learning = True
        self.assertEqual(fd.isolated_names(ns), ['--learning'])
        ns.mortality_law = 'ordinary'
        self.assertEqual(fd.isolated_names(ns),
                         ['--mortality-law', '--learning'])

    def test_dependency_violations_use_declared_requires(self):
        # U-29: the module dependencies are declared once, in this
        # table, and violations are derived from the declaration.
        import types
        values = {flag.dest: (True if flag.action == 'store_true'
                              else None)
                  for flag in fd.FLAGS}
        ns = types.SimpleNamespace(**values)
        self.assertEqual(fd.dependency_violations(ns), [])
        ns.stances = False
        self.assertEqual(fd.dependency_violations(ns),
                         [('--procedure-versions', '--stances')])
        ns.institution_slots = False
        self.assertIn(('--institution-links', '--institution-slots'),
                      fd.dependency_violations(ns))
        ns.procedure_versions = False
        ns.procedure_archive_capacity = 5
        self.assertIn(('--procedure-archive-capacity',
                       '--procedure-versions'),
                      fd.dependency_violations(ns))

    def test_advance_settings_gate_covers_every_flag_it_applies(self):
        # D-02/D-13 (new review 110, 2026-12-21): the settings block in
        # cli_commands/advance.py is entered only when its hand-written
        # gate condition names at least one of the flags it applies, and
        # the --out requirement gate uses the same list.  A flag applied
        # inside the block but absent from a gate is silently ignored
        # when specified alone.  Derive both sides from the source so a
        # future flag cannot drift out of the gates unnoticed.
        import pathlib, re
        src = pathlib.Path('cli_commands/advance.py').read_text()
        lines = src.splitlines()
        gates = [ln for ln in lines
                 if 'args.annual_review is not None or' in ln]
        self.assertEqual(len(gates), 2)
        gate_dests = [set(re.findall(r'args\.([a-z0-9_]+)', g))
                      for g in gates]
        start = lines.index(gates[1])
        body = []
        for ln in lines[start + 1:]:
            if ln.startswith('    if args.warmup'):
                break
            body.append(ln)
        body_dests = set(re.findall(r'args\.([a-z0-9_]+)',
                                    '\n'.join(body)))
        # Sub-parameters guarded by an explicit requires-check earlier
        # in run() (they raise instead of being ignored when their
        # parent flag is absent) are not part of the gate's job.
        guarded = set()
        for ln in lines[:lines.index(gates[0])]:
            if 'raise ValueError' in ln:
                guarded.update(re.findall(r'args\.([a-z0-9_]+)', ln))
        for dests in gate_dests:
            self.assertEqual(body_dests - dests - guarded, set())
        self.assertEqual(gate_dests[0] - {'prepare_only', 'out'},
                         gate_dests[1])

    def test_all_on_argv_covers_declared_flags(self):
        configs = dict(fd.derive_baseline_configs())
        argv = configs['all_on']
        for dest in fd.ALL_ON_ORDER:
            flag = fd.BY_DEST[dest]
            self.assertIn(flag.options[0], argv)
            for token in flag.all_on:
                self.assertIn(token, argv)
        self.assertIn('--experimental', argv)

    def test_baseline_configs_reference_declared_flags(self):
        configs = fd.derive_baseline_configs()
        names = [name for name, _ in configs]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(names[0], 'base')
        self.assertEqual(dict(configs)['base'], [])
        for _name, argv in configs:
            for token in argv:
                if token.startswith('--'):
                    self.assertIn(token, fd.BY_OPTION)

    def test_baseline_config_steps_match_argv(self):
        configs = dict(fd.derive_baseline_configs())
        for name, steps, needs_exp in fd.BASELINE_CONFIGS:
            if steps is None:
                continue
            argv = []
            for dest, value in steps:
                argv.append(fd.BY_DEST[dest].options[0])
                if isinstance(value, tuple):
                    argv.extend(value)
                elif value is not None:
                    argv.append(value)
            if needs_exp:
                argv.append('--experimental')
            self.assertEqual(configs[name], argv)

    def test_parser_matches_declarations(self):
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers()
        a = sub.add_parser('advance')
        fd.register_arguments(a)
        actions = {x.dest: x for x in a._actions
                   if not isinstance(x, argparse._HelpAction)}
        self.assertEqual(set(actions), set(fd.BY_DEST))
        for dest, action in actions.items():
            flag = fd.BY_DEST[dest]
            self.assertEqual(action.option_strings, list(flag.options))
            expected_default = flag.default if flag.has_default else (
                False if flag.action == 'store_true' else None)
            self.assertEqual(action.default, expected_default, dest)


if __name__ == '__main__':
    unittest.main()
