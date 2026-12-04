"""CLI for the task layer (``python -m arkbridge tasks ...``).

Commands::

    tasks list
    tasks describe <name>
    tasks plan <name> [--params JSON] 
    tasks run <name> [--params JSON] [--execute] [--timeout N]
    tasks resume --run <run_dir> [--check-only]
    tasks finish --run <run_dir> [--note TEXT]
    tasks runs [--limit N]

All output is JSON so an agent can parse it directly.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import tasks as tasklib


def _runs_root(config_path: Path | None) -> Path:
    # Keep the ledger next to the config when one is provided, else repo default.
    if config_path is not None:
        return config_path.resolve().parent / 'data' / 'runs'
    return tasklib.REPO_ROOT / 'data' / 'runs'


def _params(text: str) -> dict:
    if not text:
        return {}
    if text.startswith('@'):
        return json.loads(Path(text[1:]).read_text(encoding='utf-8-sig'))
    return json.loads(text)


def main(argv: list[str], config_path: Path | None = None) -> tuple[dict | list, int]:
    parser = argparse.ArgumentParser(prog='arkbridge tasks', description='Agent task layer')
    sub = parser.add_subparsers(dest='action', required=True)

    sub.add_parser('list')
    brief = sub.add_parser('briefing')
    brief.add_argument('--config', default='')
    describe = sub.add_parser('describe')
    describe.add_argument('name')

    for name in ('plan', 'run'):
        p = sub.add_parser(name)
        p.add_argument('task')
        p.add_argument('--params', default='{}', help='JSON object or @file.json')
        if name == 'plan':
            p.add_argument('--preflight', action='store_true', help='检查 ADB/MAA GUI/MaaCore')
        if name == 'run':
            p.add_argument('--execute', action='store_true', help='真正执行；默认 dry-run')
            p.add_argument('--timeout', type=float, default=900)
            p.add_argument('--confirm-sanity', action='store_true',
                           help='确认允许消耗理智（maa-fight/copilot）')
            p.add_argument('--confirm-training', action='store_true',
                           help='确认执行训练室专精（会消耗材料、改变账号状态）')
            p.add_argument('--preflight', action='store_true', help='执行前检查环境')

    verify = sub.add_parser('verify')
    verify.add_argument('--run', default=None, help='run 目录（结算星数核验，只读）')
    verify.add_argument('--frame', default=None, help='直接检查一张结算/关卡截图（只读）')

    drops = sub.add_parser('drops')
    drops.add_argument('--run', default=None, help='run 目录（读取 artifacts/drops.json）')
    drops.add_argument('--today', action='store_true', help='汇总今天所有 run 的掉落')
    drops.add_argument('--stage', default=None, help='只统计指定关卡（如 OS-7），需配合 --today')

    inventory = sub.add_parser('inventory')
    inventory.add_argument('--items', action='store_true', help='输出物品明细（itemId→数量）')

    mastery = sub.add_parser('mastery')
    mastery.add_argument('--image', required=True, help='训练室/技能页截图（只读）')

    recover = sub.add_parser('recover')
    recover.add_argument('--run', required=True, help='run 目录（只读复核，不执行）')

    show = sub.add_parser('show')
    show.add_argument('--run', required=True)
    show.add_argument('--events', type=int, default=20)

    resume = sub.add_parser('resume')
    resume.add_argument('--run', required=True, help='run 目录')
    resume.add_argument('--execute', action='store_true', help='真正续跑（默认只检查）')
    resume.add_argument('--check-only', action='store_true', help='显式只检查')
    resume.add_argument('--timeout', type=float, default=900)
    resume.add_argument('--preflight', action='store_true', help='续跑前检查环境')
    resume.add_argument('--confirm-sanity', action='store_true', help='确认允许消耗理智')

    finish = sub.add_parser('finish')
    finish.add_argument('--run', required=True)
    finish.add_argument('--note', default='')
    finish.add_argument('--done', action='append', default=[])
    finish.add_argument('--not-done', action='append', default=[])

    runs = sub.add_parser('runs')
    runs.add_argument('--limit', type=int, default=20)
    runs.add_argument('--task', default=None)
    runs.add_argument('--state', default=None)

    args = parser.parse_args(argv)
    root = _runs_root(config_path)

    if args.action == 'list':
        return {'tasks': tasklib.list_tasks()}, 0
    if args.action == 'briefing':
        from .briefing import briefing
        return briefing(Path(args.config) if args.config else None), 0
    if args.action == 'describe':
        try:
            return tasklib.describe(args.task if hasattr(args, 'task') else args.name), 0
        except KeyError as exc:
            return {'error': str(exc)}, 2
    if args.action == 'plan':
        try:
            return tasklib.plan(args.task, _params(args.params), root, dry_run=True,
                                config_path=config_path, preflight=args.preflight), 0
        except (KeyError, ValueError, json.JSONDecodeError, FileNotFoundError) as exc:
            return {'error': type(exc).__name__, 'detail': str(exc)}, 2
    if args.action == 'run':
        try:
            result = tasklib.run(args.task, _params(args.params), root,
                                 execute=args.execute, timeout=args.timeout,
                                 confirm_sanity=args.confirm_sanity,
                                 confirm_training=getattr(args, 'confirm_training', False),
                                 preflight=args.preflight, config_path=config_path)
            code = 0 if result.get('state') in ('planned', 'succeeded') else 3
            return result, code
        except (KeyError, ValueError, json.JSONDecodeError, FileNotFoundError) as exc:
            return {'error': type(exc).__name__, 'detail': str(exc)}, 2
        except Exception as exc:  # subprocess timeout etc.
            return {'error': type(exc).__name__, 'detail': str(exc)}, 3
    if args.action == 'verify':
        if args.frame:
            from .verify import settlement_check
            path = Path(args.frame)
            if not path.is_file():
                return {'error': 'frame_not_found', 'detail': str(path)}, 2
            return settlement_check(path), 0
        if not args.run:
            return {'error': 'missing_argument',
                    'detail': 'pass --run <dir> or --frame <png>'}, 2
        try:
            return tasklib.verify_run(Path(args.run)), 0
        except FileNotFoundError as exc:
            return {'error': 'run_not_found', 'detail': str(exc)}, 2
    if args.action == 'inventory':
        from . import memory
        from .briefing import ITEM_NAMES_BY_ID
        snapshot = memory.inventory_snapshot() or {}
        if getattr(args, 'items', False) and isinstance(snapshot.get('items'), dict):
            named = {}
            for item_id, qty in snapshot['items'].items():
                named[ITEM_NAMES_BY_ID.get(str(item_id), str(item_id))] = qty
            snapshot['items_named'] = named
        return snapshot, 0
    if args.action == 'mastery':
        from .training import mastery_completed
        return mastery_completed(args.image), 0
    if args.action == 'drops':
        if args.today:
            from .briefing import _aggregate_drops_detail, _day_start
            detail = _aggregate_drops_detail(root, _day_start())
            totals, runs, by_stage = detail['totals'], detail['runs'], detail['by_stage']
            stage = getattr(args, 'stage', None)
            if stage:
                stage_items = dict(by_stage.get(stage) or {})
                return {'runs': detail['stage_runs'].get(stage, 0), 'stage': stage,
                        'stage_runs': detail['stage_runs'],
                        'totals': dict(sorted(stage_items.items(), key=lambda kv: -kv[1])),
                        'by_stage': {stage: stage_items}}, 0
            return {'runs': runs,
                    'totals': dict(sorted(totals.items(), key=lambda kv: -kv[1])),
                    'by_stage': by_stage}, 0
        if not args.run:
            return {'error': 'missing_argument', 'detail': 'pass --run <dir> or --today'}, 2
        try:
            return tasklib.drops_summary(Path(args.run)), 0
        except FileNotFoundError as exc:
            return {'error': 'run_not_found', 'detail': str(exc)}, 2
    if args.action == 'recover':
        try:
            return tasklib.recover(Path(args.run)), 0
        except FileNotFoundError as exc:
            return {'error': 'run_not_found', 'detail': str(exc)}, 2
    if args.action == 'show':
        try:
            return tasklib.show(Path(args.run), events=args.events), 0
        except FileNotFoundError as exc:
            return {'error': 'run_not_found', 'detail': str(exc)}, 2
    if args.action == 'resume':
        try:
            check_only = not args.execute
            result = tasklib.resume(Path(args.run), check_only=check_only,
                                    timeout=args.timeout, preflight=args.preflight,
                                    config_path=config_path,
                                    confirm_sanity=args.confirm_sanity)
            if check_only:
                return result, 0
            code = 0 if result.get('state') == 'succeeded' else 3
            return result, code
        except FileNotFoundError as exc:
            return {'error': 'run_not_found', 'detail': str(exc)}, 2
    if args.action == 'finish':
        try:
            return tasklib.finish(Path(args.run), note=args.note,
                                  done=args.done, not_done=args.not_done), 0
        except FileNotFoundError as exc:
            return {'error': 'run_not_found', 'detail': str(exc)}, 2
    if args.action == 'runs':
        return {'runs': tasklib.list_runs(root, limit=args.limit,
                                          task=args.task, state=args.state)}, 0
    return {'error': 'unsupported action'}, 2
