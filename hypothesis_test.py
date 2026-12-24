"""Score competing institution lifecycle hypotheses against a recorded history.

Judging through a pre-registered spec (evaluate_spec) binds the
observation window to the spec: a spec carrying an
evaluation_window is judged on that window, which is part of its
hashed content, and the report records where the window came
from. Every report also records coverage: when the history's
recorded events end before the horizon, the window is marked
truncated and the numeric scores are withheld (scores is None),
rather than letting the unobserved remainder count as
non-occurrence -- a prediction that would only come true in the
unobserved remainder is not a false positive, and an outcome
there is not a false negative, so no honest tp/fp/fn exists for
the full window.

The judged population is the population whose existence is
recorded at or before the boundary: an institution enters it
only when some event for it is recorded no later than the
boundary. An institution that first appears in the record after
the boundary -- for example one whose first recorded event is
its own dissolution, with no founding event -- is outside the
population on both the outcome side and the n_institutions
count, because whether it existed at the boundary depends on
information the record only reveals later. An institution
already dissolved or merged at or before the boundary is
likewise left out of the n_institutions count: it has already
had its outcome and is not among the cases the predictions
are about. Totals in score_prediction sum every outcome
category for every
hypothesis, so totals from different hypotheses share the same
denominator and an empty prediction is charged with every
observed outcome; the per-category targeted flag and the
targeted_total keep the older targeted-only view available for
the record. Event times are read the same way everywhere in
this module -- occurred_at when the event carries one, period
otherwise -- including the activity history the predictors are
rebuilt from, so the boundary judgment and the inactivity
calculation cannot disagree about when an event happened.

evaluate_spec binds a spec to the code that judges it. The
report records a fingerprint (a hash of the source) of every
predictor actually used; a hypothesis may carry a
predictor_hash in the spec, and then the predictor used must
match it or the evaluation is refused. The spec's evaluation
conditions (agreement_level, evaluation_patterns, data_split,
run_plan, sensitivity) are validated, carried into the report
verbatim, and the ones a single-history judgment can apply are
applied: the evaluation_window binds the window, and a
run_plan whose repetitions is not 1 is refused rather than
silently ignored, because one recorded history cannot be
repeated. A spec that carries a spec_hash is checked against
it inside evaluate_spec itself, so calling evaluate_spec
directly cannot skip the registration check; a spec without a
spec_hash is judged only as an unregistered spec and the
report says so. On the guarantee spec_hash does and does
not give, see experiment_spec's module docstring.
"""

import argparse
import hashlib
import inspect
from collections import defaultdict
from copy import deepcopy
from itertools import combinations
import json

import event_journal
import experiment_spec
import holdout_view


CAVEATS = [
    "Scoring against a single recorded history evaluates explanations or predictions "
    "of that history only and cannot by itself support a general claim.",
    "Institutions within one history are not independent trials. The n_institutions "
    "value counts cases within that history, not experiments.",
]

OUTCOME_KINDS = {
    "institution_dissolved": "dissolved",
    "institution_merged": "merged",
}
ACTIVITY_KINDS = {
    "institution_founded",
    "institution_join",
    "institution_practice",
    "institution_aid",
    "institution_knowledge",
    "institution_license",
    "institution_research_grant",
}


def _event_time(event):
    """The time an event is read at, on both sides of the boundary:
    occurred_at when present, period otherwise -- the same rule
    holdout_view.is_visible applies on the prediction side."""
    return event.get("occurred_at", event["period"])


def _outside_population(events, boundary):
    """Institutions with no event recorded at or before the
    boundary. Their existence at the boundary is not in the
    record the predictions were made from -- an institution whose
    first recorded event is a dissolution after the boundary, with
    no founding event, may or may not have existed at the
    boundary, and counting its outcome would let information
    revealed only later decide the judged population. Such
    institutions are outside the population on both sides."""
    earliest = {}
    for event in events:
        if event.get("institution") is not None:
            institution = event["institution"]
            time = _event_time(event)
            if institution not in earliest or time < earliest[institution]:
                earliest[institution] = time
    return {institution for institution, time in earliest.items()
            if time > boundary}


def _ended_by_boundary(events, boundary):
    """Institutions whose dissolution or merge is recorded at or
    before the boundary. They have already had their outcome,
    so they are not among the cases counted in n_institutions,
    matching the predictors, which never predict an institution
    that has already ended. The event time is read the same
    way as everywhere else in this module."""
    return {event["institution"] for event in events
            if event["kind"] in OUTCOME_KINDS
            and event.get("institution") is not None
            and _event_time(event) <= boundary}


def extract_outcomes(events, boundary, horizon):
    late = _outside_population(events, boundary)
    outcomes = {category: [] for category in OUTCOME_KINDS.values()}
    for event in events:
        category = OUTCOME_KINDS.get(event["kind"])
        if category is not None and boundary < _event_time(event) <= horizon \
                and event["institution"] not in late:
            outcomes[category].append(event["institution"])
    return {category: sorted(ids) for category, ids in outcomes.items()}


def score_prediction(predicted, actual):
    scores = {}
    for category in OUTCOME_KINDS.values():
        predicted_ids = set(predicted.get(category, []))
        actual_ids = set(actual.get(category, []))
        tp = len(predicted_ids & actual_ids)
        scores[category] = {
            "tp": tp,
            "fp": len(predicted_ids - actual_ids),
            "fn": len(actual_ids - predicted_ids),
            "precision": tp / len(predicted_ids) if predicted_ids else None,
            "recall": tp / len(actual_ids) if actual_ids else None,
            # A category the prediction does not address is
            # marked as not targeted. Its misses still count in
            # the total (see below); targeted_total is the sum
            # that excludes them.
            "targeted": category in predicted,
        }
    # The total sums every category for every hypothesis, so
    # totals are comparable across hypotheses: they share the
    # same denominator, and a hypothesis that predicts nothing
    # (or does not address a category) is charged with the
    # observed outcomes it missed. targeted_total keeps the
    # targeted-only sum for the record.
    categories = list(scores.values())
    scores["total"] = {
        key: sum(score[key] for score in categories)
        for key in ("tp", "fp", "fn")
    }
    scores["targeted_total"] = {
        key: sum(score[key] for score in categories if score["targeted"])
        for key in ("tp", "fp", "fn")
    }
    return scores


def evaluate(events, boundary, horizon, hypotheses):
    if horizon <= boundary:
        raise ValueError("horizon must be greater than boundary")
    view = holdout_view.holdout_view(events, boundary)
    outcomes = extract_outcomes(events, boundary, horizon)
    # Coverage is computed before scoring: when the recorded
    # history ends before the horizon, the remainder of the
    # window is unobserved, and scoring the predictions against
    # it would count predictions that could still come true as
    # false positives. In that case the numeric scores are
    # withheld (None) and only the predictions and the outcomes
    # observed so far are reported, marked provisional.
    history_max = max((_event_time(event) for event in events), default=None)
    truncated = history_max is None or history_max < horizon
    results = {}
    for hypothesis in hypotheses:
        prediction = hypothesis["predictor"](deepcopy(view), boundary)
        results[hypothesis["id"]] = {
            "prediction": prediction,
            "scores": None if truncated else score_prediction(prediction, outcomes),
        }
    institutions = {
        event["institution"] for event in events
        if event["kind"].startswith("institution_") and event.get("institution") is not None
    } - _outside_population(events, boundary) \
        - _ended_by_boundary(events, boundary)
    caveats = list(CAVEATS)
    if truncated:
        if history_max is None:
            caveats.append(
                "The recorded history contains no events, so coverage of "
                "the window up to the horizon cannot be confirmed: "
                "numeric scores are withheld and the predictions "
                "are provisional.")
        else:
            caveats.append(
                f"The recorded history ends at period {history_max}, "
                f"before the horizon {horizon}: outcomes in the "
                "unobserved remainder are not evidence of "
                "non-occurrence, so numeric scores are withheld "
                "and the predictions are provisional.")
    return {
        "boundary": boundary,
        "horizon": horizon,
        "outcomes": outcomes,
        "results": results,
        "n_institutions": len(institutions),
        "caveats": caveats,
        "coverage": {
            "history_max_period": history_max,
            "truncated": truncated,
        },
        "provisional": truncated,
    }


def _institution_facts(view_events):
    """Rebuild each institution's state at the boundary from the
    visible events, applied in list order (the recorded order).
    Membership is restored sequentially -- a join adds, a leave
    removes, a later rejoin adds again -- and the founding actor
    counts as a member from the founding event, so the restored
    members are the people actually in the institution at the
    boundary, not a difference of two unordered sets. Dissolution
    and merge events visible in the view mark the institution as
    already ended: it is no longer at risk of the outcome it has
    already had."""
    facts = defaultdict(lambda: {
        "founded_or_joined": False,
        "joins": 0,
        "leaves": 0,
        "members": set(),
        "ever_members": set(),
        "ended": False,
        "last_activity": None,
    })
    for event in view_events:
        kind = event["kind"]
        institution = event.get("institution")
        if institution is None:
            continue
        if kind in OUTCOME_KINDS:
            facts[institution]["ended"] = True
            continue
        if kind not in ACTIVITY_KINDS | {"institution_leave"}:
            continue
        record = facts[institution]
        actor = event.get("actor")
        if kind == "institution_founded":
            record["founded_or_joined"] = True
            if actor is not None:
                record["members"].add(actor)
                record["ever_members"].add(actor)
        elif kind == "institution_join":
            record["founded_or_joined"] = True
            record["joins"] += 1
            if actor is not None:
                record["members"].add(actor)
                record["ever_members"].add(actor)
        elif kind == "institution_leave":
            record["leaves"] += 1
            if actor is not None:
                record["members"].discard(actor)
        if kind in ACTIVITY_KINDS:
            last = record["last_activity"]
            time = _event_time(event)
            if last is None or time > last:
                record["last_activity"] = time
    return facts


def _predict_inactivity(view_events, boundary):
    return {"dissolved": sorted(
        institution for institution, record in _institution_facts(view_events).items()
        if record["founded_or_joined"] and not record["ended"]
        and record["last_activity"] <= boundary - 3
    )}


def _predict_churn(view_events, boundary):
    # Churn reads the restored membership, not the raw join/leave
    # counts: an institution is predicted to dissolve when everyone
    # who ever belonged to it has left. Counting founding members
    # is what makes this a statement about the membership itself --
    # with event counts alone, an institution founded by several
    # people could satisfy joins <= leaves while most of its
    # members were still in it.
    return {"dissolved": sorted(
        institution for institution, record in _institution_facts(view_events).items()
        if record["ever_members"] and not record["members"] and not record["ended"]
    )}


def _predict_overlap_merge(view_events, boundary):
    facts = _institution_facts(view_events)
    absorbed = set()
    for first, second in combinations(sorted(facts), 2):
        if facts[first]["ended"] or facts[second]["ended"]:
            continue
        first_members = facts[first]["members"]
        second_members = facts[second]["members"]
        if len(first_members & second_members) >= 2:
            absorbed.add(first if len(first_members) < len(second_members) else second)
    return {"merged": sorted(absorbed)}


INSTITUTION_PREDICTORS = {
    "inactivity": _predict_inactivity,
    "churn": _predict_churn,
    "overlap_merge": _predict_overlap_merge,
}


def predictor_fingerprint(predictor):
    """A hash identifying the predictor function's source, so a
    report can show exactly which code judged a hypothesis and a
    spec can bind itself to that code with predictor_hash."""
    try:
        source = inspect.getsource(predictor)
    except (OSError, TypeError):
        source = f"{predictor.__module__}.{predictor.__qualname__}"
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def evaluate_spec(spec, events, boundary=None, horizon=None,
                  predictors=None):
    """Judge a history against a pre-registered spec. When the
    spec carries an evaluation_window, that window -- part of the
    hashed content -- is the judgment window: caller-supplied
    values may only repeat it, never override it, so the same
    spec_hash cannot be re-judged on a different window. Specs
    registered before evaluation_window existed fall back to the
    caller's window, and the report records that the window came
    from the caller rather than from the registration.

    The spec is validated here, not only in the file path: a
    spec carrying a spec_hash must match it, so a document
    rewritten after registration is refused on this direct entry
    point too. A spec without a spec_hash is judged as an
    unregistered spec and the report records that. The spec's
    evaluation conditions are carried into the report verbatim;
    a run_plan with repetitions other than 1 is refused, because
    this entry point judges one recorded history and cannot
    honor a repetition count. Each hypothesis is judged by the
    predictor registered under its id, the report records that
    predictor's fingerprint, and a hypothesis carrying a
    predictor_hash in the spec is refused when the predictor
    used does not match it."""
    errors = experiment_spec.validate(
        {k: v for k, v in spec.items() if k != "spec_hash"})
    if errors:
        raise ValueError("Invalid experiment spec: " + "; ".join(errors))
    registered = "spec_hash" in spec
    if registered and not experiment_spec.verify_spec(spec):
        raise ValueError(
            "spec_hash does not match the spec content: the spec "
            "was changed after registration")
    window = spec.get("evaluation_window")
    if window is not None:
        if boundary is not None and boundary != window["boundary"]:
            raise ValueError(
                "boundary does not match the spec's evaluation_window")
        if horizon is not None and horizon != window["horizon"]:
            raise ValueError(
                "horizon does not match the spec's evaluation_window")
        boundary = window["boundary"]
        horizon = window["horizon"]
        window_source = "spec"
    else:
        if boundary is None or horizon is None:
            raise ValueError(
                "boundary and horizon are required when the spec "
                "has no evaluation_window")
        window_source = "caller"
    repetitions = spec["run_plan"]["repetitions"]
    if repetitions != 1:
        raise ValueError(
            "run_plan.repetitions is "
            f"{repetitions}, but evaluate_spec judges a single "
            "recorded history; judge each history separately and "
            "aggregate the reports instead")
    if predictors is None:
        predictors = INSTITUTION_PREDICTORS
    by_id = {item["id"]: item for item in spec["hypotheses"]}
    statements = {identifier: item["statement"]
                  for identifier, item in by_id.items()}
    missing = sorted(statements.keys() - predictors.keys())
    if missing:
        raise ValueError("No registered predictor for: " + ", ".join(missing))
    fingerprints = {}
    for identifier, item in by_id.items():
        fingerprint = predictor_fingerprint(predictors[identifier])
        expected = item.get("predictor_hash")
        if expected is not None and expected != fingerprint:
            raise ValueError(
                f"predictor for {identifier} does not match the "
                "spec's predictor_hash")
        fingerprints[identifier] = fingerprint
    hypotheses = [{"id": identifier, "predictor": predictors[identifier]}
                  for identifier in statements]
    report = evaluate(events, boundary, horizon, hypotheses)
    report["spec_hash"] = experiment_spec.spec_hash(spec)
    report["spec_verified"] = registered
    if not registered:
        report["caveats"] = report["caveats"] + [
            "This spec carries no spec_hash, so it was judged as "
            "an unregistered spec: nothing ties this report to a "
            "registration made before the judgment."]
    report["statements"] = statements
    report["predictor_fingerprints"] = fingerprints
    report["evaluation_conditions"] = {
        key: deepcopy(spec[key]) for key in
        ("agreement_level", "evaluation_patterns", "data_split",
         "run_plan", "sensitivity")
    }
    report["evaluation_window"] = {
        "boundary": boundary,
        "horizon": horizon,
        "source": window_source,
    }
    return report


def _load_events(root):
    events = event_journal.query(root, limit=10**9)["events"]
    return sorted(events, key=lambda event: event["id"])


def run_spec_file(spec_path, root, boundary=None, horizon=None):
    # One load, verified and judged as the same document: the
    # file is not read again between the check and the judgment.
    spec = experiment_spec.load_verified(spec_path)
    return evaluate_spec(spec, _load_events(root), boundary, horizon)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root")
    parser.add_argument("--boundary", type=int)
    parser.add_argument("--horizon", type=int)
    parser.add_argument("--spec")
    args = parser.parse_args()
    if args.spec is not None:
        report = run_spec_file(args.spec, args.root, args.boundary, args.horizon)
    else:
        if args.boundary is None or args.horizon is None:
            parser.error("--boundary and --horizon are required "
                         "without --spec")
        hypotheses = [{"id": identifier, "predictor": predictor}
                      for identifier, predictor in INSTITUTION_PREDICTORS.items()]
        report = evaluate(_load_events(args.root), args.boundary, args.horizon, hypotheses)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
