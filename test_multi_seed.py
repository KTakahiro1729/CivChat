import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import experiment_spec
import multi_seed


class MultiSeedTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.path = Path(workspace.name) / 'spec.json'
        self.work_root = Path(workspace.name) / 'runs'
        self.spec = {
            'version': 1,
            'kind': 'verification',
            'question': 'Does the population remain positive?',
            'hypotheses': [{
                'id': 'h1', 'statement': 'Population persists',
                'predictions': ['Positive population'], 'free_parameters': [],
            }],
            'agreement_level': 'L1',
            'evaluation_patterns': ['Population'],
            'data_split': dict(tuning='A', selection='B', final='C', disclosure='D'),
            'run_plan': {
                'conditions': ['比較', 'baseline'],
                'seed_selection': 'Fixed seeds',
                'repetitions': 2,
                'stopping_rule': 'One year',
            },
            'sensitivity': {'variables': [{'name': 'seed', 'range': '3 to 7'}]},
        }

    def test_matrix_order(self):
        self.assertEqual(multi_seed.build_matrix(self.spec, [7, 3]), [
            {'condition': '比較', 'seed': 7, 'entry_id': '比較#7'},
            {'condition': '比較', 'seed': 3, 'entry_id': '比較#3'},
            {'condition': 'baseline', 'seed': 7, 'entry_id': 'baseline#7'},
            {'condition': 'baseline', 'seed': 3, 'entry_id': 'baseline#3'},
        ])

    def test_matrix_repetition_count(self):
        with self.assertRaises(ValueError):
            multi_seed.build_matrix(self.spec, [7])

    def test_matrix_duplicate_seeds(self):
        with self.assertRaises(ValueError):
            multi_seed.build_matrix(self.spec, [7, 7])

    def test_load_spec(self):
        digest = experiment_spec.create(self.path, self.spec)
        self.assertEqual(multi_seed.load_spec(self.path), dict(self.spec, spec_hash=digest))

    def test_load_tampered_spec(self):
        digest = experiment_spec.create(self.path, self.spec)
        tampered = dict(self.spec, question='Changed', spec_hash=digest)
        self.path.write_text(json.dumps(tampered), encoding='utf-8')
        with self.assertRaises(ValueError):
            multi_seed.load_spec(self.path)

    def test_execute_and_digest(self):
        digest = experiment_spec.create(self.path, self.spec)

        def fake_runner(entry, years, work_root):
            self.assertEqual(work_root, self.work_root)
            return dict(condition=entry['condition'], seed=entry['seed'], years=years,
                        final_period=years * 4, adults=5, minors=2, median_cash=1.5,
                        events_total=9)

        aggregate = multi_seed.execute(self.path, [7, 3], 2, self.work_root, fake_runner)
        results = [
            dict(condition=condition, seed=seed, years=2, final_period=8,
                 adults=5, minors=2, median_cash=1.5, events_total=9)
            for condition in ('比較', 'baseline')
            for seed in (7, 3)
        ]
        self.assertEqual(aggregate, {
            'spec_hash': digest,
            'seed_selection': 'Fixed seeds',
            'configuration': multi_seed.CONFIGURATION,
            'results': results,
        })
        canonical = json.dumps(results, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
        expected_digest = hashlib.sha256(canonical.encode('utf-8')).hexdigest()
        self.assertEqual(multi_seed.aggregate_digest(aggregate), expected_digest)
        self.assertEqual(multi_seed.aggregate_digest(dict(aggregate, spec_hash='other')),
                         expected_digest)

    def test_unimplemented_condition_raises(self):
        # F-05: a non-baseline condition must not silently run baseline.
        with self.assertRaises(ValueError):
            multi_seed.condition_settings('比較')
        self.assertEqual(multi_seed.condition_settings('baseline'),
                         dict(adaptive_phase='adaptive',
                              development_cycle='off'))

    def test_execute_real_entry(self):
        self.spec['run_plan'].update(conditions=['baseline'], repetitions=1)
        experiment_spec.create(self.path, self.spec)
        aggregate = multi_seed.execute(self.path, [7], 1, self.work_root)
        result, = aggregate['results']
        self.assertEqual(result['final_period'], 4)
        for key in ('adults', 'minors'):
            self.assertIs(type(result[key]), int)
            self.assertGreater(result[key], 0)
        self.assertEqual(list(self.work_root.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
