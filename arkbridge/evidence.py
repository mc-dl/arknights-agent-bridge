"""Turn MaaCore run directories into structured evidence.

MaaCore writes newline-delimited callbacks whose **top-level** fields carry the
lifecycle: ``message`` (see the table below) and ``taskchain`` (a string such as
``Depot`` / ``Fight``). ``details_json_excerpt`` is only a diagnostic payload and
may be truncated (>4 KiB), so lifecycle classification must never depend on it.

Message codes (aligned with ``arkbridge/maa_runner.py`` and MAA's ``asst`` enum):

    0/1        InternalError / InitFailed
    3          AllTasksCompleted (global; does not replace a chain's 10002)
    10000      TaskChainError
    10001      TaskChainStart
    10002      TaskChainCompleted
    10004      TaskChainStopped
    20000      SubTaskError
    20001/20002 SubTaskStart / SubTaskCompleted

The summary separates three layers so callers cannot conflate them:

* ``chain_verified``   — the expected chain started and completed for this run
* ``business_verified``— explicit result flag from MaaRunner (normally false)
* ``evidence_checks``  — integrity facts (callback count, dropped lines, screenshots)
"""
from __future__ import annotations

import json
from pathlib import Path

MAX_EVENTS = 40

MSG_INIT_FAILED = 1
MSG_ALL_TASKS_COMPLETED = 3
MSG_CHAIN_ERROR = 10000
MSG_CHAIN_START = 10001
MSG_CHAIN_COMPLETED = 10002
MSG_CHAIN_STOPPED = 10004
MSG_SUBTASK_ERROR = 20000
MSG_SUBTASK_START = 20001
MSG_SUBTASK_COMPLETED = 20002


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, json.JSONDecodeError):
        return None


def _read_callbacks(path: Path) -> tuple[list[dict], int]:
    rows, broken = [], 0
    try:
        text = path.read_text(encoding='utf-8-sig')
    except OSError:
        return rows, broken
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            broken += 1
            continue
        if not isinstance(row, dict):
            broken += 1
            continue
        rows.append(row)
    return rows, broken


def _payload(row: dict) -> dict:
    raw = row.get('details_json_excerpt') or '{}'
    try:
        data = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def summarize_callback(row: dict) -> dict:
    payload = _payload(row)
    details = payload.get('details') if isinstance(payload.get('details'), dict) else {}
    message = row.get('message')
    return {
        'message': message if isinstance(message, int) and not isinstance(message, bool) else None,
        'taskchain': row.get('taskchain') if isinstance(row.get('taskchain'), str) else None,
        'subtask': (payload.get('subtask') or details.get('subtask')
                    or row.get('subtask') or 'unknown'),
        'what': payload.get('what') or '',
        'why': payload.get('why') or '',
        'truncated': bool(row.get('details_truncated')),
        'at': row.get('at'),
    }


def summarize_run(run_dir: Path, expected_chain: str | None = None) -> dict:
    run_dir = Path(run_dir)
    result = _read_json(run_dir / 'result.json') or {}
    callbacks, broken_lines = _read_callbacks(run_dir / 'callbacks.jsonl')
    events = [summarize_callback(row) for row in callbacks]

    chain_name = expected_chain or (result.get('task_type') if isinstance(result.get('task_type'), str) else None)
    chains = [e['taskchain'] for e in events if e['taskchain']]
    target_chain = chain_name or (max(set(chains), key=chains.count) if chains else None)

    def count(code: int, taskchain: str | None = None) -> int:
        return sum(1 for e in events if e['message'] == code
                   and (taskchain is None or e['taskchain'] == taskchain))

    chain_started = count(MSG_CHAIN_START)
    chain_finished = count(MSG_CHAIN_COMPLETED)
    chain_errors = [e for e in events if e['message'] in (0, MSG_INIT_FAILED, MSG_CHAIN_ERROR)]
    chain_stopped = [e for e in events if e['message'] == MSG_CHAIN_STOPPED]
    subtask_errors = [e for e in events if e['message'] == MSG_SUBTASK_ERROR]
    subtasks = [e for e in events if e['message'] in (MSG_SUBTASK_START, MSG_SUBTASK_COMPLETED)]
    diagnostics = [e for e in events if e['what'] or e['why']]

    chains_seen = sorted(set(chains))
    target_completed = sum(1 for e in events
                           if e['message'] == MSG_CHAIN_COMPLETED and e['taskchain'] == target_chain)
    result_completed = bool(result.get('chain_completed'))
    result_error = bool(result.get('chain_error'))
    result_stopped = bool(result.get('chain_stopped'))
    dropped = result.get('callbacks_dropped') if isinstance(result.get('callbacks_dropped'), int) else 0

    reasons: list[str] = []
    if not callbacks:
        reasons.append('no callbacks recorded')
    if dropped:
        reasons.append(f'callbacks dropped: {dropped}')
    if result_error:
        reasons.append('result marks chain_error')
    if result_stopped:
        reasons.append('result marks chain_stopped')
    if chain_errors:
        reasons.append(f'error callbacks: {len(chain_errors)}')
    if chain_stopped:
        reasons.append(f'chain stopped callbacks: {len(chain_stopped)}')
    if not chain_started:
        reasons.append('no chain start callback')
    if target_chain and not target_completed:
        reasons.append(f'expected chain not completed: {target_chain}')
    if not result_completed:
        reasons.append('result.chain_completed is false')
    if subtask_errors and not target_completed:
        reasons.append(f'subtask errors without chain completion: {len(subtask_errors)}')

    chain_verified = not reasons

    observations = []
    obs_dir = run_dir / 'observations'
    if obs_dir.is_dir():
        observations = sorted(p.name for p in obs_dir.glob('*.png'))
    before_after = {'before': None, 'after': None}
    obs = result.get('observations') if isinstance(result.get('observations'), dict) else {}
    for key in ('before', 'after'):
        item = obs.get(key) if isinstance(obs.get(key), dict) else {}
        name = item.get('image')
        if name and Path(name).is_file():
            before_after[key] = Path(name).name

    evidence_checks = {
        'callbacks': len(callbacks),
        'broken_lines': broken_lines,
        'callbacks_dropped': dropped,
        'chains_seen': chains_seen,
        'target_chain': target_chain,
        'chain_started': chain_started,
        'chain_finished': chain_finished,
        'target_chain_completed': target_completed,
        'subtasks_started': count(MSG_SUBTASK_START),
        'subtasks_completed': count(MSG_SUBTASK_COMPLETED),
        'observations': observations,
        'before_after_files': before_after,
        'has_before_after': bool(before_after['before'] and before_after['after']),
    }

    return {
        'run_id': run_dir.name,
        'run_dir': str(run_dir),
        'status': result.get('status'),
        'task_type': result.get('task_type'),
        'target_chain': target_chain,
        'chain_started': chain_started,
        'chain_finished': chain_finished,
        'chain_error_events': len(chain_errors),
        'chain_stopped_events': len(chain_stopped),
        'subtask_error_events': len(subtask_errors),
        'subtasks': subtasks[-MAX_EVENTS:],
        'errors': (chain_errors + chain_stopped + subtask_errors)[-MAX_EVENTS:],
        'noteworthy': diagnostics[-MAX_EVENTS:],
        'duration_s': _duration(events),
        'result_chain_completed': result_completed,
        'chain_verified': chain_verified,
        'chain_verified_reasons': reasons,
        'business_verified': bool(result.get('business_verified', False)),
        'evidence_checks': evidence_checks,
        'verified': chain_verified,  # deprecated alias; use chain_verified
        'notes': ([] if callbacks else ['callbacks.jsonl empty or missing'])
                 + ([f'broken json lines: {broken_lines}'] if broken_lines else []),
    }


def _duration(events: list[dict]) -> float | None:
    stamps = [e['at'] for e in events if isinstance(e.get('at'), (int, float))]
    return round(max(stamps) - min(stamps), 2) if len(stamps) >= 2 else None


def _json_documents(text: str) -> list[dict]:
    text = (text or '').strip()
    if not text:
        return []
    try:
        whole = json.loads(text)
        return [whole] if isinstance(whole, dict) else []
    except json.JSONDecodeError:
        pass
    start = text.find('{')
    if start > 0:
        try:
            tail = json.loads(text[start:])
            return [tail] if isinstance(tail, dict) else []
        except json.JSONDecodeError:
            pass
    docs = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith('{'):
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            docs.append(data)
    return docs


def evidence_for_output(stdout: str) -> dict | None:
    """Extract ``run_dir`` from maa-run output (compact or pretty JSON) and summarize it."""
    candidate = None
    for data in reversed(_json_documents(stdout)):
        if data.get('run_dir'):
            candidate = data
            break
    if not candidate:
        return None
    return summarize_run(Path(candidate['run_dir']))
