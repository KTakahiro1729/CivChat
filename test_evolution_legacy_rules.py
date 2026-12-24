"""Finding 103: a schema-2 rule file saved before the
labour-action removal carries labour settlement subjects of the
form {'hours', 'action'}. The current validation accepts only
{'hours'}, so without a load-time migration such a saved rule
can no longer be loaded at all -- its institution's rules would
be unreadable after the specification change. evolution.load_rule
migrates the loaded copy (dropping the never-read 'action'
field, keeping 'hours' exactly); the file and its recorded
sha256 are untouched.
"""
import hashlib
import json
import unittest
from pathlib import Path

import evolution


def rule_spec(subject):
    return {'schema': 2, 'rules': [{
        'id': 'r1', 'selector': 'origin',
        'effects': [{'op': 'cash_loan', 'cents': 100, 'term': 2,
                     'denomination': 'labor', 'subject': subject}],
        'outcome': {'effect': 0, 'minimum': 1}}]}


class LegacyLabourSubject(unittest.TestCase):
    RID = '999:T103LEGACY'

    def setUp(self):
        self.path = evolution.path_for(self.RID).with_suffix('.json')
        self.addCleanup(lambda: self.path.exists()
                        and self.path.unlink())

    def write_rule(self, subject):
        self.path.write_text(json.dumps(rule_spec(subject)))
        return hashlib.sha256(self.path.read_bytes()).hexdigest()

    def test_old_subject_loads_and_hash_still_verifies(self):
        digest = self.write_rule({'hours': 2, 'action': 'work'})
        rec = {'id': self.RID, 'module': self.path.name,
               'sha256': digest}
        mod, loaded_digest = evolution.load_rule(rec)
        self.assertEqual(loaded_digest, digest)
        self.assertEqual(mod.schema, 2)
        self.assertTrue(mod.self_test())

    def test_current_subject_loads_unchanged(self):
        digest = self.write_rule({'hours': 3})
        rec = {'id': self.RID, 'module': self.path.name,
               'sha256': digest}
        mod, _ = evolution.load_rule(rec)
        self.assertTrue(mod.self_test())

    def test_other_subject_shapes_still_rejected(self):
        self.write_rule({'hours': 2, 'action': 'work', 'extra': 1})
        rec = {'id': self.RID, 'module': self.path.name}
        with self.assertRaises(ValueError):
            evolution.load_rule(rec)


if __name__ == '__main__':
    unittest.main()
