"""Compile-stage answering (gate_compile) and the gemini-api backend.

The model is replaced by a fake backend; no network and no simulation
advance happens here. The world fixture is the smallest shape
batch_creation.apply reads before validation, with apply itself mocked
where publication is not the subject.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import gate_compile
import local_llm


CANDIDATE = {'name': '粉挽きの技術習得', 'idea': '知り合いの粉挽きのもとへ通う。',
             'circumstances': '農作業の傍らで思い立った。'}


def request(rid, candidate):
    return {'id': rid, 'status': 'pending', 'actor': '09', 'period': 4,
            'view': {},
            'candidate_selection': {'candidates': [candidate],
                                    'selected_index': 0}}


class FakeBackend:
    def __init__(self, replies):
        self.replies = list(replies)
        self.records = []
        self.prompts = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def chat(self, messages, schema=None, max_tokens=2048, temperature=0.8):
        self.prompts.append(messages[0]['content'])
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        self.records.append({'usage': {'totalTokenCount': 10}})
        return reply


class GateCompileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def world(self, requests):
        return {'period': 4, 'request': {'subject': {'id': requests[0]['id']}},
                'requests': requests, 'residual_log': []}

    def test_rule_answer_preserves_candidate(self):
        w = self.world([request('37:N1', CANDIDATE)])
        backend = FakeBackend([json.dumps(
            {'rule': {'mode': 'habit', 'activity': 'learn',
                      'hours': 3, 'cents': 0}})])
        with patch('gate_compile.batch_creation.apply',
                   return_value={'processed': 1}) as apply:
            out = gate_compile.auto_compile(self.root, w, None, backend)
        answers = apply.call_args[0][3]
        self.assertEqual(answers['37:N1']['answer'], CANDIDATE)
        self.assertEqual(answers['37:N1']['rule']['mode'], 'habit')
        self.assertEqual(out['stats'][0]['kind'], 'habit')
        self.assertFalse(out['stats'][0]['fallback'])
        self.assertIn('粉挽きの技術習得', backend.prompts[0])
        log = json.loads((self.root / 'gate_answers_log.jsonl').read_text())
        self.assertEqual(log['answers']['37:N1']['answer'], CANDIDATE)

    def test_no_idea_is_deferred_without_a_model_call(self):
        w = self.world([request('37:N2', {'no_idea': '材料が結びつかなかった'})])
        backend = FakeBackend([])
        with patch('gate_compile.batch_creation.apply',
                   return_value={'processed': 1}) as apply:
            out = gate_compile.auto_compile(self.root, w, None, backend)
        self.assertEqual(apply.call_args[0][3],
                         {'37:N2': {'defer': '材料が結びつかなかった'}})
        self.assertEqual(out['stats'][0]['kind'], 'defer')

    def test_invalid_replies_become_counted_record_only(self):
        w = self.world([request('37:N3', CANDIDATE)])
        backend = FakeBackend(['not json', '{"rule": {"mode": "lab"}}'])
        with patch('gate_compile.batch_creation.apply',
                   return_value={'processed': 1}) as apply:
            out = gate_compile.auto_compile(self.root, w, None, backend)
        row = apply.call_args[0][3]['37:N3']
        self.assertIn('record_only', row)
        self.assertTrue(out['stats'][0]['fallback'])

    def test_transport_failure_raises_and_publishes_nothing(self):
        w = self.world([request('37:N4', CANDIDATE)])
        backend = FakeBackend([ValueError('status=429 quota'),
                               ValueError('status=429 quota')])
        with patch('gate_compile.batch_creation.apply') as apply, \
                patch('gate_compile.residuals.record_failed_batch'):
            with self.assertRaises(RuntimeError):
                gate_compile.auto_compile(self.root, w, None, backend)
        apply.assert_not_called()

    def test_no_gate_returns_none(self):
        self.assertIsNone(gate_compile.auto_compile(
            self.root, {'period': 4, 'request': None, 'requests': []},
            None, FakeBackend([])))


class GeminiApiBackendTest(unittest.TestCase):
    def cfg(self):
        return local_llm.resolve_config(source='gemini-api')

    def test_missing_key_is_a_clear_error(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                local_llm.check_available(self.cfg())

    def test_chat_posts_with_key_header_and_parses_text(self):
        captured = {}

        class Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return json.dumps({
                    'candidates': [{'content': {'parts': [
                        {'text': '[{"no_idea": "x"}]'}]}}],
                    'usageMetadata': {'totalTokenCount': 42}}).encode()

        class Opener:
            def open(self, req, timeout=None):
                captured['url'] = req.full_url
                captured['key'] = req.headers.get('X-goog-api-key')
                captured['body'] = json.loads(req.data)
                return Response()

        with patch.dict(os.environ, {'GEMINI_API_KEY': 'test-key'}), \
                patch('local_llm.urllib.request.build_opener',
                      return_value=Opener()):
            backend = local_llm.GeminiApiBackend(self.cfg())
            text = backend.chat([{'role': 'user', 'content': 'prompt'}])
        self.assertEqual(text, '[{"no_idea": "x"}]')
        self.assertIn('gemini-3.1-flash-lite:generateContent',
                      captured['url'])
        self.assertEqual(captured['key'], 'test-key')
        self.assertEqual(backend.records[0]['usage']['totalTokenCount'], 42)
        self.assertNotIn('test-key', json.dumps(backend.records))

    def test_http_error_raises_with_status(self):
        import io
        import urllib.error

        class Opener:
            def open(self, req, timeout=None):
                raise urllib.error.HTTPError(
                    req.full_url, 429, 'quota', {},
                    io.BytesIO(b'{"error": "RESOURCE_EXHAUSTED"}'))

        with patch.dict(os.environ, {'GEMINI_API_KEY': 'test-key'}), \
                patch('local_llm.urllib.request.build_opener',
                      return_value=Opener()):
            backend = local_llm.GeminiApiBackend(self.cfg())
            with self.assertRaises(ValueError) as ctx:
                backend.chat([{'role': 'user', 'content': 'prompt'}])
        self.assertIn('429', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
