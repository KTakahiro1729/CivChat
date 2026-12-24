"""Invariant tests for the Full test gate tooling.

plan_shards.py generates the CI shard assignment from the test
modules on disk (it replaced the hand-written shard lists in the
workflow). These tests pin the invariants the gate relies on: every
discovered module is covered exactly once across the shards, the
plan is deterministic, each pinned heavyweight test case of
test_run_preparation sits alone in its shard, case enumeration sees
inherited and generated cases (F-08), skipped tests must be on the
allowlist (F-01), and a hung unit times out instead of holding the
shard (F-15).
"""

import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load_script(name):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / ".github" / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_planner():
    return load_script("plan_shards")


def module_of(unit, known_modules):
    if unit in known_modules:
        return unit
    for module in sorted(known_modules, key=len, reverse=True):
        if unit.startswith(module + "."):
            return module
    return None


class ShardPlan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planner = load_planner()
        cls.modules = cls.planner.discover_modules()
        cls.shards = cls.planner.plan()

    def test_every_module_covered_exactly_once(self):
        seen = {}
        for units in self.shards:
            for unit in units:
                module = module_of(unit, self.modules)
                self.assertIsNotNone(module, f"unknown unit {unit}")
                if unit in self.modules:
                    # A whole-module unit must appear only once.
                    self.assertNotIn(unit, seen, f"duplicate unit {unit}")
                seen.setdefault(module, []).append(unit)
        self.assertEqual(set(seen), set(self.modules))

    def test_split_module_cases_partitioned(self):
        planner = self.planner
        if planner.SPLIT_MODULE not in self.modules:
            self.skipTest("split module not present")
        expected = set(planner.enumerate_cases(planner.SPLIT_MODULE))
        actual = {
            unit
            for units in self.shards
            for unit in units
            if unit.startswith(planner.SPLIT_MODULE + ".")
        }
        self.assertEqual(actual, expected)

    def test_plan_is_deterministic(self):
        self.assertEqual(self.planner.plan(), self.shards)

    def test_heavy_cases_sit_alone(self):
        flat = [unit for units in self.shards for unit in units]
        for case in self.planner.HEAVY_CASES:
            if case in flat:
                shard = next(u for u in self.shards if case in u)
                self.assertEqual(shard, [case])



class EnumerateCases(unittest.TestCase):
    def test_inherited_and_generated_cases_are_enumerated(self):
        # F-08: ast enumeration missed both shapes; the loader sees
        # exactly what the runner would run.
        planner = load_planner()
        source = (
            "import unittest\n"
            "class Base(unittest.TestCase):\n"
            "    def test_inherited(self): pass\n"
            "class Child(Base):\n"
            "    def test_own(self): pass\n"
            "def _make(name):\n"
            "    def test_generated(self): pass\n"
            "    return test_generated\n"
            "for _name in ('test_gen_a', 'test_gen_b'):\n"
            "    setattr(Child, _name, _make(_name))\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "test_synthetic_cases.py").write_text(source)
            cases = planner.enumerate_cases(
                "test_synthetic_cases", root=Path(tmp))
        self.assertEqual(cases, [
            "test_synthetic_cases.Base.test_inherited",
            "test_synthetic_cases.Child.test_gen_a",
            "test_synthetic_cases.Child.test_gen_b",
            "test_synthetic_cases.Child.test_inherited",
            "test_synthetic_cases.Child.test_own",
        ])


class SkipAllowlist(unittest.TestCase):
    def results(self, skipped_ids):
        return {
            "modules": [{
                "module": "test_v49", "collected": 2, "ran": 2,
                "skipped": len(skipped_ids), "skipped_ids": skipped_ids,
            }],
            "module_count": 1, "total_collected": 2, "total_ran": 2,
            "total_skipped": len(skipped_ids), "failed_modules": [],
        }

    def test_allowlisted_skip_passes(self):
        gate = load_script("check_gate")
        problems, _, _ = gate.check(
            self.results(
                ["test_v49.V49.test_unrestricted_and_executable"]),
            expected={"test_v49"})
        self.assertEqual(problems, [])

    def test_unlisted_skip_fails(self):
        gate = load_script("check_gate")
        problems, _, _ = gate.check(
            self.results(["test_v49.V49.test_random_genius_even_broke"]),
            expected={"test_v49"})
        self.assertEqual(len(problems), 1)
        self.assertIn("not on the skip allowlist", problems[0])

    def test_skip_without_recorded_id_fails(self):
        gate = load_script("check_gate")
        data = self.results([])
        data["modules"][0]["skipped"] = 1
        data["total_skipped"] = 1
        problems, _, _ = gate.check(data, expected={"test_v49"})
        self.assertTrue(any("skipped test id" in p for p in problems))


class UnitTimeout(unittest.TestCase):
    def test_hung_unit_times_out_and_fails(self):
        runner = load_script("run_full_tests")
        result = runner.run_unit("test_marriage", "test_marriage",
                                 timeout=0.01)
        self.assertFalse(result["ok"])
        self.assertTrue(result["timed_out"])
        self.assertIn("TIMEOUT", result["tail"])

    def test_skipped_ids_are_recorded(self):
        runner = load_script("run_full_tests")
        result = runner.run_unit("test_v49", "test_v49")
        self.assertTrue(result["ok"])
        self.assertEqual(
            result["skipped_ids"],
            ["test_v49.V49.test_unrestricted_and_executable"]
            if result["skipped"] else [])

if __name__ == "__main__":
    unittest.main()
