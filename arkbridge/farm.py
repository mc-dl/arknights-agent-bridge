"""Sequential ``times=1`` farm loop with per-battle business verification.

Why a loop: MAA's Fight with ``times>1`` does not reliably emit one
``EndOfAction`` per battle (observed 2 events for 3 battles), so a per-run
``business_verified`` is only trustworthy for ``times=1``. This module chains
single-battle runs and stops as soon as a run is not succeeded or not
business-verified, so a failure never burns more sanity unnoticed.
"""
from __future__ import annotations

import json
from pathlib import Path

MAX_RUNS = 20


def _business_verified(result: dict):
    """Only trust the explicit conclusion the task itself reports.

    Nested evidence is intentionally ignored: when stage/times binding fails the
    task may still carry a settlement object with ``business_verified=true``.
    """
    if not isinstance(result, dict):
        return None
    return result.get('business_verified')


def _sum_drops(run_dir) -> dict[str, int]:
    """Sum artifacts/drops.json of one run, normalizing item names by itemId."""
    from .briefing import _canonical_item
    totals: dict[str, int] = {}
    if not run_dir:
        return totals
    path = Path(run_dir) / 'artifacts' / 'drops.json'
    if not path.is_file():
        return totals
    try:
        items = json.loads(path.read_text(encoding='utf-8-sig'))
    except Exception:  # noqa: BLE001
        return totals
    if not isinstance(items, list):
        return totals
    for item in items:
        if not isinstance(item, dict):
            continue
        name = _canonical_item(item)
        qty = item.get('quantity')
        if isinstance(name, str) and isinstance(qty, int):
            totals[name] = totals.get(name, 0) + qty
    return totals


def validate_count(count) -> int:
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MAX_RUNS:
        raise ValueError(f'count must be an integer in 1..{MAX_RUNS}')
    return count


def run_farm(stage, count: int = 1, *, execute: bool = False,
             runs_root: Path | None = None, config_path: Path | None = None,
             confirm_sanity: bool = False, timeout: float = 600,
             preflight: bool = True, runner=None) -> dict:
    """Run up to ``count`` single battles of ``stage``; stop on first failure.

    ``runner`` is injectable for tests; defaults to ``tasks.run``.
    """
    stage = str(stage or '').strip()
    if not stage:
        raise ValueError('stage is required')
    count = validate_count(count)
    if not execute:
        return {'stage': stage, 'count': count, 'execute': False,
                'runs': [], 'planned': True}
    if not confirm_sanity:
        raise ValueError('farm consumes sanity; pass confirm_sanity=True after authorization')
    if runner is None:
        from . import tasks as tasklib
        runner = tasklib.run
    runs = []
    stopped = None
    for index in range(1, count + 1):
        result = runner('maa-fight',
                        {'stage': stage, 'times': 1, 'medicine': 0, 'stone': 0},
                        runs_root=runs_root, execute=True, timeout=timeout,
                        confirm_sanity=True, preflight=preflight,
                        config_path=config_path)
        state = result.get('state')
        verified = _business_verified(result)
        drops = _sum_drops(result.get('run_dir'))
        runs.append({'index': index, 'run_id': result.get('run_id'), 'state': state,
                     'business_verified': verified, 'elapsed': result.get('elapsed'),
                     'drops': drops})
        if state != 'succeeded':
            stopped = f'run {index} state={state}'
            break
        if verified is not True:
            stopped = f'run {index} business_verified={verified}'
            break
    totals: dict[str, int] = {}
    for row in runs:
        for name, qty in row['drops'].items():
            totals[name] = totals.get(name, 0) + qty
    return {'stage': stage, 'count': count, 'execute': True,
            'executed': len(runs),
            'succeeded': sum(1 for row in runs if row['business_verified'] is True),
            'runs': runs, 'drops_total': totals, 'stopped_reason': stopped}
