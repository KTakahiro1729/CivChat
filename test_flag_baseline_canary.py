"""Canary-set invariants for tools/flag_baseline.py (plan 3.9, case C).

The gate runs only CANARY_CONFIGS; the full set runs on a schedule.
These tests pin the shape of that split without running any config:
the canary set must be a strict subset of CONFIGS, must contain the
base and all_on anchors, must be composite-heavy (every non-anchor
member combines at least two feature flags, which is where
interference would show up), and the --canary/--only selection must
resolve to exactly the intended names.
"""
import importlib.util
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location(
    'flag_baseline', BASE / 'tools' / 'flag_baseline.py')
fb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fb)


class CanarySetTest(unittest.TestCase):
    def test_canary_is_strict_subset_of_configs(self):
        self.assertTrue(set(fb.CANARY_CONFIGS) <= set(fb.CONFIG_NAMES))
        self.assertLess(len(fb.CANARY_CONFIGS), len(fb.CONFIG_NAMES))
        self.assertEqual(len(fb.CANARY_CONFIGS),
                         len(set(fb.CANARY_CONFIGS)))

    def test_canary_anchors(self):
        self.assertIn('base', fb.CANARY_CONFIGS)
        self.assertIn('all_on', fb.CANARY_CONFIGS)

    def test_canary_members_are_composites(self):
        argv_by_name = dict(fb.CONFIGS)
        for name in fb.CANARY_CONFIGS:
            if name in ('base', 'all_on'):
                continue
            flags = [a for a in argv_by_name[name]
                     if a.startswith('--') and a != '--experimental']
            self.assertGreaterEqual(
                len(flags), 2, f'{name} is not a composite config')

    def test_parse_only(self):
        self.assertIsNone(fb.parse_only(['check']))
        self.assertEqual(fb.parse_only(['check', '--canary']),
                         set(fb.CANARY_CONFIGS))
        self.assertEqual(
            fb.parse_only(['check', '--canary', '--only', 'prices, media']),
            set(fb.CANARY_CONFIGS) | {'prices', 'media'})
        self.assertEqual(fb.parse_only(['check', '--only', 'prices']),
                         {'prices'})


def _row(name, world='w', events='e', kinds=None):
    return dict(name=name, argv=[], period=4, gate='annual_review',
                world_digest=world, events_digest=events, event_count=10,
                event_kind_counts={'birth': 3} if kinds is None else kinds,
                seconds=1.0)


class SelectiveRecordTest(unittest.TestCase):
    """F-02: a selective record must recompute every config and
    refuse when a config outside --only no longer matches the golden."""

    def _run_record(self, computed, golden, only):
        import json as _json
        import tempfile
        import unittest.mock as mock
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        golden_path = Path(tmp.name) / 'golden.json'
        golden_path.write_text(_json.dumps(golden), encoding='utf-8')
        before = golden_path.read_text(encoding='utf-8')
        with mock.patch.object(fb, 'compute_all',
                               return_value=computed) as compute, \
                mock.patch.object(fb, 'GOLDEN', golden_path):
            rc = fb.do_record(only)
        return rc, compute, golden_path, before

    def test_selective_record_recomputes_all_configs(self):
        names = fb.CONFIG_NAMES
        computed = [_row(n, world=f'w-{n}', kinds={'birth': 3, 'x': 1})
                    for n in names]
        golden = [dict(r) for r in computed]
        rc, compute, golden_path, _before = self._run_record(
            computed, golden, {'base'})
        self.assertEqual(rc, 0)
        compute.assert_called_once_with(None)

    def test_selective_record_refuses_out_of_scope_change(self):
        names = fb.CONFIG_NAMES
        computed = [_row(n, world=f'w-{n}', kinds={'birth': 3, 'x': 1})
                    for n in names]
        golden = [dict(r) for r in computed]
        other = next(n for n in names if n != 'base')
        golden_row = next(r for r in golden if r['name'] == other)
        golden_row['world_digest'] = 'stale'
        rc, compute, golden_path, before = self._run_record(
            computed, golden, {'base'})
        self.assertEqual(rc, 1)
        self.assertEqual(golden_path.read_text(encoding='utf-8'), before)


class EngagementTest(unittest.TestCase):
    """F-11: a row identical to base shows no engagement evidence."""

    def test_identical_to_base_is_a_problem(self):
        rows = [_row('base'), _row('some_flag')]
        problems = fb.engagement_problems(rows, 'test')
        self.assertEqual(len(problems), 1)
        self.assertIn('some_flag', problems[0])

    def test_different_row_is_not_a_problem(self):
        rows = [_row('base'),
                _row('some_flag', world='other', kinds={'birth': 4})]
        self.assertEqual(fb.engagement_problems(rows, 'test'), [])

    def test_known_no_difference_exception(self):
        rows = [_row('base'), _row('annual_review_on')]
        self.assertEqual(fb.engagement_problems(rows, 'test'), [])

    def test_missing_kind_counts_is_a_problem(self):
        rows = [_row('base'), _row('some_flag', world='other', kinds={})]
        problems = fb.engagement_problems(rows, 'test')
        self.assertEqual(len(problems), 1)


if __name__ == '__main__':
    unittest.main()
