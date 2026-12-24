"""Unit tests for the chained baseline workflow helpers
(.github/scripts/sim_chain.py, proposal A).

Covered: the registered comparison metric set (headline numbers,
meta conditions, steps success), chain-stopping on mismatch,
year-zero flag stripping for continuation segments, and the
mechanical expect_checkpoint hand-off between segments.
Fixtures are shaped after the real B1H segment results
(sim-runs/p3-b1h-2026-12-17, results.json of segments s1/s2).
"""
import importlib.util
import unittest
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "sim_chain", Path(__file__).parent / ".github" / "scripts" / "sim_chain.py")
chain = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(chain)


def make_results(run_name="base-s1", mode="fresh", extra_args="--structural-evolution --history-records",
                 sf_off=True, expect=None, source_artifact=None, source_run_id=None,
                 adults=1216, minors=504, sol=1438.17, final_checkpoint="season-000100-ef7a460b",
                 events_sha="a" * 64, chunks_sha="b" * 64, run_id="50040229906",
                 period=100, world_digest="9" * 64):
    return {
        "final_checkpoint": final_checkpoint,
        "world_digest": world_digest,
        "chunks": {"count": 1, "total_bytes": 1, "listing_sha256": chunks_sha},
        "events_sqlite": {"bytes": 1, "sha256": events_sha},
        "meta": {
            "run_name": run_name,
            "years": "25",
            "phase": "false",  # boolean spelling delivered by some clients
            "annual_review": "false",
            "sf_off": sf_off,
            "experimental": True,
            "extra_args": extra_args,
            "mode": mode,
            "source_bundle_artifact": source_artifact,
            "source_bundle_run_id": source_run_id,
            "expect_checkpoint": expect,
            "workflow_run_id": run_id,
        },
        "status": {"report": {"adult_count": adults, "minor_count": minors,
                              "median_sol": sol, "period": period}},
        "steps": {"sim": "success", "upload": "success"},
    }


def make_bundle(final_checkpoint="season-000100-ef7a460b"):
    return {"kind": "continuation-bundle", "final_checkpoint": final_checkpoint,
            "checkpoint_count": 1,
            "chunks": {"count": 1, "total_bytes": 1, "listing_sha256": "c" * 64},
            "events_sqlite": {"bytes": 1, "sha256": "d" * 64}}


BASE_KW = dict(base="base", years="25", phase="off", annual_review="off",
               sf_off=True, experimental=True,
               extra_args="--structural-evolution --history-records")


class SegmentNames(unittest.TestCase):
    def test_names(self):
        self.assertEqual(chain.segment_run_name("base", 1), "base-s1")
        self.assertEqual(chain.segment_run_name("base", 4), "base-s4")
        with self.assertRaises(ValueError):
            chain.segment_run_name("base", 5)


class StripYearZeroFlags(unittest.TestCase):
    def test_b1h_segment2_regression(self):
        # B1H segment 2 failed because --history-records (a year-zero
        # flag from segment 1) was passed to the continuation segment.
        self.assertEqual(
            chain.strip_year_zero_flags("--structural-evolution --history-records"),
            "--structural-evolution")

    def test_all_year_zero_flags_removed(self):
        self.assertEqual(
            chain.strip_year_zero_flags(
                "--prepare-only --sf-off --learning --history-records "
                "--econ-records --precedent --structural-evolution"),
            "--structural-evolution")

    def test_p10_flags_removed(self):
        # P10 segment 1 passes year-zero-only --history-records,
        # --learning and --stances alongside the emotion flags;
        # continuations must keep only the non-year-zero remainder.
        self.assertEqual(
            chain.strip_year_zero_flags(
                "--structural-evolution --history-records --learning "
                "--stances --emotion-evolution --emotion-copy-error 0.05 "
                "--emotion-transmission 0.3 --emotion-hybrid 0.1 "
                "--emotion-shuffle --dissonance --constraint-tools"),
            "--structural-evolution --emotion-evolution "
            "--emotion-copy-error 0.05 --emotion-transmission 0.3 "
            "--emotion-hybrid 0.1 --emotion-shuffle --dissonance "
            "--constraint-tools")

    def test_late_added_year_zero_flags_removed(self):
        # Flags added to advance.py's year-zero check after the chain
        # was written (drift found 2026-12-19) must also be stripped.
        self.assertEqual(
            chain.strip_year_zero_flags(
                "--governance-boundary --history-loss --norm-claims "
                "--world-records --lifecourse --media --institution-slots "
                "--learning-teaching --structural-evolution"),
            "--structural-evolution")

    def test_year_zero_value_flags_drop_their_value(self):
        self.assertEqual(
            chain.strip_year_zero_flags(
                "--history-archive-capacity 5 "
                "--history-reactivation-scale 2 "
                "--learning-teach-trust-coef 0.5 "
                "--history-reactivation-flat-rate=0.1 "
                "--structural-evolution"),
            "--structural-evolution")

    def test_separation_window_stripped_with_all_four_values(self):
        # External review 2026-12-20: --separation-window was missing
        # from the strip list, and its 4 values defeat a one-value
        # drop rule; segment 2 of an item-28 chained run exited 2.
        self.assertEqual(
            chain.strip_year_zero_flags(
                "--experimental --separation-window site-a site-b 2 4 "
                "--structural-evolution"),
            "--experimental --structural-evolution")
        self.assertEqual(
            chain.strip_year_zero_flags(
                "--separation-window=site-a site-b 2 4 "
                "--structural-evolution"),
            "--structural-evolution")

    def test_strip_list_is_derived_from_flag_declarations(self):
        # The strip list comes from flag_declarations, so every flag
        # advance.py rejects at period != 0 is stripped here.
        import flag_declarations as fd
        self.assertEqual(set(chain.YEAR_ZERO_ONLY_FLAGS),
                         set(fd.year_zero_options()))
        self.assertEqual(chain.YEAR_ZERO_VALUE_COUNTS['--separation-window'], 4)

    def test_dependents_of_year_zero_flags_stripped(self):
        # base3 segment 2 (2026-12-24) failed advance's dependency
        # validation: --institution-slots / --stances were stripped
        # as year-zero-only while --institution-links /
        # --procedure-versions (which require them) stayed. The
        # dependents, and their own dependents with values, are
        # stripped too; unrelated flags are kept.
        self.assertEqual(
            chain.strip_year_zero_flags(
                "--institution-slots --institution-links --stances "
                "--procedure-versions --procedure-archive-capacity 5 "
                "--structural-evolution"),
            "--structural-evolution")
        self.assertEqual(
            chain.strip_year_zero_flags(
                "--procedure-archive-capacity=5 --structural-evolution"),
            "--structural-evolution")

    def test_stripped_continuation_passes_dependency_validation(self):
        # The institution bundle as registered for segment 1, after
        # stripping, must leave no declared dependency unsatisfied.
        import argparse
        import flag_declarations as fd
        bundle = ("--experimental --stances --institution-slots "
                  "--institution-links --procedure-versions "
                  "--procedure-archive-capacity 5")
        parser = argparse.ArgumentParser()
        fd.register_arguments(parser)
        args = parser.parse_args(
            chain.continuation_extra_args(bundle).split())
        self.assertEqual(fd.dependency_violations(args), [])
        self.assertEqual(fd.year_zero_names(args), [])

    def test_value_form_and_unrelated_flags_kept(self):
        self.assertEqual(
            chain.strip_year_zero_flags("--history-records=x --affect-contagion 0.3"),
            "--affect-contagion 0.3")
        self.assertEqual(chain.strip_year_zero_flags(""), "")
        self.assertEqual(chain.strip_year_zero_flags(None), "")


class VerifyResults(unittest.TestCase):
    def test_segment1_passes(self):
        expected = chain.expected_meta(index=1, **BASE_KW)
        self.assertEqual(chain.verify_results(make_results(), expected), [])

    def test_meta_mismatch_fails(self):
        expected = chain.expected_meta(index=1, **BASE_KW)
        bad = make_results(extra_args="--structural-evolution")
        self.assertTrue(chain.verify_results(bad, expected))

    def test_step_failure_fails(self):
        expected = chain.expected_meta(index=1, **BASE_KW)
        bad = make_results()
        bad["steps"]["sim"] = "failure"
        self.assertTrue(chain.verify_results(bad, expected))

    def test_baseline_headline_mismatch_fails(self):
        expected = chain.expected_meta(index=1, **BASE_KW)
        baseline = make_results(adults=9999)
        problems = chain.verify_results(make_results(), expected, baseline=baseline)
        self.assertTrue(any("adult_count" in p for p in problems))

    def test_hashes_ignored_when_record_layer_differs(self):
        expected = chain.expected_meta(index=1, **BASE_KW)
        baseline = make_results(events_sha="e" * 64, chunks_sha="f" * 64)
        self.assertEqual(chain.verify_results(make_results(), expected,
                                              baseline=baseline,
                                              same_record_layer=False), [])

    def test_final_checkpoint_mismatch_fails_when_record_layer_differs(self):
        # Review 114: the differing-layer branch used to skip the
        # final checkpoint name entirely.
        expected = chain.expected_meta(index=1, **BASE_KW)
        baseline = make_results(final_checkpoint="season-000100-00000000")
        problems = chain.verify_results(make_results(), expected,
                                        baseline=baseline,
                                        same_record_layer=False)
        self.assertTrue(any("final_checkpoint" in p for p in problems))

    def test_world_digest_mismatch_fails_when_record_layer_same(self):
        # Review 113: with the same record layer, the world digest
        # used to not be compared at all.
        expected = chain.expected_meta(index=1, **BASE_KW)
        baseline = make_results(world_digest="8" * 64)
        problems = chain.verify_results(make_results(), expected,
                                        baseline=baseline,
                                        same_record_layer=True)
        self.assertTrue(any("world_digest" in p for p in problems))

    def test_missing_on_both_sides_fails(self):
        # Review 125: None == None used to count as a match for the
        # headline numbers and the file hashes.
        expected = chain.expected_meta(index=1, **BASE_KW)
        mine = make_results()
        baseline = make_results()
        for results in (mine, baseline):
            results["status"]["report"]["adult_count"] = None
            results["events_sqlite"] = None
            results["chunks"] = None
        problems = chain.verify_results(mine, expected, baseline=baseline,
                                        same_record_layer=True)
        self.assertTrue(any("adult_count" in p for p in problems))
        self.assertTrue(any("events_sqlite" in p for p in problems))
        self.assertTrue(any("chunks" in p for p in problems))

    def test_world_digest_mismatch_fails_when_record_layer_differs(self):
        expected = chain.expected_meta(index=1, **BASE_KW)
        baseline = make_results(world_digest="8" * 64)
        problems = chain.verify_results(make_results(), expected,
                                        baseline=baseline,
                                        same_record_layer=False)
        self.assertTrue(any("world_digest" in p for p in problems))

    def test_world_digest_missing_fails_when_record_layer_differs(self):
        expected = chain.expected_meta(index=1, **BASE_KW)
        baseline = make_results()
        del baseline["world_digest"]
        problems = chain.verify_results(make_results(), expected,
                                        baseline=baseline,
                                        same_record_layer=False)
        self.assertTrue(any("world_digest" in p for p in problems))

    def test_hashes_required_when_record_layer_same(self):
        expected = chain.expected_meta(index=1, **BASE_KW)
        baseline = make_results(final_checkpoint="season-000100-00000000",
                                events_sha="e" * 64, chunks_sha="f" * 64)
        problems = chain.verify_results(make_results(), expected,
                                        baseline=baseline,
                                        same_record_layer=True)
        self.assertTrue(any("final_checkpoint" in p for p in problems))
        self.assertTrue(any("events_sqlite" in p for p in problems))
        self.assertTrue(any("chunks" in p for p in problems))


class ContinuationHandOff(unittest.TestCase):
    def setUp(self):
        self.prev_results = make_results()
        self.prev_bundle = make_bundle()
        self.expected2 = chain.expected_meta(index=2, **BASE_KW)
        self.expected2 = chain.expected_continuation(
            self.expected2, self.prev_results, self.prev_bundle)
        self.seg2 = make_results(
            run_name="base-s2", mode="continue",
            extra_args="--structural-evolution", sf_off=False,
            expect="season-000100-ef7a460b",
            source_artifact="sim-run-bundle-base-s1",
            source_run_id="50040229906",
            adults=1369, minors=687, sol=5610.13,
            final_checkpoint="season-000200-a6294acb", period=200)

    def test_expect_is_mechanically_derived(self):
        nxt = chain.next_expect(self.prev_results, self.prev_bundle)
        self.assertEqual(nxt, {
            "expect_checkpoint": "season-000100-ef7a460b",
            "source_bundle_artifact": "sim-run-bundle-base-s1",
            "source_bundle_run_id": "50040229906",
        })
        self.assertEqual(self.expected2["expect_checkpoint"],
                         nxt["expect_checkpoint"])
        # Continuation registration carries no year-zero flags / sf_off.
        self.assertEqual(self.expected2["extra_args"], "--structural-evolution")
        self.assertFalse(self.expected2["sf_off"])

    def test_segment2_passes(self):
        self.assertEqual(chain.verify_results(self.seg2, self.expected2), [])

    def test_wrong_expect_checkpoint_stops_chain(self):
        bad = make_results(run_name="base-s2", mode="continue",
                           extra_args="--structural-evolution", sf_off=False,
                           expect="season-000100-deadbeef",
                           source_artifact="sim-run-bundle-base-s1",
                           source_run_id="50040229906")
        self.assertTrue(chain.verify_results(bad, self.expected2))

    def test_year_zero_flag_leak_stops_chain(self):
        bad = make_results(run_name="base-s2", mode="continue",
                           extra_args="--structural-evolution --history-records",
                           sf_off=False, expect="season-000100-ef7a460b",
                           source_artifact="sim-run-bundle-base-s1",
                           source_run_id="50040229906")
        self.assertTrue(chain.verify_results(bad, self.expected2))

    def test_bundle_consistency(self):
        self.assertEqual(
            chain.verify_bundle_consistency(self.seg2,
                                            make_bundle("season-000200-a6294acb")),
            [])
        self.assertTrue(
            chain.verify_bundle_consistency(self.seg2, make_bundle()))


if __name__ == "__main__":
    unittest.main()
