"""Minimal MCP (Model Context Protocol) stdio server for the task layer.

Speaks newline-delimited JSON-RPC 2.0 on stdin/stdout, so any MCP-capable agent
(Claude Desktop, Cursor, DSH, custom harnesses) can call the tasks as tools.

Run::

    python -m arkbridge.mcp            # or: python ark.py mcp

Supported methods: ``initialize``, ``tools/list``, ``tools/call``, ``ping``.

Safety: mutating tools require an explicit ``confirm: true`` argument and are
otherwise rejected with an explanatory error. Dry-run is the default.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from . import tasks as tasklib

SERVER_INFO = {'name': 'arknights-agent-bridge', 'version': '0.1.0'}
RUNS_ROOT = tasklib.REPO_ROOT / 'data' / 'runs'
PROTOCOL_VERSION = '2024-11-05'

TOOLS = [
    {
        'name': 'ark_briefing',
        'description': '一次调用汇总：今日进度、最新仓库快照、needs_review、锁与设备状态（只读）。',
        'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    },
    {
        'name': 'ark_memory_search',
        'description': '检索长期记忆（任务成败/避坑/验证级别），只读。',
        'inputSchema': {'type': 'object', 'properties': {
            'query': {'type': 'string'}, 'limit': {'type': 'number'}},
            'required': ['query'], 'additionalProperties': False},
    },
    {
        'name': 'ark_doctor',
        'description': '环境自检：ADB / 模拟器 / MAA / 模板素材，不操作游戏。',
        'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    },
    {
        'name': 'ark_list_tasks',
        'description': '列出所有可执行任务及其参数契约。',
        'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    },
    {
        'name': 'ark_describe_task',
        'description': '查看单个任务的参数、证据与风险等级。',
        'inputSchema': {'type': 'object', 'properties': {'task': {'type': 'string'}},
                        'required': ['task'], 'additionalProperties': False},
    },
    {
        'name': 'ark_plan_task',
        'description': '预览任务：创建 run 目录并返回 argv，不执行任何输入。',
        'inputSchema': {'type': 'object', 'properties': {'task': {'type': 'string'},
                                                         'params': {'type': 'object'},
                                                         'preflight': {'type': 'boolean'},
                                                         'compact': {'type': 'boolean'}},
                        'required': ['task'], 'additionalProperties': False},
    },
    {
        'name': 'ark_run_task',
        'description': '执行任务（默认 dry-run；confirm=true 才真正执行）。',
        'inputSchema': {'type': 'object', 'properties': {
            'task': {'type': 'string'}, 'params': {'type': 'object'},
            'confirm': {'type': 'boolean'}, 'confirm_sanity': {'type': 'boolean'},
            'preflight': {'type': 'boolean'}, 'timeout': {'type': 'number'}},
            'required': ['task'], 'additionalProperties': False},
    },
    {
        'name': 'ark_evidence',
        'description': '读取 MaaCore run 目录，返回结构化证据（chain_completed/错误/时间线）。',
        'inputSchema': {'type': 'object', 'properties': {'run': {'type': 'string'}},
                        'required': ['run'], 'additionalProperties': False},
    },
    {
        'name': 'ark_verify',
        'description': '读取关卡页历史最佳星数（scope=stage_best，不代表本局结算），只读。',
        'inputSchema': {'type': 'object', 'properties': {'run': {'type': 'string'}},
                        'required': ['run'], 'additionalProperties': False},
    },
    {
        'name': 'ark_show_run',
        'description': '查看一次运行的完整详情（meta/plan/summary/evidence/事件尾部）。',
        'inputSchema': {'type': 'object', 'properties': {
            'run': {'type': 'string'}, 'events': {'type': 'number'}},
            'required': ['run'], 'additionalProperties': False},
    },
    {
        'name': 'ark_resume_task',
        'description': '检查/续跑指定的 run 目录（终态不重播；续跑需 confirm=true）。',
        'inputSchema': {'type': 'object', 'properties': {
            'run': {'type': 'string'}, 'check_only': {'type': 'boolean'},
            'confirm': {'type': 'boolean'}, 'confirm_sanity': {'type': 'boolean'},
            'preflight': {'type': 'boolean'}},
            'required': ['run'], 'additionalProperties': False},
    },
    {
        'name': 'ark_list_runs',
        'description': '列出最近的运行账本（run_id/task/state）。',
        'inputSchema': {'type': 'object', 'properties': {'limit': {'type': 'number'},
                                                         'task': {'type': 'string'},
                                                         'state': {'type': 'string'}},
                        'additionalProperties': False},
    },
    {
        'name': 'ark_observe',
        'description': '截一张图并返回 observation_id（只读）。',
        'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    },
    {
        'name': 'ark_identify_screen',
        'description': '识别当前页面（只读）。',
        'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    },
    {
        'name': 'ark_maa_inventory',
        'description': 'MaaCore 仓库识别（会执行 MAA 任务，需 confirm=true）。',
        'inputSchema': {'type': 'object', 'properties': {'confirm': {'type': 'boolean'}},
                        'additionalProperties': False},
    },
    {
        'name': 'ark_copilot_run',
        'description': '把作业 JSON 交给 MaaCore 执行（需 confirm=true 且 file 为绝对路径）。',
        'inputSchema': {'type': 'object', 'properties': {
            'file': {'type': 'string'}, 'timeout': {'type': 'number'},
            'confirm': {'type': 'boolean'}, 'confirm_sanity': {'type': 'boolean'}},
            'required': ['file'], 'additionalProperties': False},
    },
]

READ_ONLY_TOOLS = {'ark_doctor', 'ark_list_tasks', 'ark_describe_task',
                   'ark_memory_search', 'ark_verify',
                   'ark_show_run', 'ark_list_runs', 'ark_evidence', 'ark_recover'}
PREVIEW_TOOLS = READ_ONLY_TOOLS | {'ark_plan_task'}
EXECUTE_TOOLS = PREVIEW_TOOLS | {'ark_run_task', 'ark_resume_task', 'ark_observe',
                                 'ark_identify_screen', 'ark_maa_inventory',
                                 'ark_copilot_run'}
MODES = {'read_only': READ_ONLY_TOOLS, 'preview': PREVIEW_TOOLS, 'execute': EXECUTE_TOOLS}


BOOL_FIELDS = ('confirm', 'confirm_sanity', 'check_only', 'preflight')
RUNS_ROOT = tasklib.REPO_ROOT / 'data' / 'runs'


SCHEMAS = {tool['name']: tool['inputSchema'] for tool in TOOLS}


def _validate_arguments(name: str, args) -> str | None:
    """"Validate against the published schema: required, unknown fields, types."""
    schema = SCHEMAS.get(name)
    if schema is None:
        return f'unknown tool: {name}'
    if not isinstance(args, dict):
        return f'{name}: arguments must be an object'
    missing = [field for field in schema.get('required', []) if field not in args]
    if missing:
        return f'{name}: missing required fields {missing}'
    properties = schema.get('properties', {})
    unknown = set(args) - set(properties)
    if unknown and schema.get('additionalProperties') is False:
        return f'{name}: unknown fields {sorted(unknown)}'
    for field, spec in properties.items():
        if field not in args:
            continue
        value = args[field]
        kind = spec.get('type')
        if kind == 'boolean' and not isinstance(value, bool):
            return f'{name}.{field} must be a boolean'
        if kind == 'string' and not isinstance(value, str):
            return f'{name}.{field} must be a string'
        if kind == 'number' and (isinstance(value, bool) or not isinstance(value, (int, float))):
            return f'{name}.{field} must be a number'
        if kind == 'object' and not isinstance(value, dict):
            return f'{name}.{field} must be an object'
    return None


def _safe_run_dir(run: str) -> Path:
    path = Path(run)
    if not path.is_absolute():
        path = RUNS_ROOT / path
    resolved = path.resolve()
    root = RUNS_ROOT.resolve()
    if root not in resolved.parents and resolved != root:
        raise ValueError('run path must be inside the configured runs root')
    if not (resolved / 'meta.json').is_file():
        raise ValueError('run path has no meta.json')
    return resolved


def _compact(result: dict) -> dict:
    """Small success/failure envelope so routine calls stay under ~400 bytes."""
    if not isinstance(result, dict):
        return {'state': 'unknown'}
    state = result.get('state')
    evidence = result.get('evidence') if isinstance(result.get('evidence'), dict) else {}
    out = {'task': result.get('task'), 'state': state, 'run_id': result.get('run_id'),
           'elapsed': result.get('elapsed'), 'executed': result.get('dry_run') is False}
    if evidence.get('chain_verified') is not None:
        out['chain_verified'] = evidence.get('chain_verified')
    preflight = result.get('preflight')
    if isinstance(preflight, dict):
        out['preflight_ok'] = preflight.get('ok')
    if evidence.get('business_verified') is not None:
        out['business_verified'] = evidence.get('business_verified')
        out['verification_scope'] = 'chain' if evidence.get('chain_verified') else 'partial'
    if state in ('failed', 'aborted', 'needs_review'):
        out['hint'] = result.get('hint') or result.get('note')
        out['auto_retry'] = False
    return {key: value for key, value in out.items() if value is not None}


def _result(data) -> dict:
    return {'content': [{'type': 'text', 'text': json.dumps(data, ensure_ascii=False, indent=2)}]}


def _error(code: int, message: str) -> dict:
    return {'error': {'code': code, 'message': message}}


def call_tool(name: str, arguments: dict) -> dict:
    args = arguments or {}
    if name == 'ark_memory_search':
        from . import memory
        limit = int(args.get('limit', 5))
        return _result({'query': args['query'], 'results': memory.search(args['query'], limit)})
    if name == 'ark_briefing':
        from .briefing import briefing
        return _result(briefing())
    if name == 'ark_doctor':
        return _result(tasklib.run('doctor', {}, execute=True))
    if name == 'ark_list_tasks':
        return _result({'tasks': tasklib.list_tasks()})
    if name == 'ark_describe_task':
        return _result(tasklib.describe(args['task']))
    if name == 'ark_plan_task':
        result = tasklib.plan(args['task'], args.get('params'), RUNS_ROOT,
                              preflight=bool(args.get('preflight')))
        return _result(_compact(result) if args.get('compact', True) else result)
    if name == 'ark_run_task':
        if args.get('task') == 'daily-safe' and args.get('params'):
            return _error(400, 'daily-safe accepts no params (server-side allow-list)')
        execute = bool(args.get('confirm'))
        spec = tasklib.TASKS.get(args['task'])
        if execute and spec is not None and spec.consumes_sanity in (True, 'unknown') \
                and not args.get('confirm_sanity'):
            return _error(403, f"{args['task']} may consume sanity; pass confirm_sanity=true")
        result = tasklib.run(args['task'], args.get('params'),
                             execute=execute, timeout=float(args.get('timeout', 900)),
                             confirm_sanity=bool(args.get('confirm_sanity')),
                             preflight=bool(args.get('preflight')))
        return _result(_compact(result) if args.get('compact', True) else result)
    if name == 'ark_evidence':
        from .evidence import summarize_run
        return _result(summarize_run(_safe_run_dir(args['run'])))
    if name == 'ark_verify':
        return _result(tasklib.verify_run(_safe_run_dir(args['run'])))
    if name == 'ark_show_run':
        return _result(tasklib.show(_safe_run_dir(args['run']), events=int(args.get('events', 20))))
    if name == 'ark_resume_task':
        check_only = args.get('check_only', True)
        if not check_only and not args.get('confirm'):
            return _error(403, 'resuming a run needs confirm=true')
        result = tasklib.resume(_safe_run_dir(args['run']), check_only=check_only,
                                preflight=bool(args.get('preflight')),
                                confirm_sanity=bool(args.get('confirm_sanity')))
        return _result(_compact(result) if args.get('compact', True) else result)
    if name == 'ark_list_runs':
        return _result({'runs': tasklib.list_runs(RUNS_ROOT, limit=int(args.get('limit', 20)),
                                                 task=args.get('task'), state=args.get('state'))})
    if name == 'ark_observe':
        return _result(tasklib.run('observe', {}, execute=True))
    if name == 'ark_identify_screen':
        return _result(tasklib.run('identify-screen', {}, execute=True))
    if name == 'ark_maa_inventory':
        if not args.get('confirm'):
            return _error(403, 'ark_maa_inventory needs confirm=true (it runs a MAA task).')
        return _result(tasklib.run('maa-inventory', {}, execute=True))
    if name == 'ark_copilot_run':
        if not args.get('confirm'):
            return _error(403, 'ark_copilot_run needs confirm=true (it starts a battle).')
        if not args.get('confirm_sanity'):
            return _error(403, 'ark_copilot_run may spend sanity; pass confirm_sanity=true')
        return _result(tasklib.run('copilot-run',
                                   {'file': args['file'], 'timeout': args.get('timeout', 300)},
                                   execute=True, confirm_sanity=True))
    return _error(404, f'unknown tool: {name}')


def handle(request: dict, mode: str = 'execute') -> dict | None:
    method = request.get('method')
    rid = request.get('id')
    if method == 'initialize':
        return {'jsonrpc': '2.0', 'id': rid, 'result': {
            'protocolVersion': PROTOCOL_VERSION,
            'capabilities': {'tools': {}},
            'serverInfo': SERVER_INFO,
        }}
    if method == 'ping':
        return {'jsonrpc': '2.0', 'id': rid, 'result': {}}
    if method == 'tools/list':
        allowed = MODES.get(mode, EXECUTE_TOOLS)
        visible = [tool for tool in TOOLS if tool['name'] in allowed]
        return {'jsonrpc': '2.0', 'id': rid, 'result': {'tools': visible}}
    if method == 'tools/call':
        params = request.get('params') or {}
        if not isinstance(params, dict) or not isinstance(params.get('name'), str):
            return {'jsonrpc': '2.0', 'id': rid, 'error': {'code': -32602, 'message': 'invalid params'}}
        error = _validate_arguments(params['name'], params.get('arguments') or {})
        if error:
            return {'jsonrpc': '2.0', 'id': rid, 'error': {'code': -32602, 'message': error}}
        if params['name'] not in MODES.get(mode, EXECUTE_TOOLS):
            return {'jsonrpc': '2.0', 'id': rid,
                    'error': {'code': 403,
                              'message': f'tool {params["name"]} is not allowed in mode {mode}'}}
        try:
            result = call_tool(params['name'], params.get('arguments') or {})
        except KeyError as exc:
            result = _error(404, str(exc))
        except Exception as exc:  # noqa: BLE001 - surface to the agent
            result = _error(500, f'{type(exc).__name__}: {exc}')
        if 'error' in result:
            return {'jsonrpc': '2.0', 'id': rid, 'error': result['error']}
        return {'jsonrpc': '2.0', 'id': rid, 'result': result}
    if method in ('notifications/initialized', 'initialized'):
        return None
    return {'jsonrpc': '2.0', 'id': rid, 'error': {'code': -32601, 'message': f'unknown method: {method}'}}


def serve(stdin=None, stdout=None, mode: str | None = None) -> None:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    mode = mode or os.environ.get('ARKBRIDGE_MCP_MODE', 'execute')
    if mode not in MODES:
        raise ValueError(f'unknown MCP mode: {mode}')
    if mode != 'execute':
        print(f'arkbridge-mcp: mode={mode}', file=sys.stderr, flush=True)
    for stream in (stdin, stdout):
        if hasattr(stream, 'reconfigure'):
            try:
                stream.reconfigure(encoding='utf-8')
            except (ValueError, OSError):
                pass
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            stdout.write(json.dumps({'jsonrpc': '2.0', 'id': None,
                                     'error': {'code': -32700, 'message': 'parse error'}}) + '\n')
            stdout.flush()
            continue
        if not isinstance(request, dict):
            stdout.write(json.dumps({'jsonrpc': '2.0', 'id': None,
                                     'error': {'code': -32600, 'message': 'invalid request'}}) + '\n')
            stdout.flush()
            continue
        response = handle(request, mode)
        if response is None:
            continue
        stdout.write(json.dumps(response, ensure_ascii=False) + '\n')
        stdout.flush()


if __name__ == '__main__':
    serve()
