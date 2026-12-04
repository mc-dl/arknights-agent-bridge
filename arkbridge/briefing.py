"""One-shot briefing for agents: today's progress, blockers and environment.

``briefing()`` is read-only and cheap: it reads the daily StateStore, the run
ledger and the controller locks, plus a light preflight (adb devices / MAA GUI).
It is meant to replace 4-6 separate discovery calls at session start.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from . import preflight
from . import tasks as tasklib
from .state import StateStore

RUNS_ROOT = tasklib.REPO_ROOT / 'data' / 'runs'
STATE_DB = tasklib.REPO_ROOT / 'data' / 'state.db'


def _safe_store() -> StateStore | None:
    if not STATE_DB.is_file():
        return None  # read-only: never create the database from a briefing
    try:
        return StateStore(STATE_DB)
    except Exception:  # noqa: BLE001
        return None


def _latest_inventory() -> dict | None:
    runs = sorted(RUNS_ROOT.glob('*maa-inventory*'), reverse=True) if RUNS_ROOT.is_dir() else []
    for run in runs:
        summary = run / 'summary.json'
        evidence = run / 'artifacts' / 'evidence.json'
        if not summary.is_file():
            continue
        try:
            meta = json.loads(summary.read_text(encoding='utf-8-sig'))
        except (OSError, json.JSONDecodeError):
            continue
        if meta.get('state') != 'succeeded':
            continue
        verified = None
        if evidence.is_file():
            try:
                verified = json.loads(evidence.read_text(encoding='utf-8-sig')).get('chain_verified')
            except (OSError, json.JSONDecodeError):
                verified = None
        return {'run_id': run.name, 'finished_at': meta.get('finished_at'),
                'chain_verified': verified, 'age_s': _age(run)}
    return None


def _age(path: Path) -> float | None:
    try:
        return round(time.time() - path.stat().st_mtime, 1)
    except OSError:
        return None


def _needs_review(limit: int = 5) -> list[dict]:
    rows = []
    if not RUNS_ROOT.is_dir():
        return rows
    for run in sorted(RUNS_ROOT.iterdir(), reverse=True):
        meta = run / 'meta.json'
        if not meta.is_file():
            continue
        try:
            data = json.loads(meta.read_text(encoding='utf-8-sig'))
        except (OSError, json.JSONDecodeError):
            continue
        if data.get('state') == 'needs_review':
            rows.append({'run_id': run.name, 'task': data.get('task'),
                         'updated_at': data.get('updated_at')})
        if len(rows) >= limit:
            break
    return rows


def _env(config_path: Path | None = None) -> dict:
    cfg, path = tasklib._effective_config(config_path)
    out = {'config_path': str(path) if path else None, 'serial': cfg.serial}
    try:
        devices = preflight.adb_devices(cfg.adb_path)
        out['adb_devices'] = devices
        out['adb_ready'] = bool(devices and cfg.serial in devices)
    except Exception:  # noqa: BLE001
        out['adb_ready'] = None
    try:
        out['maa_gui_running'] = preflight.maa_gui_running()
    except Exception:  # noqa: BLE001
        out['maa_gui_running'] = None
    out['locks'] = tasklib._lock_diagnosis({})
    return out


def _day_start() -> float:
    """Start of the in-game day: 04:00 local time (Arknights reset)."""
    from datetime import datetime, timedelta
    now = datetime.now().astimezone()
    start = now.replace(hour=4, minute=0, second=0, microsecond=0)
    if now < start:
        start -= timedelta(days=1)
    return start.timestamp()


# MAA occasionally emits replacement characters for CJK item names; itemId is stable.
ITEM_NAMES_BY_ID = {
    '4001': '龙门币',
    '30012': '固源岩',
    '2001': '基础作战记录',
    '30103': 'RMA70-12',
    'act46side_token_detector': '雪地用多功能探测器',
    '30023': '糖组',
    '30145': '重相位对映体',
    '3303': '技巧概要·卷3',
    '31044': '双极纳米片',
}


def _canonical_item(item: dict) -> str | None:
    """Stable identity: prefer itemId (aliases collapse), then a clean name."""
    known = ITEM_NAMES_BY_ID.get(str(item.get('itemId') or ''))
    if known:
        return known
    name = item.get('item')
    if isinstance(name, str) and name and '\ufffd' not in name:
        return name
    return None


def _aggregate_drops_detail(runs_root: Path, day_start: float) -> dict:
    """Aggregate drops with per-stage run counts (see Codex P2)."""
    totals: dict[str, int] = {}
    by_stage: dict[str, dict[str, int]] = {}
    stage_runs: dict[str, int] = {}
    runs = 0
    for run_dir in Path(runs_root).glob('*'):
        if not run_dir.is_dir():
            continue
        drops_file = run_dir / 'artifacts' / 'drops.json'
        if not drops_file.is_file() or drops_file.stat().st_mtime < day_start:
            continue
        try:
            items = json.loads(drops_file.read_text(encoding='utf-8-sig'))
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(items, list) or not items:
            continue
        runs += 1
        stage = 'unknown'
        try:
            stdout = run_dir / 'artifacts' / 'stdout.log'
            payload = json.loads(stdout.read_text(encoding='utf-8-sig')) if stdout.is_file() else {}
            stage = (payload.get('params') or {}).get('stage') or 'unknown'
        except Exception:  # noqa: BLE001
            pass
        stage_runs[stage] = stage_runs.get(stage, 0) + 1
        bucket = by_stage.setdefault(stage, {})
        for item in items:
            name = _canonical_item(item); qty = item.get('quantity')
            if isinstance(name, str) and isinstance(qty, int):
                totals[name] = totals.get(name, 0) + qty
                bucket[name] = bucket.get(name, 0) + qty
    return {'totals': totals, 'runs': runs, 'by_stage': by_stage,
            'stage_runs': stage_runs}


def _aggregate_drops(runs_root: Path, day_start: float):
    detail = _aggregate_drops_detail(runs_root, day_start)
    return detail['totals'], detail['runs'], detail['by_stage']


def briefing(config_path: Path | None = None) -> dict:
    from . import memory
    try:
        memory_snapshot = memory.inventory_snapshot()
    except Exception:  # noqa: BLE001
        memory_snapshot = None
    store = _safe_store()
    game_day = store.game_day() if store else None
    warnings: list[str] = []
    runs_root = RUNS_ROOT
    try:
        from .config import Config
        candidate = Path(config_path) if config_path else (tasklib.REPO_ROOT / 'config.local.json')
        if candidate.is_file():
            cfg = Config.load(candidate)
            if getattr(cfg, 'output_dir', None):
                runs_root = Path(cfg.output_dir)
    except Exception:  # noqa: BLE001
        runs_root = RUNS_ROOT
    drops_today, drop_runs, drops_by_stage = _aggregate_drops(runs_root, _day_start())
    try:
        preferred_stage = memory.load_profile().get('preferred_event_stage')
    except Exception:  # noqa: BLE001
        preferred_stage = None
    drops_summary = {
        'runs': drop_runs,
        'top_items': [{'item': name, 'quantity': qty}
                      for name, qty in sorted(drops_today.items(), key=lambda kv: -kv[1])[:6]],
        'by_stage': drops_by_stage,
        'preferred_stage': preferred_stage,
        'preferred_items': drops_by_stage.get(preferred_stage, {}) if preferred_stage else {},
        'note': 'full details: tasks drops --today',
    }
    items = []
    if store and game_day:
        try:
            for row in store.list_tasks('CN', game_day):
                evidence = row.get('evidence') or {}
                items.append({
                    'task': row['task_id'],
                    'status': row['status'],
                    'execution_state': evidence.get('state'),
                    'chain_verified': evidence.get('chain_verified'),
                    'business_verified': evidence.get('business_verified', False),
                    'completion_scope': evidence.get('completion_scope', 'unknown'),
                    'verification_scope': evidence.get('verification_scope', 'unknown'),
                    'run_id': evidence.get('run_id'),
                    'updated_at': row['updated_at'],
                })
        except Exception:  # noqa: BLE001
            warnings.append('state store unreadable')
    else:
        warnings.append('state store missing; today progress is unknown')
    # Cap the item list: completed spam crowds out actionable rows; keep all
    # non-complete rows plus the 12 most recent entries.
    if len(items) > 12:
        def _finished(item):
            return str(item.get('finished_at') or '')
        items = sorted(items, key=_finished, reverse=True)
        keep_incomplete = [item for item in items if item.get('status') != 'complete']
        recent = items[:12]
        seen = set()
        merged = []
        for item in keep_incomplete + recent:
            key = (item.get('task'), item.get('run_id'))
            if key in seen:
                continue
            seen.add(key)
            merged.append(item)
        items = merged

    chain_done = [item['task'] for item in items
                  if item['status'] == 'complete' and item['completion_scope'] == 'chain']
    # No trustworthy per-run business verification exists yet: `done` stays empty
    # and the caller must read `chain_done` plus explicit evidence. Stage-page stars
    # are historical best (scope='stage_best'), not this run's settlement.
    done = [item['task'] for item in items
            if item['status'] == 'complete'
            and item['completion_scope'] == 'business'
            and (item.get('verification_scope') == 'settlement_page')]
    pending = [item['task'] for item in items if item['status'] in ('pending', 'running')]
    blocked = [item['task'] for item in items if item['status'] == 'blocked']

    inventory = memory_snapshot or _latest_inventory()
    usable = bool(inventory and inventory.get('payload_ok') and inventory.get('fresh', True)
                  and inventory.get('chain_verified'))
    if inventory is not None and not usable:
        warnings.append('inventory snapshot is scan metadata only (no item counts); do not use it as stock')

    environment = _env(config_path)
    if environment.get('locks', {}).get('status') not in (None, 'none'):
        warnings.append(f"controller locks: {environment['locks'].get('status')}")
    if environment.get('adb_ready') is False:
        warnings.append('adb device not ready')
    if not done:
        warnings.append('business completion is not verified per run; use chain_done + evidence')

    status = 'ok' if not warnings else 'partial'
    return {
        'schema_version': 2,
        'status': status,
        'scope': {'server': 'CN', 'account': None,
                  'config_path': environment.get('config_path'),
                  'serial': environment.get('serial')},
        'generated_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'game_day': game_day,
        'today': {'done': done, 'chain_done': chain_done,
                  'pending': pending, 'blocked': blocked, 'items': items},
        'latest_inventory': ({**inventory, 'usable': usable} if inventory else None),
        'needs_review': _needs_review(),
        'environment': environment,
        'sources': ['data/state.db', 'data/memory/inventory.json', 'data/runs'],
        'drops_today': drops_summary,
        'warnings': warnings,
        'note': 'read-only briefing; chain_done is NOT business completion',
    }


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description='one-shot read-only briefing')
    parser.add_argument('--config', default='')
    args = parser.parse_args(argv)
    result = briefing(Path(args.config) if args.config else None)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
