import inspect
import tempfile
import unittest
from pathlib import Path
import chat,engine as e
class Test(unittest.TestCase):
    def setUp(self):
        self.w=e.init(40001)
        e.step(self.w)
        self.q=self.w['requests'][0]
    def test_guard(self):
        self.w['money'][self.q['actor']]=0
        self.assertEqual(chat.decide(self.w,self.q,None)['choice'],'hold')
    def test_rule(self):
        d=chat.decide(self.w,self.q,None)
        self.assertIn(d['source'],('guard','rule'))
        self.assertEqual(d['votes'],[])
        self.assertIn(d['choice'],d['allowed'])
    def test_no_external_inference(self):
        with self.assertRaises(ValueError):
            chat.decide(self.w,self.q,1)
    def test_replay_default_is_not_a_missing_file(self):
        src=inspect.getsource(chat.main)
        self.assertNotIn('examples/choices.json',src)
        self.assertNotIn('examples',src)
    def test_commit_writes_checkpoint_and_latest(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            chat.commit(root,self.w,None,[])
            self.assertEqual((root/'LATEST').read_text(), 'season-%06d'%self.w['period'])
            self.assertTrue((root/('season-%06d'%self.w['period'])/'world.json').is_file())
            src=inspect.getsource(chat.commit)
            self.assertIn('fsync',src)
