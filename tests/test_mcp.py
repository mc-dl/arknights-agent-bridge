"""MCP server tests: protocol handshake, tool listing, confirm gating."""
import io
import json

from arkbridge import mcp_server


def _call(request):
    return mcp_server.handle(request)


def test_initialize():
    response = _call({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize'})
    assert response['result']['serverInfo']['name'] == 'arknights-agent-bridge'
    assert response['result']['protocolVersion']


def test_tools_list_contains_gated_tools():
    tools = {t['name'] for t in _call({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})['result']['tools']}
    assert {'ark_list_tasks', 'ark_plan_task', 'ark_copilot_run', 'ark_maa_inventory'} <= tools


def test_call_list_tasks():
    response = _call({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
                      'params': {'name': 'ark_list_tasks', 'arguments': {}}})
    text = response['result']['content'][0]['text']
    assert 'doctor' in text


def test_copilot_run_requires_confirm():
    response = _call({'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
                      'params': {'name': 'ark_copilot_run',
                                 'arguments': {'file': 'C:/x.json'}}})
    assert response['error']['code'] == 403


def test_unknown_tool():
    response = _call({'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
                      'params': {'name': 'nope', 'arguments': {}}})
    assert response['error']['code'] == -32602


def test_serve_roundtrip():
    payload = json.dumps({'jsonrpc': '2.0', 'id': 9, 'method': 'ping'}) + '\n'
    out = io.StringIO()
    mcp_server.serve(io.StringIO(payload), out)
    line = out.getvalue().strip()
    assert json.loads(line)['id'] == 9


def test_resume_requires_confirm_when_executing(tmp_path):
    response = _call({'jsonrpc': '2.0', 'id': 6, 'method': 'tools/call',
                      'params': {'name': 'ark_resume_task',
                                 'arguments': {'run': str(tmp_path), 'check_only': False}}})
    assert response['error']['code'] == 403


def test_list_runs_tool():
    response = _call({'jsonrpc': '2.0', 'id': 7, 'method': 'tools/call',
                      'params': {'name': 'ark_list_runs', 'arguments': {}}})
    assert 'runs' in response['result']['content'][0]['text']


def test_evidence_tool_on_missing_dir(tmp_path):
    from arkbridge import mcp_server
    old = mcp_server.RUNS_ROOT
    mcp_server.RUNS_ROOT = tmp_path / 'runs'
    (tmp_path / 'runs').mkdir()
    try:
        response = _call({'jsonrpc': '2.0', 'id': 8, 'method': 'tools/call',
                          'params': {'name': 'ark_evidence',
                                     'arguments': {'run': str(tmp_path / 'nope')}}})
    finally:
        mcp_server.RUNS_ROOT = old
    assert 'error' in response


def test_plan_task_creates_run_dir():
    import tempfile
    from pathlib import Path
    from arkbridge import mcp_server
    with tempfile.TemporaryDirectory() as tmp:
        old = mcp_server.RUNS_ROOT
        mcp_server.RUNS_ROOT = Path(tmp)
        try:
            response = _call({'jsonrpc': '2.0', 'id': 10, 'method': 'tools/call',
                              'params': {'name': 'ark_plan_task',
                                         'arguments': {'task': 'doctor', 'compact': False}}})
        finally:
            mcp_server.RUNS_ROOT = old
    text = response['result']['content'][0]['text']
    assert 'run_id' in text and 'run_dir' in text


def test_show_run_tool(tmp_path):
    from arkbridge import mcp_server, tasks
    result = tasks.run('doctor', {}, tmp_path, execute=False)
    old = mcp_server.RUNS_ROOT
    mcp_server.RUNS_ROOT = tmp_path
    try:
        response = _call({'jsonrpc': '2.0', 'id': 11, 'method': 'tools/call',
                          'params': {'name': 'ark_show_run',
                                     'arguments': {'run': str(tmp_path / result['run_id'])}}})
    finally:
        mcp_server.RUNS_ROOT = old
    text = response['result']['content'][0]['text']
    assert result['run_id'] in text


def test_bool_fields_are_strict(tmp_path):
    response = _call({'jsonrpc': '2.0', 'id': 20, 'method': 'tools/call',
                      'params': {'name': 'ark_run_task',
                                 'arguments': {'task': 'doctor', 'confirm': 'true'}}})
    assert response['error']['code'] == -32602


def test_run_path_must_stay_inside_runs_root(tmp_path):
    from arkbridge import mcp_server
    old = mcp_server.RUNS_ROOT
    mcp_server.RUNS_ROOT = tmp_path / 'runs'
    (tmp_path / 'runs').mkdir()
    try:
        response = _call({'jsonrpc': '2.0', 'id': 21, 'method': 'tools/call',
                          'params': {'name': 'ark_show_run',
                                     'arguments': {'run': str(tmp_path)}}})
    finally:
        mcp_server.RUNS_ROOT = old
    assert response['error']['code'] == 500


def test_copilot_needs_sanity_confirmation():
    response = _call({'jsonrpc': '2.0', 'id': 22, 'method': 'tools/call',
                      'params': {'name': 'ark_copilot_run',
                                 'arguments': {'file': 'C:/x.json', 'confirm': True}}})
    assert response['error']['code'] == 403


def test_run_task_sanity_gate():
    response = _call({'jsonrpc': '2.0', 'id': 12, 'method': 'tools/call',
                      'params': {'name': 'ark_run_task',
                                 'arguments': {'task': 'maa-fight', 'confirm': True,
                                               'params': {'stage': 'OS-8'}}}})
    assert response['error']['code'] == 403


def test_plan_task_preflight_flag():
    response = _call({'jsonrpc': '2.0', 'id': 13, 'method': 'tools/call',
                      'params': {'name': 'ark_plan_task',
                                 'arguments': {'task': 'doctor', 'preflight': True}}})
    text = response['result']['content'][0]['text']
    assert 'preflight' in text


def test_read_only_mode_hides_and_rejects_execution():
    from arkbridge import mcp_server
    listed = mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'},
                               mode='read_only')
    names = {tool['name'] for tool in listed['result']['tools']}
    assert 'ark_run_task' not in names
    assert 'ark_show_run' in names
    rejected = mcp_server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                                  'params': {'name': 'ark_run_task',
                                             'arguments': {'task': 'doctor',
                                                           'confirm': True}}},
                                 mode='read_only')
    assert rejected['error']['code'] == 403


def test_preview_mode_allows_plan_only():
    from arkbridge import mcp_server
    listed = mcp_server.handle({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/list'},
                               mode='preview')
    names = {tool['name'] for tool in listed['result']['tools']}
    assert 'ark_plan_task' in names
    assert 'ark_run_task' not in names


def test_compact_plan_is_small():
    from arkbridge import mcp_server
    result = {'task': 'maa-inventory', 'run_id': 'r1', 'state': 'planned',
              'preflight': {'ok': True}}
    compact = mcp_server._compact(result)
    text = json.dumps(compact, ensure_ascii=False)
    assert len(text.encode('utf-8')) < 200
    assert compact['preflight_ok'] is True


def test_compact_failure_keeps_hint():
    from arkbridge import mcp_server
    compact = mcp_server._compact({'task': 'x', 'state': 'needs_review',
                                   'run_id': 'r', 'hint': 'verify evidence'})
    assert compact['hint'] == 'verify evidence'


def test_briefing_tool_exists():
    from arkbridge import mcp_server
    names = {tool['name'] for tool in mcp_server.TOOLS}
    assert 'ark_briefing' in names


def test_daily_safe_params_rejected():
    response = _call({'jsonrpc': '2.0', 'id': 30, 'method': 'tools/call',
                      'params': {'name': 'ark_run_task',
                                 'arguments': {'task': 'daily-safe',
                                               'params': {'steps': ['maa-fight']},
                                               'confirm': True}}})
    assert response['error']['code'] == 400
