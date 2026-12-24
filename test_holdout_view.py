import tempfile
import unittest
from unittest.mock import patch

from holdout_view import holdout_view, is_visible, load_view, project_event


class HoldoutViewTests(unittest.TestCase):
    def setUp(self):
        self.event = {"id": 1, "period": 4, "kind": "request", "meaning": {"text": "ask"}}
        self.boundary = 5

    def test_future_period_is_excluded(self):
        self.assertIsNone(project_event(dict(self.event, period=6), self.boundary))

    def test_occurred_at_takes_priority_in_both_directions(self):
        self.assertTrue(is_visible(dict(self.event, period=6, occurred_at=5), self.boundary))
        self.assertFalse(is_visible(dict(self.event, occurred_at=6), self.boundary))

    def test_future_availability_is_excluded(self):
        self.assertIsNone(project_event(dict(self.event, available_at=6), self.boundary))

    def test_future_resolution_or_effective_date_produces_provisional_projection(self):
        for key in ("resolved_at", "effective_from"):
            with self.subTest(key=key):
                event = dict(self.event, actor="A", occurred_at=4, available_at=5, name="N")
                event[key] = 6
                original = event.copy()
                self.assertEqual(
                    project_event(event, self.boundary),
                    {
                        "id": 1, "period": 4, "kind": "request", "actor": "A",
                        "occurred_at": 4, "available_at": 5, "provisional": True,
                    },
                )
                self.assertEqual(event, original)

    def test_resolved_event_returns_full_deep_copy(self):
        event = dict(self.event, resolved_at=4)
        result = project_event(event, self.boundary)
        self.assertEqual(result, event)
        self.assertIsNot(result, event)
        self.assertIsNot(result["meaning"], event["meaning"])
        result["meaning"]["text"] = "changed"
        self.assertEqual(event["meaning"], {"text": "ask"})

    def test_unanswered_request_is_visible_in_full(self):
        self.assertEqual(project_event(self.event, self.boundary), self.event)

    def test_boundary_is_inclusive(self):
        event = dict(
            self.event, period=5, occurred_at=5, available_at=5, resolved_at=5, effective_from=5
        )
        self.assertTrue(is_visible(event, self.boundary))
        self.assertEqual(project_event(event, self.boundary), event)
        self.assertTrue(is_visible(dict(self.event, period=5), self.boundary))

    def test_view_preserves_input_order(self):
        later_id = dict(self.event, id=3)
        hidden = dict(self.event, id=2, period=6)
        self.assertEqual(
            holdout_view([later_id, hidden, self.event], self.boundary),
            [later_id, self.event],
        )

    def test_load_view_without_journal(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(load_view(root, self.boundary), [])

    def test_load_view_streams_in_id_order_and_filters(self):
        later_id = dict(self.event, id=3)
        events = [self.event, dict(self.event, id=2, period=6), later_id]
        with patch("holdout_view.event_journal.iter_events", return_value=iter(events)) as stream:
            self.assertEqual(load_view("root", self.boundary, kind="request", limit=3),
                             [self.event, later_id])
        stream.assert_called_once_with("root")

    def test_load_view_future_events_do_not_push_out_earlier_ones(self):
        # Review 91: with more than `limit` events after the boundary,
        # events at or before the boundary must still be returned.
        future = [dict(self.event, id=i, period=99) for i in range(2, 12)]
        events = [self.event, *future]
        with patch("holdout_view.event_journal.iter_events", return_value=iter(events)):
            self.assertEqual(load_view("root", self.boundary, limit=3), [self.event])

    def test_load_view_limit_counts_visible_events_and_kind_filters(self):
        other = dict(self.event, id=2, kind="other")
        third = dict(self.event, id=3)
        events = [self.event, other, third]
        with patch("holdout_view.event_journal.iter_events", return_value=iter(events)):
            self.assertEqual(load_view("root", self.boundary, kind="request", limit=1),
                             [self.event])

    def test_invalid_time_values_raise_value_error(self):
        for key in ("period", "occurred_at", "available_at", "resolved_at", "effective_from"):
            for value in (True, "4", 4.0, None):
                with self.subTest(key=key, value=value):
                    with self.assertRaises(ValueError):
                        project_event(dict(self.event, **{key: value}), self.boundary)

    def test_missing_occurrence_time_raises_value_error(self):
        with self.assertRaises(ValueError):
            is_visible({"id": 1, "kind": "request"}, self.boundary)


if __name__ == "__main__":
    unittest.main()
