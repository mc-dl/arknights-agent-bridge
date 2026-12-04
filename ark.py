#!/usr/bin/env python
"""Unified entry point for the Arknights automation toolchain.

This repository stitches together three local workspaces so that one command
surface reaches all of them:

  game      -> the bridge itself (device I/O, template matching, crafting, flows)
  maa       -> MaaCore tasks (inventory / awards / copilot)
  tasks     -> agent task layer (list/describe/plan/run/resume/finish/runs)
  copilot   -> PRTS Plus job discovery + download + execution
  playbook  -> operational SOPs and grid templates captured from real play
  dataset   -> dataset annotation / training-set builders
  doctor    -> environment self-check

Examples
--------
    python ark.py doctor
    python ark.py tasks list
    python ark.py tasks describe copilot-run
    python ark.py tasks plan copilot-run --params '{"file":"C:/x.json"}'
    python ark.py tasks run copilot-run --params '{"file":"C:/x.json"}' --execute
    python ark.py tasks runs
    python ark.py game identify-screen
    python ark.py copilot list act55side_s02
    python ark.py copilot run 110177 --support 遥
    python ark.py maa inventory --execute
    python ark.py playbook list
    python ark.py dataset validate

Every subcommand forwards to the existing implementation, so behaviour stays
identical to running those modules directly.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY = sys.executable


def run(cmd: list[str], cwd: Path | None = None) -> int:
    printable = ' '.join(cmd)
    print(f'$ {printable}', file=sys.stderr, flush=True)
    return subprocess.call(cmd, cwd=str(cwd or ROOT))


def forward_arkbridge(argv: list[str]) -> int:
    return run([PY, '-m', 'arkbridge', *argv])


def copilot(argv: list[str]) -> int:
    """copilot list <stage> [pages] | get <id> [out] | run <id> [--support NAME]"""
    if not argv:
        print(__doc__)
        return 2
    action, rest = argv[0], argv[1:]
    jobs = ROOT / 'scripts' / 'prts_jobs.py'
    if action == 'list':
        return run([PY, str(jobs), 'list', *rest])
    if action == 'get':
        return run([PY, str(jobs), 'get', *rest])
    if action == 'run':
        if not rest:
            print('usage: copilot run <job-id> [--support OPERATOR] [--no-run]')
            return 2
        job_id, tail = rest[0], rest[1:]
        out = ROOT / 'data' / 'copilot' / f'run_{job_id}.json'
        prep = ROOT / 'scripts' / 'copilot_prepare.py'
        src = ROOT / 'data' / 'copilot' / f'copilot_{job_id}.json'
        if not src.is_file():
            code = run([PY, str(jobs), 'get', job_id, str(src)])
            if code != 0:
                return code
        support = None
        if '--support' in tail:
            support = tail[tail.index('--support') + 1]
        cmd = [PY, str(prep), '--src', str(src), '--out', str(out)]
        if support:
            cmd += ['--support-unit', support]
        if '--no-run' in tail:
            cmd.append('--no-run')
        return run(cmd)
    print(f'unknown copilot action: {action}')
    return 2


def playbook(argv: list[str]) -> int:
    """playbook list | show <name> | crops"""
    base = ROOT / 'playbooks'
    refs = base / 'references'
    if not argv or argv[0] == 'list':
        print(f'# playbooks in {base}')
        if (base / 'SKILL.md').is_file():
            print('  SKILL.md')
        for path in sorted(refs.glob('*.md')) if refs.is_dir() else []:
            print(f'  references/{path.name}')
        for path in sorted((base / 'scripts').glob('*')) if (base / 'scripts').is_dir() else []:
            print(f'  scripts/{path.name}')
        return 0
    if argv[0] == 'show':
        if len(argv) < 2:
            print('usage: playbook show <name>')
            return 2
        target = refs / argv[1] if not argv[1].endswith('.md') else refs / argv[1]
        if not target.is_file():
            target = base / argv[1]
        if not target.is_file():
            print(f'not found: {argv[1]}')
            return 1
        print(target.read_text(encoding='utf-8', errors='replace'))
        return 0
    if argv[0] == 'crops':
        crops = base / 'crops'
        for path in sorted(crops.glob('*.png')) if crops.is_dir() else []:
            print(path.name)
        return 0
    print(f'unknown playbook action: {argv[0]}')
    return 2


def dataset(argv: list[str]) -> int:
    """dataset <script> [args...]  e.g. dataset validate"""
    scripts = ROOT / 'datasets' / 'scripts'
    if not argv or argv[0] in ('list', '-h', '--help'):
        for path in sorted(scripts.glob('*.py')) if scripts.is_dir() else []:
            print(path.stem)
        return 0
    target = scripts / f'{argv[0]}.py'
    if not target.is_file():
        print(f'unknown dataset script: {argv[0]}')
        return 2
    return run([PY, str(target), *argv[1:]], cwd=ROOT / 'datasets')


GROUPS = {
    'game': lambda a: forward_arkbridge(a),
    'maa': lambda a: forward_arkbridge(['maa-run', *a]),
    'tasks': lambda a: forward_arkbridge(['tasks', *a]),
    'mcp': lambda a: forward_arkbridge(['mcp', *a]),
    'copilot': copilot,
    'playbook': playbook,
    'dataset': dataset,
    'doctor': lambda a: forward_arkbridge(['doctor', *a]),
}


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in ('-h', '--help', 'help'):
        print(__doc__)
        print('groups:', ', '.join(GROUPS))
        return 0
    group, rest = sys.argv[1], sys.argv[2:]
    handler = GROUPS.get(group)
    if handler is None:
        print(f'unknown group: {group}; available: {", ".join(GROUPS)}')
        return 2
    if group in ('game', 'maa', 'doctor') and not rest and group != 'doctor':
        print(json.dumps({'error': f'{group} needs a subcommand; see python ark.py --help'}))
        return 2
    return handler(rest)


if __name__ == '__main__':
    raise SystemExit(main())
