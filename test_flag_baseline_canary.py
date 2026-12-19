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


if __name__ == '__main__':
    unittest.main()
