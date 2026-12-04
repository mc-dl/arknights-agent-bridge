import copy
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from arkbridge.agent import Agent, propose_ui
from arkbridge.model import ModelClient, ModelConfig, ModelError


class FakeBridge:
    def __init__(self, root):
        self.root, self.calls = root, []

    def schemas(self):
        return [{'type': 'function', 'function': {'name': name, 'description': name,
                 'parameters': {'type': 'object', 'properties': {}}}}
                for name in ('search_knowledge', 'observe_game', 'get_task_state', 'shell')]

    def call(self, name, args):
        self.calls.append((name, args))
        if name == 'observe_game':
            return {'observation_id': 'o1'}
        return {'matches': ['skill fact']}

    def image_path(self, oid):
        return self.root / 'frame.png'


class ReplayClient:
    def __init__(self, replies):
        self.replies, self.requests = iter(replies), []

    def complete(self, messages, tools=None):
        self.requests.append(copy.deepcopy({'messages': messages, 'tools': tools}))
        return next(self.replies)


class AgentTest(unittest.TestCase):
    def test_tool_history_preserves_reasoning_and_rejects_shell(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = FakeBridge(Path(tmp))
            client = ReplayClient([
                {'role': 'assistant', 'content': None, 'reasoning_content': 'provider opaque field',
                 'tool_calls': [
                     {'id': 'a', 'type': 'function', 'function': {'name': 'search_knowledge', 'arguments': '{"query":"星熊"}'}},
                     {'id': 'b', 'type': 'function', 'function': {'name': 'shell', 'arguments': '{"cmd":"anything"}'}}]},
                {'role': 'assistant', 'content': '答案'}])
            result = Agent(client, bridge, max_rounds=3).run('查询星熊')
            self.assertEqual(result['answer'], '答案')
            history = client.requests[1]['messages']
            self.assertEqual(history[2]['reasoning_content'], 'provider opaque field')
            self.assertEqual(history[3]['tool_call_id'], 'a')
            self.assertEqual(history[4]['tool_call_id'], 'b')
            self.assertIn('error', json.loads(history[4]['content']))
            self.assertEqual(bridge.calls, [('search_knowledge', {'query': '星熊'})])
            self.assertNotIn('shell', [s['function']['name'] for s in client.requests[0]['tools']])

    def test_observation_attaches_image_without_executing_proposal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'frame.png').write_bytes(b'\x89PNG\r\n\x1a\nfixture')
            bridge = FakeBridge(root)
            client = ReplayClient([{'role': 'assistant', 'content': '{"type":"click","point":[1,2]}'}])
            out = Agent(client, bridge).run('看截图', attach_observation=True)
            self.assertEqual(bridge.calls, [('observe_game', {})])
            self.assertTrue(client.requests[0]['messages'][1]['content'][1]['image_url']['url'].startswith('data:image/png;base64,'))
            self.assertEqual(out['status'], 'completed')
            self.assertFalse(out['executed'])

    def test_round_limit_and_invalid_tool_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = FakeBridge(Path(tmp))
            reply = {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'x', 'type': 'function', 'function': {'name': 'get_task_state', 'arguments': '[]'}}]}
            client = ReplayClient([reply])
            out = Agent(client, bridge, max_rounds=1).run('state')
            self.assertEqual(out['status'], 'max_rounds')
            self.assertEqual(bridge.calls, [])
            self.assertIn('error', json.loads(out['messages'][-1]['content']))

    def test_tool_observation_image_follows_all_tool_replies(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'frame.png').write_bytes(b'\x89PNG\r\n\x1a\nfixture')
            bridge = FakeBridge(root)
            client = ReplayClient([
                {'role': 'assistant', 'content': None, 'tool_calls': [
                    {'id': 'o', 'type': 'function', 'function': {'name': 'observe_game', 'arguments': '{}'}},
                    {'id': 's', 'type': 'function', 'function': {'name': 'get_task_state', 'arguments': '{}'}}]},
                {'role': 'assistant', 'content': '看到了'}])
            Agent(client, bridge).run('观察')
            history = client.requests[1]['messages']
            self.assertEqual([m['role'] for m in history[-3:]], ['tool', 'tool', 'user'])
            self.assertIn('o1', history[-1]['content'][0]['text'])
            self.assertTrue(history[-1]['content'][1]['image_url']['url'].startswith('data:image/png;base64,'))

    def test_tool_observation_unreadable_image_has_sanitized_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = FakeBridge(Path(tmp) / 'private-path')
            client = ReplayClient([
                {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'o', 'type': 'function', 'function': {'name': 'observe_game', 'arguments': '{}'}}]},
                {'role': 'assistant', 'content': '截图不可用'}])
            Agent(client, bridge).run('观察')
            history = client.requests[1]['messages']
            self.assertEqual(json.loads(history[-2]['content'])['image_attachment_error'], 'observation_image_unavailable')
            self.assertNotIn('private-path', json.dumps(history))

    def test_tool_limit_does_not_execute_over_limit_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge = FakeBridge(Path(tmp))
            calls = [{'id': str(i), 'type': 'function', 'function': {'name': 'get_task_state', 'arguments': '{}'}} for i in range(3)]
            out = Agent(ReplayClient([{'role': 'assistant', 'tool_calls': calls}]), bridge, max_tool_calls=1).run('state')
            self.assertEqual(len(bridge.calls), 1)
            self.assertEqual(out['status'], 'tool_call_limit')
            self.assertEqual([json.loads(m['content']).get('error') for m in out['messages'][-2:]], ['tool_call_limit_reached', 'tool_call_limit_reached'])

    def test_provider_finish_reason_prevents_false_completion_or_tool_execution(self):
        class MetadataClient:
            def __init__(self, reason):
                self.reason = reason
            def complete(self, *args, **kwargs):
                self.last_response_metadata = {'finish_reason': self.reason}
                return {'role': 'assistant', 'content': 'partial', 'tool_calls': [
                    {'id': 'x', 'type': 'function', 'function': {'name': 'get_task_state', 'arguments': '{}'}}]}
        for reason, expected in [('length', 'incomplete'), ('content_filter', 'content_filtered'), ('stop', 'provider_error'), ('unexpected', 'provider_error')]:
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as tmp:
                bridge = FakeBridge(Path(tmp))
                result = Agent(MetadataClient(reason), bridge).run('fixture')
                self.assertEqual(result['status'], expected)
                self.assertEqual(bridge.calls, [])

    def test_tool_calls_reason_without_calls_is_provider_error(self):
        client = ReplayClient([{'role': 'assistant', 'content': 'not completed'}])
        client.last_response_metadata = {'finish_reason': 'tool_calls'}
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(Agent(client, FakeBridge(Path(tmp))).run('fixture')['status'], 'provider_error')

    def test_vision_proposal_rejects_nonfinite_and_outside_bbox_point(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'frame.png'
            path.write_bytes(b'\x89PNG\r\n\x1a\nfixture')
            client = ReplayClient([{'role': 'assistant', 'content': '{"point":[900,900],"bbox":[1,2,3,4],"coordinate_space":"image_0_1000"}'}])
            result = propose_ui(client, path, '按钮')
            self.assertFalse(result['found'])
            self.assertFalse(result['executed'])

    def test_vision_valid_proposal_is_not_executed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'frame.png'
            path.write_bytes(b'\x89PNG\r\n\x1a\nfixture')
            client = ReplayClient([{'role': 'assistant', 'content': '```json\n{"point":[10,20],"coordinate_space":"image_0_1000"}\n```'}])
            result = propose_ui(client, path, '按钮')
            self.assertTrue(result['found'])
            self.assertTrue(result['proposal_only'])
            self.assertFalse(result['executed'])

    def test_vision_rejects_complete_json_if_provider_did_not_finish_normally(self):
        for reason in ('length', 'content_filter', 'tool_calls', None):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'frame.png'
                path.write_bytes(b'\x89PNG\r\n\x1a\nfixture')
                client = ReplayClient([{'role': 'assistant', 'content': '{"point":[10,20],"coordinate_space":"image_0_1000"}'}])
                client.last_response_metadata = {'finish_reason': reason}
                result = propose_ui(client, path, '按钮')
                self.assertFalse(result['found'])
                self.assertFalse(result['executed'])
                self.assertEqual(result['error'], 'vision_response_not_complete')


class ModelTest(unittest.TestCase):
    def test_no_api_without_explicit_opt_in(self):
        client = ModelClient(ModelConfig(api_key_env='ARK_TEST_KEY'))
        with self.assertRaises(PermissionError):
            client.complete([{'role': 'user', 'content': 'x'}])

    def test_http_compatible_payload_image_and_env_secret(self):
        received = []
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append((self.path, self.headers.get('Authorization'), json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                body = json.dumps({'choices': [{'message': {'role': 'assistant', 'content': 'ok', 'reasoning_content': 'opaque'}, 'finish_reason': 'stop'}]}).encode()
                self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
            def log_message(self, *args):
                pass
        server = HTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            cfg = ModelConfig(base_url=f'http://127.0.0.1:{server.server_port}/v1', model_id='local-vl', api_key_env='ARK_TEST_KEY')
            with patch.dict(os.environ, {'ARK_TEST_KEY': 'test-secret'}):
                client = ModelClient(cfg, allow_api=True)
                result = client.complete([{'role': 'user', 'content': 'x'}], tools=[])
            self.assertEqual(result['reasoning_content'], 'opaque')
            self.assertEqual(client.last_response_metadata, {'finish_reason': 'stop'})
            self.assertNotIn('finish_reason', result)
            self.assertEqual(received[0][0], '/v1/chat/completions')
            self.assertEqual(received[0][1], 'Bearer test-secret')
            self.assertEqual(received[0][2]['model'], 'local-vl')
            self.assertNotIn('test-secret', repr(cfg))
        finally:
            server.shutdown(); server.server_close(); thread.join()

    def test_redirect_never_forwards_authorization_or_follows_target(self):
        received = []
        class Sink(BaseHTTPRequestHandler):
            def do_GET(self):
                received.append(self.headers.get('Authorization'))
                body = b'{"choices":[{"message":{"role":"assistant","content":"bad"}}]}'
                self.send_response(200); self.end_headers(); self.wfile.write(body)
            def log_message(self, *args): pass
        sink = HTTPServer(('127.0.0.1', 0), Sink)
        class Redirect(BaseHTTPRequestHandler):
            def do_POST(self):
                self.send_response(302)
                self.send_header('Location', f'http://127.0.0.1:{sink.server_port}/target')
                self.end_headers()
            def log_message(self, *args): pass
        origin = HTTPServer(('127.0.0.1', 0), Redirect)
        threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in (origin, sink)]
        for t in threads: t.start()
        try:
            cfg = ModelConfig(base_url=f'http://127.0.0.1:{origin.server_port}', api_key_env='ARK_TEST_KEY')
            with patch.dict(os.environ, {'ARK_TEST_KEY': 'fixture-secret'}):
                with self.assertRaises(ModelError):
                    ModelClient(cfg, allow_api=True).complete([{'role': 'user', 'content': 'fixture'}])
            self.assertEqual(received, [])
        finally:
            for s in (origin, sink): s.shutdown(); s.server_close()
            for t in threads: t.join()


if __name__ == '__main__':
    unittest.main()
