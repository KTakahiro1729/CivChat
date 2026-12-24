"""Synthetic-history tests for competing institution hypotheses."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import unittest.mock

import experiment_spec
import hypothesis_test
from hypothesis_test import (CAVEATS, INSTITUTION_PREDICTORS, evaluate,
                             evaluate_spec, extract_outcomes,
                             predictor_fingerprint, score_prediction)


def event(identifier, period, kind, institution, **fields):
    return dict(id=identifier, period=period, kind="institution_" + kind,
                institution=institution, **fields)


def hypothesis(identifier):
    return {"id": identifier, "predictor": INSTITUTION_PREDICTORS[identifier]}


class HypothesisTest(unittest.TestCase):
    def test_outcomes_are_sorted_and_within_window(self):
        events = [
            event(1, 9, "merged", "early"),
            event(2, 10, "dissolved", "boundary"),
            event(3, 11, "dissolved", "z"),
            event(4, 11, "merged", "y"),
            event(5, 12, "dissolved", "a"),
            event(6, 12, "merged", "b"),
            event(7, 13, "merged", "late"),
            # The judged institutions are recorded as existing
            # before the boundary; "early", "boundary" and "late"
            # deliberately have no such record in the window.
            event(8, 5, "founded", "z"),
            event(9, 5, "founded", "y"),
            event(10, 5, "founded", "a"),
            event(11, 5, "founded", "b"),
        ]
        self.assertEqual(extract_outcomes(events, 10, 12), {
            "dissolved": ["a", "z"], "merged": ["b", "y"],
        })

    def test_predictors_only_receive_visible_events(self):
        events = [
            event(1, 7, "founded", "quiet"),
            event(2, 11, "practice", "quiet"),
            event(3, 10, "aid", "quiet", occurred_at=12),
            event(4, 10, "research_grant", "quiet", resolved_at=11),
        ]
        received = []

        def spy(view, boundary):
            self.assertEqual(boundary, 10)
            received.extend(view)
            return {}

        report = evaluate(events, 10, 12, [
            hypothesis("inactivity"), {"id": "spy", "predictor": spy},
        ])
        self.assertEqual(report["results"]["inactivity"]["prediction"]["dissolved"], ["quiet"])
        self.assertEqual([item["id"] for item in received], [1, 4])
        self.assertTrue(all(item.get("occurred_at", item["period"]) <= 10 for item in received))
        self.assertTrue(received[1]["provisional"])
        self.assertNotIn("institution", received[1])
        self.assertEqual(events[3]["institution"], "quiet")

    def test_simultaneous_scoring_and_caveats(self):
        events = [
            event(1, 5, "founded", "a"),
            event(2, 6, "join", "b", actor="member"),
            event(3, 8, "leave", "b", actor="member"),
            event(4, 9, "founded", "c"),
            event(5, 11, "dissolved", "a"),
            event(6, 12, "dissolved", "c"),
            event(7, 12, "merged", "d"),
        ]
        report = evaluate(events, 10, 12, [hypothesis("inactivity"), hypothesis("churn")])
        inactivity = report["results"]["inactivity"]["scores"]
        self.assertEqual(inactivity["dissolved"], {
            "tp": 1, "fp": 1, "fn": 1, "precision": 0.5, "recall": 0.5,
            "targeted": True,
        })
        self.assertEqual(inactivity["merged"], {
            "tp": 0, "fp": 0, "fn": 0, "precision": None, "recall": None,
            "targeted": False,
        })
        # "d" first appears in the record at its merge, after
        # the boundary, so it is outside the judged population
        # (see n_institutions below) and its merge is not an
        # outcome here.
        self.assertEqual(inactivity["total"], {"tp": 1, "fp": 1, "fn": 1})
        self.assertEqual(inactivity["targeted_total"], {"tp": 1, "fp": 1, "fn": 1})
        self.assertEqual(report["results"]["churn"]["prediction"]["dissolved"], ["b"])
        self.assertEqual(report["n_institutions"], 3)
        self.assertEqual(report["caveats"], CAVEATS)
        self.assertTrue(any("single recorded history" in caveat and "general claim" in caveat
                            for caveat in CAVEATS))
        self.assertTrue(any("not independent trials" in caveat and "not experiments" in caveat
                            for caveat in CAVEATS))

    def test_spec_integration(self):
        spec = {
            "version": 1,
            "kind": "verification",
            "question": "Which institutions dissolve?",
            "hypotheses": [
                {"id": "inactivity", "statement": "Inactive institutions dissolve.",
                 "predictions": ["An inactive institution dissolves."], "free_parameters": []},
                {"id": "churn", "statement": "Member departures predict dissolution.",
                 "predictions": ["An institution with high churn dissolves."], "free_parameters": []},
            ],
            "agreement_level": "L1",
            "evaluation_patterns": ["Compare predicted and observed closures."],
            "data_split": {
                "tuning": "None", "selection": "None",
                "final": "Periods 11–12", "disclosure": "One synthetic history",
            },
            "run_plan": {
                "conditions": ["Recorded history"], "seed_selection": "Fixed history",
                "stopping_rule": "Stop at period 12", "repetitions": 1,
            },
            "sensitivity": {"variables": [{"name": "boundary", "range": "9–10"}]},
        }
        with TemporaryDirectory() as directory:
            path = Path(directory) / "spec.json"
            digest = experiment_spec.create(path, spec)
            loaded = experiment_spec.load(path)

        report = evaluate_spec(loaded, [event(1, 7, "founded", "a")], 10, 12)
        self.assertEqual(report["spec_hash"], digest)
        self.assertEqual(set(report["results"]), {"inactivity", "churn"})
        self.assertEqual(report["statements"], {
            item["id"]: item["statement"] for item in spec["hypotheses"]
        })
        with self.assertRaisesRegex(ValueError, "churn.*inactivity"):
            evaluate_spec(loaded, [], 10, 12, predictors={})

    def test_window_must_exceed_boundary(self):
        with self.assertRaisesRegex(ValueError, "horizon"):
            evaluate([], 12, 12, [hypothesis("inactivity")])
        with self.assertRaisesRegex(ValueError, "horizon"):
            evaluate([], 12, 11, [hypothesis("inactivity")])

    def test_coverage_marks_truncated_history_provisional(self):
        events = [event(1, 5, "founded", "a"),
                  event(2, 11, "dissolved", "a")]
        boundary = 10
        full_horizon = 11
        later_horizon = 12
        report = evaluate(events, boundary, later_horizon,
                          [hypothesis("inactivity")])
        self.assertEqual(report["coverage"],
                         {"history_max_period": 11, "truncated": True})
        self.assertTrue(report["provisional"])
        self.assertTrue(any("unobserved remainder" in caveat
                            for caveat in report["caveats"]))
        full = evaluate(events, boundary, full_horizon,
                        [hypothesis("inactivity")])
        self.assertEqual(full["coverage"],
                         {"history_max_period": 11, "truncated": False})
        self.assertFalse(full["provisional"])
        self.assertEqual(full["caveats"], CAVEATS)
        empty = evaluate([], boundary, later_horizon,
                         [hypothesis("inactivity")])
        self.assertEqual(empty["coverage"],
                         {"history_max_period": None, "truncated": True})
        self.assertTrue(empty["provisional"])

    def test_spec_window_binds_the_judgment(self):
        spec = {
            "version": 1,
            "kind": "verification",
            "question": "Which institutions dissolve?",
            "hypotheses": [
                {"id": "inactivity", "statement": "Inactive institutions dissolve.",
                 "predictions": ["An inactive institution dissolves."],
                 "free_parameters": []},
            ],
            "agreement_level": "L1",
            "evaluation_patterns": ["Compare predicted and observed closures."],
            "data_split": {
                "tuning": "None", "selection": "None",
                "final": "Periods 11-12", "disclosure": "One synthetic history",
            },
            "run_plan": {
                "conditions": ["Recorded history"], "seed_selection": "Fixed history",
                "stopping_rule": "Stop at period 12", "repetitions": 1,
            },
            "sensitivity": {"variables": [{"name": "boundary", "range": "9-10"}]},
            "evaluation_window": {"boundary": 10, "horizon": 12},
        }
        self.assertEqual(experiment_spec.validate(spec), [])
        with TemporaryDirectory() as directory:
            path = Path(directory) / "spec.json"
            digest = experiment_spec.create(path, spec)
            loaded = experiment_spec.load(path)
        events = [event(1, 7, "founded", "a"),
                  event(2, 12, "dissolved", "a")]
        report = evaluate_spec(loaded, events)
        self.assertEqual(report["spec_hash"], digest)
        self.assertEqual(report["evaluation_window"],
                         {"boundary": 10, "horizon": 12, "source": "spec"})
        self.assertEqual(report["boundary"], 10)
        self.assertEqual(report["horizon"], 12)
        boundary = 10
        horizon = 12
        repeated = evaluate_spec(loaded, events, boundary, horizon)
        self.assertEqual(repeated["evaluation_window"]["source"], "spec")
        with self.assertRaisesRegex(ValueError, "evaluation_window"):
            evaluate_spec(loaded, events, 9, 12)
        with self.assertRaisesRegex(ValueError, "evaluation_window"):
            evaluate_spec(loaded, events, 10, 13)

    def test_caller_window_is_recorded_as_such(self):
        spec = {
            "version": 1,
            "kind": "verification",
            "question": "Which institutions dissolve?",
            "hypotheses": [
                {"id": "inactivity", "statement": "Inactive institutions dissolve.",
                 "predictions": ["An inactive institution dissolves."],
                 "free_parameters": []},
            ],
            "agreement_level": "L1",
            "evaluation_patterns": ["Compare predicted and observed closures."],
            "data_split": {
                "tuning": "None", "selection": "None",
                "final": "Periods 11-12", "disclosure": "One synthetic history",
            },
            "run_plan": {
                "conditions": ["Recorded history"], "seed_selection": "Fixed history",
                "stopping_rule": "Stop at period 12", "repetitions": 1,
            },
            "sensitivity": {"variables": [{"name": "boundary", "range": "9-10"}]},
        }
        report = evaluate_spec(spec, [event(1, 7, "founded", "a")], 10, 12)
        self.assertEqual(report["evaluation_window"],
                         {"boundary": 10, "horizon": 12, "source": "caller"})
        with self.assertRaisesRegex(ValueError, "required"):
            evaluate_spec(spec, [])

    def test_already_ended_institutions_are_not_predicted(self):
        events = [
            event(1, 3, "founded", "gone"),
            event(2, 5, "dissolved", "gone"),
            event(3, 3, "founded", "absorbed"),
            event(4, 6, "merged", "absorbed"),
            event(5, 3, "founded", "quiet"),
        ]
        report = evaluate(events, 10, 12, [
            hypothesis("inactivity"), hypothesis("churn"),
            hypothesis("overlap_merge"),
        ])
        self.assertEqual(
            report["results"]["inactivity"]["prediction"]["dissolved"], ["quiet"])
        self.assertEqual(
            report["results"]["churn"]["prediction"]["dissolved"], [])
        self.assertEqual(
            report["results"]["overlap_merge"]["prediction"]["merged"], [])
        # Only "quiet" is still there at the boundary, so it is
        # the only institution counted.
        self.assertEqual(report["n_institutions"], 1)

    def test_n_institutions_excludes_institutions_ended_by_boundary(self):
        # An institution dissolved or merged at or before the
        # boundary has already had its outcome and is not
        # counted, the same way the predictors never predict it.
        # The end is read at occurred_at when present, like
        # every other event time in the module.
        events = [
            event(1, 1, "founded", "gone"),
            event(2, 2, "dissolved", "gone"),
            event(3, 3, "founded", "absorbed"),
            event(4, 10, "merged", "absorbed"),
            event(5, 4, "founded", "ended_early"),
            event(6, 12, "dissolved", "ended_early", occurred_at=9),
            event(7, 4, "founded", "ends_later"),
            event(8, 9, "dissolved", "ends_later", occurred_at=11),
            event(9, 3, "founded", "alive"),
            event(10, 12, "dissolved", "alive"),
            event(11, 11, "founded", "late"),
        ]
        report = evaluate(events, 10, 12, [hypothesis("inactivity")])
        self.assertEqual(report["n_institutions"], 2)
        self.assertEqual(report["outcomes"], {
            "dissolved": ["alive", "ends_later"], "merged": [],
        })

    def test_membership_restoration_handles_rejoin_and_founders(self):
        events = [
            event(1, 4, "founded", "alpha", actor="one"),
            event(2, 5, "join", "alpha", actor="two"),
            event(3, 6, "leave", "alpha", actor="two"),
            event(4, 7, "join", "alpha", actor="two"),
            event(5, 4, "founded", "beta", actor="one"),
            event(6, 5, "join", "beta", actor="two"),
            event(7, 5, "join", "beta", actor="three"),
        ]
        report = evaluate(events, 10, 12, [hypothesis("overlap_merge")])
        # alpha's restored members are {one, two}: the rejoin puts
        # "two" back in, and the founder "one" was a member from
        # the founding event. alpha (2 members) is the smaller of
        # the pair sharing both members with beta (3 members).
        self.assertEqual(
            report["results"]["overlap_merge"]["prediction"]["merged"], ["alpha"])

    def test_churn_reads_restored_membership_not_event_counts(self):
        events = [
            event(1, 4, "founded", "crowded", actor="one"),
            event(2, 5, "join", "crowded", actor="two"),
            event(3, 5, "join", "crowded", actor="three"),
            event(4, 6, "leave", "crowded", actor="two"),
            event(5, 6, "leave", "crowded", actor="three"),
            event(6, 4, "founded", "emptied", actor="five"),
            event(7, 6, "leave", "emptied", actor="five"),
        ]
        report = evaluate(events, 10, 12, [hypothesis("churn")])
        # crowded's join and leave counts balance (2 <= 2), which
        # the raw-count condition would mark, but its founder is
        # still a member; emptied lost its only member and is
        # marked.
        self.assertEqual(
            report["results"]["churn"]["prediction"]["dissolved"], ["emptied"])

    def test_institutions_founded_after_boundary_are_outside_the_population(self):
        events = [
            event(1, 5, "founded", "old"),
            event(2, 11, "founded", "late"),
            event(3, 12, "dissolved", "late"),
            event(4, 12, "dissolved", "old"),
        ]
        self.assertEqual(extract_outcomes(events, 10, 12), {
            "dissolved": ["old"], "merged": [],
        })
        report = evaluate(events, 10, 12, [hypothesis("inactivity")])
        self.assertEqual(report["n_institutions"], 1)
        self.assertEqual(
            report["results"]["inactivity"]["scores"]["dissolved"]["fn"], 0)

    def test_outcomes_use_occurred_at_like_the_prediction_side(self):
        events = [
            event(1, 5, "founded", "a"),
            event(2, 13, "dissolved", "a", occurred_at=12),
            event(3, 5, "founded", "b"),
            event(4, 11, "dissolved", "b", occurred_at=13),
        ]
        self.assertEqual(extract_outcomes(events, 10, 12), {
            "dissolved": ["a"], "merged": [],
        })

    def test_overlap_merge_predicts_smaller_institution(self):
        events = [
            event(1, 6, "join", "small", actor="one"),
            event(2, 6, "join", "small", actor="two"),
            event(3, 6, "join", "large", actor="one"),
            event(4, 6, "join", "large", actor="two"),
            event(5, 6, "join", "large", actor="three"),
        ]
        report = evaluate(events, 10, 12, [hypothesis("overlap_merge")])
        self.assertEqual(report["results"]["overlap_merge"]["prediction"]["merged"], ["small"])

    # --- Regression tests for the large-review group 1 findings ---

    def _spec(self, **overrides):
        spec = {
            "version": 1,
            "kind": "verification",
            "question": "Which institutions dissolve?",
            "hypotheses": [
                {"id": "inactivity", "statement": "Inactive institutions dissolve.",
                 "predictions": ["An inactive institution dissolves."],
                 "free_parameters": []},
            ],
            "agreement_level": "L1",
            "evaluation_patterns": ["Compare predicted and observed closures."],
            "data_split": {
                "tuning": "None", "selection": "None",
                "final": "Periods 11-12", "disclosure": "One synthetic history",
            },
            "run_plan": {
                "conditions": ["Recorded history"], "seed_selection": "Fixed history",
                "stopping_rule": "Stop at period 12", "repetitions": 1,
            },
            "sensitivity": {"variables": [{"name": "boundary", "range": "9-10"}]},
        }
        spec.update(overrides)
        return spec

    def test_truncated_window_withholds_numeric_scores(self):
        # Finding 1: the history ends at period 11 but the horizon
        # is 12. The prediction for "a" might still come true in
        # the unobserved remainder, so it must not be counted as a
        # false positive: no numeric scores are reported at all.
        events = [
            event(1, 5, "founded", "a"),
            event(2, 11, "practice", "b"),
            event(3, 5, "founded", "b"),
            event(4, 9, "practice", "b"),
        ]
        report = evaluate(events, 10, 12, [hypothesis("inactivity")])
        self.assertTrue(report["provisional"])
        self.assertIsNone(report["results"]["inactivity"]["scores"])
        self.assertEqual(
            report["results"]["inactivity"]["prediction"]["dissolved"], ["a"])

    def test_population_requires_existence_recorded_by_boundary(self):
        # Finding 2: "ghost" has no founding event and first
        # appears at its own dissolution after the boundary, so
        # its outcome is outside the judged population. "membered"
        # has no founding event either, but its membership is
        # recorded before the boundary, so it stays in.
        events = [
            event(1, 12, "dissolved", "ghost"),
            event(2, 6, "join", "membered", actor="one"),
            event(3, 12, "dissolved", "membered"),
            event(4, 5, "founded", "old"),
            event(5, 12, "dissolved", "old"),
        ]
        self.assertEqual(extract_outcomes(events, 10, 12), {
            "dissolved": ["membered", "old"], "merged": [],
        })
        report = evaluate(events, 10, 12, [hypothesis("inactivity")])
        self.assertEqual(report["n_institutions"], 2)

    def test_totals_share_a_denominator_across_hypotheses(self):
        # Finding 3: totals sum every category, so a hypothesis
        # targeting only "dissolved" and one targeting only
        # "merged" are compared on the same outcomes, and an
        # empty prediction is charged with every observed outcome.
        actual = {"dissolved": ["a"], "merged": ["b"]}
        only_dissolved = score_prediction({"dissolved": ["a"]}, actual)
        only_merged = score_prediction({"merged": ["b"]}, actual)
        self.assertEqual(only_dissolved["total"], {"tp": 1, "fp": 0, "fn": 1})
        self.assertEqual(only_merged["total"], {"tp": 1, "fp": 0, "fn": 1})
        self.assertEqual(only_dissolved["targeted_total"],
                         {"tp": 1, "fp": 0, "fn": 0})
        empty = score_prediction({}, actual)
        self.assertEqual(empty["total"], {"tp": 0, "fp": 0, "fn": 2})

    def test_last_activity_uses_occurred_at(self):
        # Finding 4: the practice event is recorded at period 9
        # but occurred at period 6. The inactivity calculation
        # must read it at 6 (the unified event time), so the
        # institution counts as inactive since period 6.
        events = [
            event(1, 5, "founded", "a"),
            event(2, 9, "practice", "a", occurred_at=6),
        ]
        report = evaluate(events, 10, 12, [hypothesis("inactivity")])
        self.assertEqual(
            report["results"]["inactivity"]["prediction"]["dissolved"], ["a"])

    def test_predictor_hash_binds_the_predictor(self):
        # Finding 96: a spec can bind a hypothesis to the exact
        # predictor code by fingerprint. The registered predictor
        # passes; a substituted function for the same id is
        # refused, and without a registered hash the substitution
        # is at least visible in the report's fingerprints.
        spec = self._spec()
        spec["hypotheses"][0]["predictor_hash"] = predictor_fingerprint(
            INSTITUTION_PREDICTORS["inactivity"])
        events = [event(1, 7, "founded", "a"),
                  event(2, 12, "dissolved", "a")]
        report = evaluate_spec(spec, events, 10, 12)
        self.assertEqual(report["predictor_fingerprints"]["inactivity"],
                         spec["hypotheses"][0]["predictor_hash"])

        def substitute(view, boundary):
            return {"dissolved": []}

        with self.assertRaisesRegex(ValueError, "predictor_hash"):
            evaluate_spec(spec, events, 10, 12,
                          predictors={"inactivity": substitute})
        unbound = evaluate_spec(self._spec(), events, 10, 12,
                                predictors={"inactivity": substitute})
        self.assertNotEqual(unbound["predictor_fingerprints"]["inactivity"],
                            predictor_fingerprint(
                                INSTITUTION_PREDICTORS["inactivity"]))

    def test_evaluation_conditions_are_carried_and_applied(self):
        # Finding 97: the spec's evaluation conditions are
        # validated and carried into the report, and a repetition
        # count a single history cannot honor is refused instead
        # of silently ignored.
        spec = self._spec()
        events = [event(1, 7, "founded", "a"),
                  event(2, 12, "dissolved", "a")]
        report = evaluate_spec(spec, events, 10, 12)
        for key in ("agreement_level", "evaluation_patterns",
                    "data_split", "run_plan", "sensitivity"):
            self.assertEqual(report["evaluation_conditions"][key], spec[key])
        spec["run_plan"] = dict(spec["run_plan"], repetitions=3)
        with self.assertRaisesRegex(ValueError, "repetitions"):
            evaluate_spec(spec, events, 10, 12)

    def test_direct_evaluate_spec_verifies_the_stored_hash(self):
        # Finding 98: calling evaluate_spec directly cannot skip
        # the registration check -- a spec whose content no longer
        # matches its spec_hash is refused. A spec with no hash is
        # judged only as an unregistered spec, and says so.
        spec = self._spec()
        events = [event(1, 7, "founded", "a"),
                  event(2, 12, "dissolved", "a")]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "spec.json"
            experiment_spec.create(path, spec)
            loaded = experiment_spec.load(path)
        report = evaluate_spec(loaded, events, 10, 12)
        self.assertTrue(report["spec_verified"])
        loaded["question"] = "Rewritten after registration"
        with self.assertRaisesRegex(ValueError, "spec_hash"):
            evaluate_spec(loaded, events, 10, 12)
        unregistered = evaluate_spec(spec, events, 10, 12)
        self.assertFalse(unregistered["spec_verified"])
        self.assertTrue(any("unregistered" in caveat
                            for caveat in unregistered["caveats"]))

    def test_run_spec_file_loads_the_spec_once(self):
        # Finding 99: verification and judging use one and the
        # same load of the spec file.
        spec = self._spec(evaluation_window={"boundary": 10, "horizon": 12})
        with TemporaryDirectory() as directory:
            path = Path(directory) / "spec.json"
            experiment_spec.create(path, spec)
            loads = []
            real_load = experiment_spec.load

            def counting_load(load_path):
                loads.append(load_path)
                return real_load(load_path)

            original = hypothesis_test._load_events
            hypothesis_test._load_events = lambda root: []
            try:
                with unittest.mock.patch.object(
                        experiment_spec, "load", counting_load):
                    hypothesis_test.run_spec_file(str(path), directory)
            finally:
                hypothesis_test._load_events = original
        self.assertEqual(len(loads), 1)

    def test_load_verified_rejects_a_tampered_spec(self):
        # Finding 99 (experiment_spec side): the single-load
        # verified reader returns the verified document and
        # refuses a tampered one.
        spec = self._spec()
        with TemporaryDirectory() as directory:
            path = Path(directory) / "spec.json"
            digest = experiment_spec.create(path, spec)
            loaded = experiment_spec.load_verified(path)
            self.assertEqual(loaded["spec_hash"], digest)
            stored = experiment_spec.load(path)
            stored["question"] = "Changed"
            path.write_text(__import__("json").dumps(stored),
                            encoding="utf-8")
            with self.assertRaises(ValueError):
                experiment_spec.load_verified(path)


if __name__ == "__main__":
    unittest.main()
