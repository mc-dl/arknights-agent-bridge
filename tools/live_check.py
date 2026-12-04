"""Live-check matrix: plan or run a small set of tasks and record evidence.

Default is **offline**: it only plans each task (no device input). ``--live``
actually executes selected tasks and therefore requires ``--confirm-sanity`` for
tasks that may spend sanity. Side-effecting tasks (awards/recruit/mall) are only
included when the caller names them explicitly in ``--matrix``.

Usage::

    python tools/live_check.py                       # offline, inventory+startup plan
    python tools/live_check.py --live --matrix inventory --confirm-sanity
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from arkbridge import tasks as tasklib  # noqa: E402

DEFAULT_MATRIX = ('inventory', 'startup')
SANITY_TASKS = {'maa-fight', 'copilot-run'}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--matrix', default=','.join(DEFAULT_MATRIX),
                        help='comma list of task names (e.g. inventory,awards,fight)')
    parser.add_argument('--live', action='store_true', help='actually execute (default plan only)')
    parser.add_argument('--confirm-sanity', action='store_true')
    parser.add_argument('--preflight', action='store_true', default=True)
    parser.add_argument('--timeout', type=float, default=600)
    parser.add_argument('--config', default='')
    parser.add_argument('--out', default='')
    args = parser.parse_args()

    raw_names = [item.strip() for item in args.matrix.split(',') if item.strip()]
    names = []
    for item in raw_names:
        names.append(item if item in tasklib.TASKS else f'maa-{item}')
    unknown = [name for name in names if name not in tasklib.TASKS]
    if unknown:
        print(f'unknown tasks: {unknown}', file=sys.stderr)
        return 2

    config_path = Path(args.config) if args.config else None
    rows = []
    for name in names:
        params = tasklib.normalize_params(tasklib.TASKS[name], {})
        if args.live:
            result = tasklib.run(name, {}, execute=True, timeout=args.timeout,
                                 confirm_sanity=args.confirm_sanity,
                                 preflight=True, config_path=config_path)
        else:
            result = tasklib.plan(name, {}, config_path=config_path, preflight=True)
        evidence = result.get('evidence')
        evidence = evidence if isinstance(evidence, dict) else {}
        rows.append({
            'task': name,
            'mode': 'live' if args.live else 'offline',
            'state': result.get('state', 'planned'),
            'run_id': result.get('run_id'),
            'run_dir': result.get('run_dir'),
            'ok': bool(result.get('preflight', {}).get('ok', True)) if not args.live else result.get('state') == 'succeeded',
            'chain_verified': evidence.get('chain_verified'),
            'hint': result.get('hint'),
            'preflight_warnings': result.get('preflight', {}).get('warnings', []),
        })

    stamp = time.strftime('%Y%m%d-%H%M%S')
    out = Path(args.out) if args.out else ROOT / 'docs' / 'reviews' / f'live-check-{stamp}.md'
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [f'# Live check ({stamp})', '', f'mode: {"live" if args.live else "offline"}', '',
             '| task | state | chain_verified | run_id | preflight |', '|---|---|---|---|---|']
    for row in rows:
        lines.append(f"| {row['task']} | {row['state']} | {row['chain_verified']} | "
                     f"{row['run_id']} | {'ok' if row['ok'] else 'blocked'} |")
    out.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps({'ok': all(row['ok'] for row in rows), 'report': str(out), 'rows': rows},
                     ensure_ascii=False, indent=2))
    return 0 if all(row['ok'] for row in rows) else 1


if __name__ == '__main__':
    raise SystemExit(main())
