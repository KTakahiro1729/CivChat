#!/usr/bin/env python3
"""Merge per-shard ci-results.json files into one gate result.

The full test gate runs the suite in parallel shards (see
.github/workflows/full-test-gate.yml). Each shard runs
run_full_tests.py on a subset of the modules and uploads its
ci-results.json as a separate artifact. This script merges those
files into the single ci-results.json at the repository root that
check_gate.py verifies, so the gate check sees exactly the same
shape as a single-process gate run.

Usage: merge_results.py [--expect N] result.json [result.json ...]

Exits 1 if the number of result files differs from --expect (when
given), if the same run unit appears in more than one shard, or if a
module appears both as a whole and as split test-case units. A module
that was deliberately split into dotted test-case units across shards
is combined back into a single module entry (ran/skipped summed),
so the merged totals match a single-process gate run. The merged
wall_seconds is the slowest shard's wall time (the effective test
wall time under parallel execution); wall_seconds_sum keeps the sum
of the shard wall times for reference.
"""

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "ci-results.json"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--expect", type=int, default=None)
    parser.add_argument("files", nargs="+")
    args = parser.parse_args()

    if args.expect is not None and len(args.files) != args.expect:
        print(
            f"ERROR: expected {args.expect} shard result files, "
            f"got {len(args.files)}: {args.files}"
        )
        return 1

    by_module = {}
    seen_units = {}
    failed = []
    wall_max = 0.0
    wall_sum = 0.0
    python_versions = set()
    for name in args.files:
        data = json.loads(Path(name).read_text(encoding="utf-8"))
        for entry in data["modules"]:
            module = entry["module"]
            unit = entry.get("unit", module)
            if unit in seen_units:
                print(f"ERROR: unit {unit} appears in more than one shard")
                return 1
            seen_units[unit] = name
            by_module.setdefault(module, []).append(entry)
        failed.extend(data.get("failed_modules", []))
        wall = float(data.get("wall_seconds", 0))
        wall_max = max(wall_max, wall)
        wall_sum += wall
        if data.get("python"):
            python_versions.add(data["python"])

    modules = []
    for module, entries in by_module.items():
        if len(entries) == 1:
            modules.append(entries[0])
            continue
        units = [e.get("unit", module) for e in entries]
        if module in units:
            print(
                f"ERROR: module {module} appears both as a whole module "
                "and as split test-case units"
            )
            return 1
        collected_values = [e.get("collected", -1) for e in entries]
        modules.append(
            {
                "module": module,
                "units": sorted(units),
                "collected": (
                    sum(collected_values)
                    if all(v >= 0 for v in collected_values)
                    else -1
                ),
                "ran": sum(e["ran"] for e in entries),
                "skipped": sum(e["skipped"] for e in entries),
                "skipped_ids": [
                    test_id
                    for e in entries
                    for test_id in e.get("skipped_ids", [])
                ],
                "timed_out": any(e.get("timed_out") for e in entries),
                "ok": all(e["ok"] for e in entries),
                "seconds": round(sum(e["seconds"] for e in entries), 2),
                "tail": "\n".join(
                    e["tail"] for e in entries if not e["ok"]
                ),
            }
        )

    modules.sort(key=lambda e: e["module"])
    payload = {
        "modules": modules,
        "module_count": len(modules),
        "total_collected": sum(e.get("collected", -1) for e in modules),
        "total_ran": sum(e["ran"] for e in modules),
        "total_skipped": sum(e["skipped"] for e in modules),
        "failed_modules": sorted(set(failed)),
        "wall_seconds": round(wall_max, 2),
        "wall_seconds_sum": round(wall_sum, 2),
        "shards": len(args.files),
        "python": sorted(python_versions)[0] if python_versions else "",
    }
    RESULTS.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(
        f"MERGED: shards={payload['shards']} modules={payload['module_count']} "
        f"collected={payload['total_collected']} "
        f"ran={payload['total_ran']} skipped={payload['total_skipped']} "
        f"failed_modules={payload['failed_modules']} "
        f"wall_max={payload['wall_seconds']}s wall_sum={payload['wall_seconds_sum']}s"
    )
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        lines = [
            "## Full test gate (merged shards)",
            "",
            f"- shards: {payload['shards']}",
            f"- modules: {payload['module_count']}",
            f"- collected: {payload['total_collected']}",
            f"- ran: {payload['total_ran']}",
            f"- skipped: {payload['total_skipped']}",
            f"- failed modules: {payload['failed_modules'] if payload['failed_modules'] else 'none'}",
            f"- slowest shard wall time: {payload['wall_seconds']}s",
            f"- sum of shard wall times: {payload['wall_seconds_sum']}s",
            "",
        ]
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
