"""MCP end-to-end: spawn the real stdio server and call a tool over pipes."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run_mcp(requests, timeout=60):
    payload = ''.join(json.dumps(r) + '\n' for r in requests)
    proc = subprocess.run([sys.executable, '-m', 'arkbridge.mcp'], input=payload,
                          capture_output=True, text=True, encoding='utf-8', errors='replace',
                          cwd=str(ROOT), timeout=timeout)
    lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    return proc, lines


def test_initialize_and_list_tools_over_stdio():
    proc, lines = _run_mcp([
        {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize'},
        {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
    ])
    assert proc.returncode == 0, proc.stderr
    by_id = {line['id']: line for line in lines}
    assert by_id[1]['result']['serverInfo']['name'] == 'arknights-agent-bridge'
    tools = {t['name'] for t in by_id[2]['result']['tools']}
    assert 'ark_list_tasks' in tools and 'ark_plan_task' in tools


def test_tools_call_list_tasks_over_stdio():
    proc, lines = _run_mcp([
        {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
         'params': {'name': 'ark_list_tasks', 'arguments': {}}},
    ])
    assert proc.returncode == 0, proc.stderr
    text = lines[0]['result']['content'][0]['text']
    assert 'copilot-run' in text


def test_confirm_gate_over_stdio():
    proc, lines = _run_mcp([
        {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
         'params': {'name': 'ark_copilot_run', 'arguments': {'file': 'C:/nope.json'}}},
    ])
    assert proc.returncode == 0, proc.stderr
    assert lines[0]['error']['code'] == 403
