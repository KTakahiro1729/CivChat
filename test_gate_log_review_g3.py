"""Large-review group 3 (pointers 42-45): gate log repair on
resume, corrupt completed records, sequence gaps, and concurrent
appends."""
import json
import multiprocessing
import tempfile
import unittest
from pathlib import Path

import gate_log


def _write(root, rows):
    file = gate_log.path(root)
    file.write_text(''.join(rows), encoding='utf-8')
    return file


def _line(seq, gate='answer', payload=None):
    entry = {'seq': seq, 'period': 0, 'gate': gate, 'context': {},
             'payload': payload if payload is not None else {'seq': seq}}
    return json.dumps(entry, sort_keys=True) + '\n'


class GateLogReviewG3(unittest.TestCase):
    def test_resume_with_same_plan_repairs_torn_tail(self):
        # 42: re-entering the same plan must still truncate a torn
        # tail instead of returning early past the repair.
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan = {'start': 0, 'target': 4}
            self.assertTrue(gate_log.record_plan(root, plan))
            with gate_log.path(root).open('ab') as f:
                f.write(b'{"seq": 1, "gate": "answ')  # torn write
            self.assertTrue(gate_log.record_plan(root, plan))
            entries = gate_log.load(root)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]['gate'], 'plan')

    def test_newline_terminated_corrupt_record_is_not_dropped(self):
        # 43: a corrupt line that ends with a newline is a completed
        # record, not a torn write; append must fail, not truncate it.
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(root, [_line(0), '{"seq": 1, broken\n'])
            before = gate_log.path(root).read_bytes()
            self.assertFalse(gate_log.append(root, 'answer', 0, {}, {}))
            self.assertEqual(gate_log.path(root).read_bytes(), before)
            with self.assertRaises(ValueError):
                gate_log.load(root)

    def test_sequence_gap_is_detected(self):
        # 44: seq 0, 1, 5 must not silently continue at 6.
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(root, [_line(0), _line(1), _line(5)])
            # append() reads only the tail by design (see
            # test_gate_replay's tail-read budget), so the gap is
            # caught on the full read that precedes any replay.
            with self.assertRaises(ValueError):
                gate_log.load(root)

    def test_concurrent_appends_do_not_overwrite(self):
        # 45: parallel appends each land with their own seq.
        def worker(root, count):
            for i in range(count):
                gate_log.append(root, 'answer', i, {}, {'i': i})

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            procs = [multiprocessing.Process(target=worker,
                                             args=(str(root), 25))
                     for _ in range(4)]
            for proc in procs:
                proc.start()
            for proc in procs:
                proc.join(60)
            entries = gate_log.load(root)
            self.assertEqual(len(entries), 100)
            self.assertEqual([e['seq'] for e in entries],
                             list(range(100)))


if __name__ == '__main__':
    unittest.main()
