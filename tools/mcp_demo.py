"""MCP smoke demo: drive the stdio server like an external agent would.

Runs: initialize -> tools/list -> ark_plan_task(doctor) -> ark_run_task(doctor, dry)
-> ark_list_runs. Prints a compact transcript and exits non-zero on failure.

Usage::

    python tools/mcp_demo.py            # spawn `python -m arkbridge.mcp`
    python tools/mcp_demo.py --verbose
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def call(proc, request, expect_id):
    proc.stdin.write(json.dumps(request) + '\n')
    proc.stdin.flush()
    while True:
        line = proc.stdout.readline()
        if not line:
            raise RuntimeError(f'MCP server closed before id={expect_id}')
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if data.get('id') == expect_id:
            return data


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--verbose', action='store_true')
    args = parser.parse_args()

    proc = subprocess.Popen([sys.executable, '-m', 'arkbridge.mcp'], cwd=str(ROOT),
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding='utf-8',
                            errors='replace', bufsize=1)
    try:
        init = call(proc, {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize'}, 1)
        print('initialize ->', init['result']['serverInfo'])

        tools = call(proc, {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'}, 2)
        names = [t['name'] for t in tools['result']['tools']]
        print(f'tools/list -> {len(names)} tools: {", ".join(names)}')

        plan = call(proc, {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
                           'params': {'name': 'ark_plan_task',
                                      'arguments': {'task': 'doctor', 'params': {}}}}, 3)
        plan_data = json.loads(plan['result']['content'][0]['text'])
        print('ark_plan_task -> run_id', plan_data.get('run_id'))

        dry = call(proc, {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
                          'params': {'name': 'ark_run_task',
                                     'arguments': {'task': 'doctor', 'params': {}}}}, 4)
        dry_data = json.loads(dry['result']['content'][0]['text'])
        print('ark_run_task(dry) -> state', dry_data.get('state'), 'dry_run', dry_data.get('dry_run'))

        runs = call(proc, {'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
                           'params': {'name': 'ark_list_runs', 'arguments': {'limit': 3}}}, 5)
        runs_data = json.loads(runs['result']['content'][0]['text'])
        print('ark_list_runs ->', len(runs_data.get('runs', [])), 'runs')

        if args.verbose:
            print(json.dumps({'plan': plan_data, 'dry': dry_data, 'runs': runs_data},
                             ensure_ascii=False, indent=2))
        print('MCP DEMO OK')
        return 0
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == '__main__':
    raise SystemExit(main())
