import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import chunk_storage as storage
import fast_storage


class FastStorageNonFinite(unittest.TestCase):
    def test_nan_and_infinity_rejected(self):
        for value in (float('nan'), float('inf'), float('-inf')):
            with self.assertRaises(ValueError):
                fast_storage.dumps({'x': value})
            with self.assertRaises(ValueError):
                fast_storage.dumps([value])
            with self.assertRaises(ValueError):
                fast_storage.dumps({value: 'k'})


class ReportReadsChunkedCheckpoint(unittest.TestCase):
    def test_report_reads_current_checkpoint_format(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'run'
            folder = root / 'season-000001-aaaa'
            folder.mkdir(parents=True)
            world = {'year': 1, 'period': 4,
                     'events': [{'id': 1, 'period': 1, 'kind': 'birth'}],
                     'annual_counts': {'1': {'birth': 1}}}
            storage.write_parts(folder / 'world.json',
                                [fast_storage.dumps(world)])
            self.assertFalse((folder / 'world.json').is_file())
            out = subprocess.run(
                [sys.executable, 'report.py', str(folder / 'world.json'), '1'],
                capture_output=True, text=True,
                cwd=Path(__file__).resolve().parent)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn('第1年', out.stdout)
            self.assertIn('birth', out.stdout)


if __name__ == '__main__':
    unittest.main()
