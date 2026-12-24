#!/usr/bin/env python3
"""Helpers for the chained baseline workflow (sim-run-chain.yml).

Implements the safety measures registered for proposal A (plan section 4,
"Opus plan critique review processing", 2026-12-18):

  - year-zero-only flags are stripped mechanically from the extra_args
    used by continuation segments (the B1H segment-2 failure: passing
    --history-records to a continuation segment made run.py exit 2,
    because those flags require period 0);
  - the expect_checkpoint / source bundle identity for the next segment
    is derived mechanically from the previous segment's recorded
    results (bundle.json + results.json meta), never copied by hand;
  - each segment's results.json is verified against the registered
    conditions (the explicit comparison metric set of the plan):
      * headline numbers at the reached period: adult_count,
        minor_count, median_sol (status.report) -- compared with the
        baseline segment when a baseline is supplied;
      * meta matches the registered conditions: mode, extra_args,
        continuation source (source_bundle_artifact /
        source_bundle_run_id / expect_checkpoint), and steps success;
      * hashes (final_checkpoint name, events.sqlite sha256, chunks
        listing_sha256) are required to match the baseline only when
        the two runs have the same record-layer composition
        (--same-record-layer); the normalized world digest
        (results["world_digest"]: the final world with every
        record-layer key removed, recorded by sim_fingerprint.py
        --world-digest) is required to match in both cases (review
        113: with the same record layer the file hashes alone cannot
        prove the unchunked world state identical). When the record
        layers differ, the file hashes describe different record
        layers and cannot prove causal identity, so identity is
        judged on the final_checkpoint name (review 114) and the
        world digest instead. A value missing on either side of any
        compared field fails the comparison (review 125): two missing
        values are not a match.

A verification failure exits 1, which fails the segment job and, through
the workflow's `needs` chain, stops every later segment.
"""
import argparse
import json
import sys
from pathlib import Path

# Flags that run.py only accepts at period 0 (the period!=0 check in
# cli_commands/advance.py run()). --sf-off is included for completeness:
# the sim-run workflow already withholds it on continuations, and the
# chain strips it here too so a single code path owns the rule.
# Derived from flag_declarations (the single declaration table), so
# this list can no longer drift from advance.py: the hand-written
# version had drifted twice (missing e.g. --stances, --lifecourse,
# --media, --institution-slots, fixed 2026-12-19; and missing
# --separation-window, whose 4 values the one-value drop rule could
# not have stripped anyway, found by external review 2026-12-20).
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import flag_declarations

# {option string: number of separate value tokens the flag takes}.
YEAR_ZERO_VALUE_COUNTS = flag_declarations.year_zero_value_counts()
YEAR_ZERO_ONLY_FLAGS = tuple(YEAR_ZERO_VALUE_COUNTS)
# Year-zero-only flags that take at least one value.
YEAR_ZERO_VALUE_FLAGS = tuple(
    opt for opt, n in YEAR_ZERO_VALUE_COUNTS.items() if n)
# What a continuation segment must not be passed: the year-zero-only
# flags plus every flag that (transitively) requires one of them.
# Stripping only the year-zero-only side left --institution-links /
# --procedure-versions behind without --institution-slots / --stances
# and advance's dependency validation exited 2 (base3 segment 2,
# 2026-12-24). The dependent layers were configured in segment 1 and
# their state stays in the world, so dropping them here does not
# change the trajectory.
STRIP_VALUE_COUNTS = flag_declarations.continuation_strip_value_counts()
STRIP_FLAGS = tuple(STRIP_VALUE_COUNTS)

SEGMENT_COUNT = 4


def segment_run_name(base, index):
    """Segment index is 1-based: <base>-s1 .. <base>-s4."""
    if not 1 <= index <= SEGMENT_COUNT:
        raise ValueError("segment index out of range: %r" % (index,))
    return "%s-s%d" % (base, index)


def strip_year_zero_flags(extra_args):
    """Remove year-zero-only flags from a space-separated flag string.

    Handles both `--flag` and `--flag=value` spellings, and drops the
    flag's separate value tokens with it: the count comes from
    YEAR_ZERO_VALUE_COUNTS (derived from the flag declarations), so
    multi-value flags drop all their values; a value carried by the
    `--flag=value` spelling counts as the first of them. Other tokens
    (including their values) are preserved in order.
    """
    if not extra_args:
        return ""
    kept = []
    tokens = extra_args.split()
    i = 0
    while i < len(tokens):
        token = tokens[i]
        name = token.split("=", 1)[0]
        if name not in STRIP_FLAGS and name.startswith("--"):
            # argparse accepts a unique abbreviation of a long
            # option (allow_abbrev is not disabled), so an
            # abbreviated spelling of a year-zero-only flag must
            # be stripped too (review 76). An abbreviation that
            # matches several options, or one that resolves to a
            # different flag, is left for argparse to judge.
            matches = [opt for opt in flag_declarations.BY_OPTION
                       if opt.startswith(name)]
            if len(matches) == 1 and matches[0] in STRIP_FLAGS:
                name = matches[0]
        if name in STRIP_FLAGS:
            attached = 1 if "=" in token else 0
            i += 1 + max(0, STRIP_VALUE_COUNTS.get(name, 0) - attached)
            continue
        kept.append(token)
        i += 1
    return " ".join(kept)


def continuation_extra_args(extra_args):
    """The extra_args a continuation segment must be registered with."""
    return strip_year_zero_flags(extra_args)


def _norm_choice(value):
    """Normalize the boolean spellings some dispatch clients deliver
    for choice inputs (see sim-run.yml: run 49930009823)."""
    if value is True:
        return "on"
    if value is False:
        return "off"
    if isinstance(value, str):
        low = value.strip().lower()
        if low == "true":
            return "on"
        if low == "false":
            return "off"
        return low
    return value


def _norm_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return bool(value)


def expected_meta(*, base, index, years, phase, annual_review, sf_off,
                  experimental, extra_args, workflow_run_id=None):
    """The registered conditions one segment's results.json meta must
    match. For continuation segments the source identity is filled in
    by expected_continuation() once the previous segment is known."""
    seg = segment_run_name(base, index)
    if index == 1:
        mode = "fresh"
        seg_extra = extra_args or ""
        seg_sf_off = _norm_bool(sf_off)
        source_artifact = None
        source_run_id = None
        expect = None
    else:
        mode = "continue"
        seg_extra = continuation_extra_args(extra_args or "")
        # --sf-off is a year-0 branch-creation setting; a continuation
        # segment never registers it (same rule as sim-run.yml).
        seg_sf_off = False
        source_artifact = "sim-run-bundle-%s" % segment_run_name(base, index - 1)
        source_run_id = workflow_run_id
        expect = None  # filled by expected_continuation()
    return {
        "_period": index * int(years) * 4,
        "run_name": seg,
        "years": str(years),
        "phase": _norm_choice(phase),
        "annual_review": _norm_choice(annual_review),
        "sf_off": seg_sf_off,
        "experimental": _norm_bool(experimental),
        "extra_args": seg_extra,
        "mode": mode,
        "source_bundle_artifact": source_artifact,
        "source_bundle_run_id": source_run_id,
        "expect_checkpoint": expect,
    }


def expected_continuation(expected, prev_results, prev_bundle):
    """Fill a continuation segment's expected source identity from the
    previous segment's recorded outputs (mechanical hand-off).

    expect_checkpoint comes from the previous segment's bundle.json
    (the fingerprint of exactly what the next segment restores), and
    the source run id from the previous segment's results.json meta.
    """
    out = dict(expected)
    out["expect_checkpoint"] = prev_bundle.get("final_checkpoint")
    meta = prev_results.get("meta") or {}
    out["source_bundle_run_id"] = meta.get("workflow_run_id")
    return out


def next_expect(prev_results, prev_bundle):
    """The hand-off values the next segment must be started with."""
    meta = prev_results.get("meta") or {}
    return {
        "expect_checkpoint": prev_bundle.get("final_checkpoint"),
        "source_bundle_artifact": "sim-run-bundle-%s" % meta.get("run_name"),
        "source_bundle_run_id": meta.get("workflow_run_id"),
    }


def headline_numbers(results):
    report = (results.get("status") or {}).get("report") or {}
    return {
        "adult_count": report.get("adult_count"),
        "minor_count": report.get("minor_count"),
        "median_sol": report.get("median_sol"),
    }


def verify_results(results, expected, baseline=None, same_record_layer=False):
    """Return a list of problems (empty means the segment passes).

    `expected` is a dict as built by expected_meta() /
    expected_continuation(); keys whose expected value is None are
    checked for presence only when the key is one of the continuation
    identity fields and the segment is a continuation (they must then
    be non-empty strings).
    """
    problems = []
    if expected.get("_period") is not None:
        report = (results.get("status") or {}).get("report") or {}
        if report.get("period") != expected["_period"]:
            problems.append("status.report.period: got %r, expected %r"
                            % (report.get("period"), expected["_period"]))
    steps = results.get("steps") or {}
    for step in ("sim", "upload"):
        if steps.get(step) != "success":
            problems.append("steps.%s: got %r, expected 'success'"
                            % (step, steps.get(step)))

    meta = results.get("meta") or {}
    for key, want in expected.items():
        if key.startswith("_"):
            continue
        got = meta.get(key)
        if key in ("phase", "annual_review"):
            got = _norm_choice(got)
        elif key in ("sf_off", "experimental"):
            got = _norm_bool(got)
        elif key == "years":
            got = str(got) if got is not None else None
        if want is None:
            if key in ("source_bundle_artifact", "source_bundle_run_id",
                       "expect_checkpoint") and expected.get("mode") == "continue":
                if not got:
                    problems.append("meta.%s: missing on a continuation segment" % key)
            continue
        if got != want:
            problems.append("meta.%s: got %r, expected %r" % (key, got, want))

    if baseline is not None:
        def require_equal(label, mine, theirs):
            # A value missing on either side is a failed comparison,
            # never a match (review 125).
            if mine is None or theirs is None:
                problems.append("%s: missing on one or both sides "
                                "(got %r, baseline %r); identity cannot "
                                "be proven" % (label, mine, theirs))
            elif mine != theirs:
                problems.append("%s: got %r, baseline %r"
                                % (label, mine, theirs))

        mine = headline_numbers(results)
        theirs = headline_numbers(baseline)
        for key in ("adult_count", "minor_count", "median_sol"):
            require_equal(key, mine[key], theirs[key])
        # The final checkpoint name identifies the reached season in
        # both cases (review 114: the differing-layer branch used to
        # skip it, so a different final season could pass whenever
        # the period check in `expected` did not catch it).
        require_equal("final_checkpoint", results.get("final_checkpoint"),
                      baseline.get("final_checkpoint"))
        # The normalized world digest is required in both cases
        # (review 113: with the same record layer, the file hashes
        # below say nothing about world state that was never chunked
        # into files).
        require_equal("world_digest", results.get("world_digest"),
                      baseline.get("world_digest"))
        if same_record_layer:
            require_equal(
                "events_sqlite.sha256",
                (results.get("events_sqlite") or {}).get("sha256"),
                (baseline.get("events_sqlite") or {}).get("sha256"))
            require_equal(
                "chunks.listing_sha256",
                (results.get("chunks") or {}).get("listing_sha256"),
                (baseline.get("chunks") or {}).get("listing_sha256"))
        # When the record layers differ, the events/chunks file
        # hashes legitimately differ too and prove nothing about the
        # simulated world, so they are not compared; identity rests
        # on the final_checkpoint name and the world digest above.
    return problems


def verify_bundle_consistency(results, bundle):
    """The segment's own bundle must describe the same final
    checkpoint as its results.json (the bundle is what the next
    segment restores, so a drift here would poison the hand-off)."""
    problems = []
    if bundle.get("final_checkpoint") != results.get("final_checkpoint"):
        problems.append(
            "bundle final_checkpoint %r != results final_checkpoint %r"
            % (bundle.get("final_checkpoint"), results.get("final_checkpoint")))
    return problems


def _load_json(path):
    with open(path) as f:
        return json.load(f)


def cmd_strip_flags(args):
    print(strip_year_zero_flags(args.extra_args or ""))
    return 0


def cmd_segment_name(args):
    print(segment_run_name(args.base, args.index))
    return 0


def cmd_next_expect(args):
    print(json.dumps(next_expect(_load_json(args.results),
                                 _load_json(args.bundle)),
                     indent=2, sort_keys=True))
    return 0


def cmd_verify(args):
    results = _load_json(args.results)
    expected = _load_json(args.expected)
    if args.prev_results and args.prev_bundle:
        expected = expected_continuation(expected, _load_json(args.prev_results),
                                         _load_json(args.prev_bundle))
    baseline = _load_json(args.baseline) if args.baseline else None
    problems = verify_results(results, expected, baseline=baseline,
                              same_record_layer=args.same_record_layer)
    if args.bundle:
        problems += verify_bundle_consistency(results, _load_json(args.bundle))
    if problems:
        for p in problems:
            print("chain verification failed: " + p, file=sys.stderr)
        return 1
    print(json.dumps({"verified": True, "run_name": (results.get("meta") or {}).get("run_name"),
                      "final_checkpoint": results.get("final_checkpoint"),
                      "headline": headline_numbers(results)},
                     indent=2, sort_keys=True))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("strip-flags",
                       help="print extra_args with year-zero-only flags removed")
    p.add_argument("--extra-args", default="")
    p.set_defaults(func=cmd_strip_flags)

    p = sub.add_parser("segment-name", help="print a segment's run_name")
    p.add_argument("--base", required=True)
    p.add_argument("--index", required=True, type=int)
    p.set_defaults(func=cmd_segment_name)

    p = sub.add_parser("next-expect",
                       help="print the hand-off values for the next segment")
    p.add_argument("--results", required=True)
    p.add_argument("--bundle", required=True)
    p.set_defaults(func=cmd_next_expect)

    p = sub.add_parser("verify", help="verify one segment's results.json")
    p.add_argument("--results", required=True)
    p.add_argument("--expected", required=True,
                   help="JSON file with the registered conditions (expected meta)")
    p.add_argument("--baseline", default=None,
                   help="optional baseline segment results.json to compare "
                        "headline numbers (and hashes with --same-record-layer)")
    p.add_argument("--same-record-layer", action="store_true",
                   help="also require hash equality with the baseline "
                        "(only valid when both runs share the record-layer "
                        "composition)")
    p.add_argument("--prev-results", default=None,
                   help="previous segment's results.json (fills the expected "
                        "continuation identity mechanically)")
    p.add_argument("--prev-bundle", default=None,
                   help="previous segment's bundle.json")
    p.add_argument("--bundle", default=None,
                   help="this segment's bundle.json (consistency check)")
    p.set_defaults(func=cmd_verify)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
