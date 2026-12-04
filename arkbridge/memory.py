"""Lightweight long-term memory for task outcomes and account snapshots.

No vector database: a JSONL file for outcomes (deduped by run_id) plus small
JSON snapshots for inventory/profile. Writes are done by plain Python hooks, so
they cost zero LLM tokens and never break execution.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

MEMORY_DIR = Path(__file__).resolve().parents[1] / 'data' / 'memory'
OUTCOMES = MEMORY_DIR / 'outcomes.jsonl'
INVENTORY = MEMORY_DIR / 'inventory.json'
PROFILE = MEMORY_DIR / 'profile.json'

VALID_LEVELS = ('L1', 'L2', 'L3')

DEFAULT_PROFILE = {
    'schema': 1,
    'no_stone_by_default': False,
    'sanity_potion_daily_limit': 2,
    'preferred_event_stage': 'OS-7',
    'credit_store_blacklist': ['碳', '家具'],
    'notes': '用户偏好：活动材料关刷 OS-7（2026-11-30 起不再刷 OS-8）；禁止 EX。',
}


def _ensure_dir() -> None:
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)


def _read_outcomes() -> list[dict]:
    if not OUTCOMES.is_file():
        return []
    rows = []
    for line in OUTCOMES.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            rows.append(record)
    return rows


def _is_true(value) -> bool:
    return value is True  # strict: strings/ints must never upgrade trust


def level_for(state: str, evidence: dict | None) -> str:
    evidence = evidence or {}
    if state == 'succeeded' and _is_true(evidence.get('business_verified')) \
            and _is_true(evidence.get('chain_verified')):
        return 'L2'
    if state == 'succeeded' and _is_true(evidence.get('chain_verified')):
        return 'L1'
    return 'L3'


def record_outcome(*, run_id: str, task: str, state: str, elapsed: float,
                   params: dict | None = None, evidence: dict | None = None,
                   note: str = '', scope: dict | None = None) -> dict:
    """Append one outcome (idempotent by run_id). Returns the stored record."""
    _ensure_dir()
    existing = _read_outcomes()
    if any(row.get('run_id') == run_id for row in existing):
        return next(row for row in existing if row.get('run_id') == run_id)
    level = level_for(state, evidence)
    record = {
        'id': f'run:{run_id}',
        'run_id': run_id,
        'task': task,
        'state': state,
        'level': level,
        'elapsed': elapsed,
        'params': params or {},
        'scope': {'stage': (params or {}).get('stage'),
                  'script': (params or {}).get('file'),
                  'serial': (scope or {}).get('serial'),
                  'server': (scope or {}).get('server'),
                  'maa_version': (scope or {}).get('maa_version'),
                  'settlement_scope': ((evidence or {}).get('settlement') or {}).get('scope')},
        'settlement': {'status': ((evidence or {}).get('settlement') or {}).get('status'),
                       'stars': ((evidence or {}).get('settlement') or {}).get('stars')},
        'chain_verified': _is_true((evidence or {}).get('chain_verified')),
        'business_verified': _is_true((evidence or {}).get('business_verified')),
        'note': note[:200],
        'created_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
    }
    with OUTCOMES.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + '\n')
    return record


def recall_split(task: str, limit: int = 3, scope: dict | None = None) -> dict:
    """Separate trusted recommendations (L2) from observations (L1) and warnings (L3).

    L1 never fills the recommendation list: an empty recommendation set is a
    valid answer and must not be padded with unverified runs.
    """
    rows = [row for row in _read_outcomes() if row.get('task') == task]
    wanted = {key: value for key, value in (scope or {}).items() if value}
    if wanted:
        rows = [row for row in rows
                if all((row.get('scope') or {}).get(key) == value
                       for key, value in wanted.items())]
    order = {'L2': 0, 'L1': 1, 'L3': 2}
    rows.sort(key=lambda row: row.get('created_at', ''), reverse=True)
    rows.sort(key=lambda row: order.get(row.get('level'), 9))

    def take(level: str) -> list[dict]:
        return [row for row in rows if row.get('level') == level][:limit]

    return {'recommendations': take('L2'), 'observations': take('L1'),
            'warnings': take('L3')}


def recall(task: str, limit: int = 3) -> list[dict]:
    """Return recent outcomes for a task, preferring validated entries (L2 > L1 > L3)."""
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError('limit must be an integer in 1..20')
    rows = [row for row in _read_outcomes() if row.get('task') == task]
    order = {'L2': 0, 'L1': 1, 'L3': 2}
    rows.sort(key=lambda row: row.get('created_at', ''), reverse=True)
    rows.sort(key=lambda row: order.get(row.get('level'), 9))  # stable: newest first per level
    return rows[:limit]


def parse_depot_items(callbacks_path) -> dict[str, int]:
    """Parse the last DepotInfo payload from MAA callbacks (itemId -> count)."""
    import json
    from pathlib import Path as _Path
    path = _Path(callbacks_path)
    if not path.is_file():
        return {}
    last: dict[str, int] = {}
    try:
        lines = path.read_text(encoding='utf-8-sig', errors='replace').splitlines()
    except OSError:
        return {}
    for line in lines:
        if 'DepotRecognitionTask' not in line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get('message') != 20003:
            continue
        details = row.get('details_json_excerpt') or ''
        try:
            payload = json.loads(details)
            data = payload.get('details', {}).get('data')
            items = json.loads(data) if isinstance(data, str) else None
        except (ValueError, TypeError):
            continue
        if isinstance(items, dict):
            clean = {str(k): v for k, v in items.items()
                     if isinstance(v, int) and not isinstance(v, bool) and v >= 0}
            if clean:
                last = clean
    return last


def record_inventory(*, run_id: str, evidence: dict | None = None) -> dict:
    _ensure_dir()
    captured = time.time()
    snapshot = {
        'run_id': run_id,
        'captured_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'captured_epoch': captured,
        'expires_epoch': captured + 24 * 3600,
        'chain_verified': _is_true((evidence or {}).get('chain_verified')),
        'payload_ok': False,
        'scope': 'scan-meta',
        'source': 'maa-inventory',
    }
    run_dir = (evidence or {}).get('run_dir')
    items = parse_depot_items(Path(run_dir) / 'callbacks.jsonl') if run_dir else {}
    if items:
        snapshot.update({'payload_ok': True, 'scope': 'depot-scan',
                         'items': items, 'items_count': len(items)})
    INVENTORY.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding='utf-8')
    return snapshot


def inventory_snapshot() -> dict | None:
    if not INVENTORY.is_file():
        return None
    try:
        data = json.loads(INVENTORY.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    expires = data.get('expires_epoch')
    if isinstance(expires, (int, float)) and time.time() > expires:
        data['fresh'] = False
        return data
    data['fresh'] = True
    return data


def load_profile() -> dict:
    if PROFILE.is_file():
        try:
            data = json.loads(PROFILE.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                return {**DEFAULT_PROFILE, **data}
        except json.JSONDecodeError:
            pass
    return dict(DEFAULT_PROFILE)


def save_profile(data: dict) -> dict:
    _ensure_dir()
    merged = {**load_profile(), **(data or {})}
    PROFILE.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding='utf-8')
    return merged


def search(query: str, limit: int = 5) -> list[dict]:
    """Simple substring search over outcome text (task/params/note)."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError('query must be nonempty text')
    needle = query.strip().lower()
    rows = [row for row in _read_outcomes()
            if needle in json.dumps(row, ensure_ascii=False).lower()]
    return rows[-limit:][::-1]
