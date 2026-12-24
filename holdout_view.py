"""Read-only, time-bounded projections of event history.

Projections are deep copies: nothing a reader does to a
projected event can reach back into the recorded history.

Visibility is decided by occurred_at (falling back to period)
and available_at. An event carrying no available_at is treated
as available at the boundary, so the future-information block
is only as complete as the producers' registration of
available_at -- that dependency is a property of this layer,
not something the projection can check from the event alone.
"""

import argparse
from copy import deepcopy
import json

import event_journal


_TIME_KEYS = ("period", "occurred_at", "available_at", "resolved_at", "effective_from")
_PROVISIONAL_KEYS = ("id", "period", "kind", "actor", "occurred_at", "available_at")


def is_visible(event, boundary) -> bool:
    for key in _TIME_KEYS:
        if key in event:
            value = event[key]
            if not isinstance(value, int) or isinstance(value, bool):
                raise ValueError(f"{key} must be an int")

    occurred = event.get("occurred_at", event.get("period"))
    if occurred is None:
        raise ValueError("event must have occurred_at or period")
    return occurred <= boundary and event.get("available_at", boundary) <= boundary


def project_event(event, boundary) -> dict | None:
    if not is_visible(event, boundary):
        return None

    if (
        event.get("resolved_at", boundary) > boundary
        or event.get("effective_from", boundary) > boundary
    ):
        projected = {key: deepcopy(event[key]) for key in _PROVISIONAL_KEYS if key in event}
        projected["provisional"] = True
        return projected

    return deepcopy(event)


def holdout_view(events, boundary) -> list:
    projected_events = []
    for event in events:
        projected = project_event(event, boundary)
        if projected is not None:
            projected_events.append(projected)
    return projected_events


def load_view(root, boundary, kind=None, limit=100000) -> list:
    # Stream the journal in ascending id order and apply the boundary
    # while collecting, so the result depends only on events at or
    # before the boundary. Asking the journal for the newest `limit`
    # events first (the previous form) let events after the boundary
    # push every earlier event out of the window once more than
    # `limit` later events existed. The limit counts projected
    # (visible) events, and iteration stops once it is reached.
    if limit <= 0:
        return []
    projected_events = []
    try:
        events = event_journal.iter_events(root)
        for event in events:
            if kind is not None and event.get("kind") != kind:
                continue
            projected = project_event(event, boundary)
            if projected is not None:
                projected_events.append(projected)
                if len(projected_events) >= limit:
                    break
    except FileNotFoundError:
        # Explicit choice of this caller: a run with no journal has
        # an empty view. The common reader itself raises on a
        # missing journal (review 78), so this empty result is
        # decided here, not inherited from the reader. A journal
        # that disappears after yielding events is not empty.
        if projected_events:
            raise
        return []
    return projected_events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root")
    parser.add_argument("boundary", type=int)
    parser.add_argument("--kind")
    args = parser.parse_args()
    print(json.dumps(load_view(args.root, args.boundary, kind=args.kind), ensure_ascii=False))


if __name__ == "__main__":
    main()
