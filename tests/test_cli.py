import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from arkbridge.__main__ import main
from arkbridge.trace import save_trace


class CliTest(unittest.TestCase):
    def test_api_requires_opt_in_before_capture_or_network(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(['ask', 'test', '--screenshot'])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out.getvalue())['error'], 'api_opt_in_required')

    def test_tool_listing_is_offline(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(['tools'])
        self.assertEqual(code, 0)
        names = [x['function']['name'] for x in json.loads(out.getvalue())]
        self.assertIn('plan_mastery', names)
        self.assertNotIn('execute_verified_action', names)

    def test_trace_excludes_provider_reasoning_and_base64(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = {'status': 'completed', 'executed': False, 'messages': [
                {'role': 'assistant', 'reasoning_content': 'private-opaque-field', 'content': 'answer'},
                {'role': 'user', 'content': [{'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,abc'}}]}]}
            path = save_trace(Path(tmp), result, [])
            text = path.read_text(encoding='utf-8')
            self.assertNotIn('private-opaque-field', text)
            self.assertNotIn('base64,abc', text)
            record = json.loads(text)
            self.assertFalse(record['training_ready'])
            self.assertIn('answer', text)


if __name__ == '__main__':
    unittest.main()
