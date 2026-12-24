"""Tests for the ledger diff detection (T2, plan section 1.9).

The detection must (a) stay silent on the current code base, whose
constants and expression numbers are all baselined, with values, in
the committed inventory, and (b) fire on a newly added constant and
on a changed value under an already-known name (F-09), which is the
acceptance shape of T2 (an intentionally added or changed premise
shows up as a diff).  Synthetic sources and temporary trees are used
for (b) so the real tree is never modified by the test.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE / "tools"))

import ledger_diff


class LedgerDiff(unittest.TestCase):
    def test_current_tree_has_no_uncovered_constants(self):
        self.assertEqual(ledger_diff.uncovered(), {})

    def test_new_constant_in_source_is_detected(self):
        source = "EXISTING_LIMIT = 3\nBRAND_NEW_ASSUMPTION = 0.25\n"
        found = ledger_diff.scan_source(source)
        self.assertIn("BRAND_NEW_ASSUMPTION", found)
        self.assertEqual(
            found["BRAND_NEW_ASSUMPTION"]["value"],
            {"type": "float", "value": "0.25"})

    def make_tree(self, source):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        (base / "module.py").write_text(source)
        inventory = base / "inventory.json"
        ledger_diff.write_inventory(base=base, inventory_path=inventory)
        return base, inventory

    def test_changed_constant_value_is_detected(self):
        # F-09: the name is already known; only the value moved.
        base, inventory = self.make_tree("LIMIT = 3\n")
        self.assertEqual(
            ledger_diff.uncovered(base=base, inventory_path=inventory), {})
        (base / "module.py").write_text("LIMIT = 99\n")
        diff = ledger_diff.uncovered(base=base, inventory_path=inventory)
        self.assertEqual(diff["module.py"]["LIMIT"]["reason"],
                         "value changed")
        self.assertEqual(diff["module.py"]["LIMIT"]["inventory_values"],
                         [{"type": "int", "value": 3}])

    def test_new_constant_in_tree_is_detected(self):
        base, inventory = self.make_tree("LIMIT = 3\n")
        (base / "module.py").write_text("LIMIT = 3\nNEW_LIMIT = 1\n")
        diff = ledger_diff.uncovered(base=base, inventory_path=inventory)
        self.assertEqual(diff["module.py"]["NEW_LIMIT"]["reason"], "new")

    def test_changed_expression_numbers_are_detected(self):
        # F-09, expression side: same target name, different numbers.
        base, inventory = self.make_tree(
            "def f(u):\n    base_accept = clamp(.35 + .45 * u)\n")
        self.assertEqual(
            ledger_diff.uncovered_expressions(
                base=base, inventory_path=inventory), {})
        (base / "module.py").write_text(
            "def f(u):\n    base_accept = clamp(.35 + .99 * u)\n")
        diff = ledger_diff.uncovered_expressions(
            base=base, inventory_path=inventory)
        self.assertEqual(diff["module.py"]["base_accept"]["reason"],
                         "value changed")
        self.assertEqual(
            diff["module.py"]["base_accept"]["inventory_numbers"],
            [[0.35, 0.45]])

    def test_value_types_stay_distinct(self):
        # 1, 1.0 and True are different premises in the inventory.
        values = [ledger_diff.scan_source(f"LIMIT = {src}\n")["LIMIT"]["value"]
                  for src in ("1", "1.0", "True", "'1'")]
        self.assertEqual(len({json.dumps(v, sort_keys=True)
                              for v in values}), 4)

    def test_non_literal_and_lowercase_are_ignored(self):
        source = "computed = build()\nDYNAMIC = compute_default()\nlower = 1\n"
        self.assertEqual(ledger_diff.scan_source(source), {})

    def test_fixed_enumeration_is_detected(self):
        source = "STAGES = ('alpha', 'beta', 'gamma')\n"
        self.assertIn("STAGES", ledger_diff.scan_source(source))

    def test_current_tree_has_no_uncovered_expressions(self):
        self.assertEqual(ledger_diff.uncovered_expressions(), {})

    def test_expression_numbers_are_detected(self):
        # Audit problem 2: numbers inside an expression in a function
        # body are premises too; the scan keys them by the assignment
        # target's name.
        source = ("def f(u):\n"
                  "    base_accept = clamp(.35 + .45 * u['trust'])\n"
                  "    return base_accept\n")
        found = ledger_diff.scan_expression_numbers(source)
        self.assertEqual(found['base_accept']['numbers'], [0.35, 0.45])
        # ...while the constant scan stays silent on them.
        self.assertEqual(ledger_diff.scan_source(source), {})

    def test_pure_literals_stay_with_the_constant_scan(self):
        source = "LIMIT = 3\nscaled = LIMIT * 2\nplain = compute()\n"
        found = ledger_diff.scan_expression_numbers(source)
        self.assertNotIn('LIMIT', found)
        self.assertEqual(found['scaled']['numbers'], [2])
        self.assertNotIn('plain', found)


if __name__ == "__main__":
    unittest.main()
