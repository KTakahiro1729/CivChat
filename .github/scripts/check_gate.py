#!/usr/bin/env python3
"""Gate check: verify the merged ci-results.json is self-consistent
and covers every test module, without any hand-held baseline.

This replaces the former baseline guard (compare_gate.py), which
compared totals and skip counts against numbers recorded by hand;
every test addition or removal then needed a matching baseline
update in the same change. There is no baseline anymore. What this
check verifies instead, all derived from the run itself and from
the files on disk:

1. No module failed.
2. Module coverage: the set of modules in the results equals the
   set of test modules present in the checkout (root test_*.py plus
   physics.test_engine, the same discovery rule as
   run_full_tests.py). A module missing from every shard list in
   the workflow is caught here rather than silently skipped; a
   result module with no file is caught too.
3. Self-consistency: for every module, collected (test cases the
   loader finds, counted independently of the run) equals
   executed + skipped, where executed = ran - skipped. The merged
   totals must likewise equal the sums over the module entries.
4. Skips are allowlisted by test id (F-01): every skipped test
   recorded by the runner must be in ALLOWED_SKIPS, with the reason
   it cannot run in CI. A new skip -- or a test that starts
   skipping because its environment broke -- fails the gate instead
   of passing unnoticed. Allowlisted tests that do run (the
   environment is present after all) are fine; the list is a
   ceiling, not an expectation.

Adding or removing tests or modules never requires updating this
script or the workflow: the shard assignment is generated from the
files on disk by plan_shards.py (see full-test-gate.yml).

Usage: check_gate.py [results.json]
Defaults to ci-results.json at the repository root. Prints one line
per problem found and exits 1 if any check fails.
This script is part of the gate tooling; it is not part of the test
suite itself.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Tests that cannot run on a CI runner, by dotted id, with the
# reason. Adding an entry is a deliberate decision that the test
# does not gate anything in CI; keep the reason concrete.
ALLOWED_SKIPS = {
    "test_v48.V48.test_resume_and_queue":
        "requires the local year-4 checkpoint under run/",
    "test_v49.V49.test_unrestricted_and_executable":
        "requires the local year-4 checkpoint under run/",
    "test_local_llm_gemini.RealHelperIntegration.test_real_helper_passes_check_available":
        "requires the local gemini helper, not installed on CI runners",
    # E-19 remainder: CI does not build the native RNG yet, because
    # the workflow change that adds the build step cannot be pushed
    # with the current token (no Workflows permission). Remove this
    # entry in the same change that lands the workflow step; the
    # gate then proves the native side runs.
    "test_native_storage.NativeStorage.test_native_seed_boundaries_and_bytes":
        "native RNG not built in CI yet (E-19 workflow change pending)",
}


def discover_modules():
    mods = sorted(p.stem for p in ROOT.glob("test_*.py"))
    if (ROOT / "physics" / "test_engine.py").exists():
        mods.append("physics.test_engine")
    return mods


def check(data, expected=None):
    """Return (problems, totals, module_count) for merged results."""
    problems = []

    failed = data.get("failed_modules") or []
    if failed:
        problems.append(f"failed modules: {failed}")

    by_module = {}
    for entry in data["modules"]:
        module = entry["module"]
        if module in by_module:
            problems.append(f"{module}: duplicate module entry in results")
        by_module.setdefault(module, []).append(entry)

    if expected is None:
        expected = set(discover_modules())
    actual = set(by_module)
    for module in sorted(expected - actual):
        problems.append(
            f"{module}: test module exists on disk but is missing "
            "from the results (not covered by any shard?)"
        )
    for module in sorted(actual - expected):
        problems.append(
            f"{module}: present in the results but no such test "
            "module on disk"
        )

    totals = {"collected": 0, "ran": 0, "skipped": 0}
    collected_known = True
    for module in sorted(actual & expected):
        entries = by_module[module]
        collected_values = [e.get("collected", -1) for e in entries]
        ran = sum(e["ran"] for e in entries)
        skipped = sum(e["skipped"] for e in entries)
        executed = ran - skipped
        skipped_ids = [
            test_id for e in entries for test_id in e.get("skipped_ids", [])
        ]
        if skipped and len(skipped_ids) != skipped:
            problems.append(
                f"{module}: skipped={skipped} but "
                f"{len(skipped_ids)} skipped test id(s) recorded "
                "(runner predates skipped-id recording?)"
            )
        for test_id in skipped_ids:
            if test_id not in ALLOWED_SKIPS:
                problems.append(
                    f"{module}: skipped test {test_id} is not on the "
                    "skip allowlist (check_gate.ALLOWED_SKIPS); either "
                    "make it run in CI or allowlist it with a reason"
                )
        if any(v < 0 for v in collected_values):
            problems.append(
                f"{module}: collected count unavailable "
                "(a shard result predates collected recording?)"
            )
            collected_known = False
        else:
            collected = sum(collected_values)
            if collected != executed + skipped:
                problems.append(
                    f"{module}: not self-consistent: "
                    f"collected={collected} but executed={executed} "
                    f"+ skipped={skipped}"
                )
            totals["collected"] += collected
        totals["ran"] += ran
        totals["skipped"] += skipped

    if data.get("module_count") != len(data["modules"]):
        problems.append(
            f"module_count={data.get('module_count')} but "
            f"{len(data['modules'])} module entries"
        )
    for key, total_key in (
        ("collected", "total_collected"),
        ("ran", "total_ran"),
        ("skipped", "total_skipped"),
    ):
        if key == "collected" and not collected_known:
            continue
        if data.get(total_key) is not None and data[total_key] != totals[key]:
            problems.append(
                f"{total_key}={data[total_key]} but module entries "
                f"sum to {totals[key]}"
            )

    return problems, totals, len(actual)


def main():
    results_path = (
        Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "ci-results.json"
    )
    data = json.loads(results_path.read_text(encoding="utf-8"))
    problems, totals, module_count = check(data)
    if problems:
        for problem in problems:
            print(f"PROBLEM: {problem}")
        print(f"GATE CHECK: FAILED ({len(problems)} problem(s))")
        return 1
    print(
        f"GATE CHECK: OK (modules={module_count} "
        f"collected={totals['collected']} ran={totals['ran']} "
        f"skipped={totals['skipped']} (all allowlisted), "
        "no failed modules, coverage and self-consistency hold)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
