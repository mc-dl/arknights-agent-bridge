"""Zero-resource macro tasks: sequential, fail-fast, budget-guarded.

Only tasks that declare ``consumes_sanity=False`` and are not in the resource
deny-list may run inside a macro. Any doubt about a step aborts the whole macro
before dispatching it.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from . import tasks as tasklib

DENY = {'maa-fight', 'copilot-run', 'craft-vol3', 'maa-recruit', 'maa-mall'}
SAFE_STEPS = ['maa-startup', 'maa-inventory']
BUDGET = {'sanity': 0, 'stone': 0, 'medicine': 0, 'permits': 0, 'credits': 0}


def _guard(step: str) -> str | None:
    spec = tasklib.TASKS.get(step)
    if spec is None:
        return f'unknown step: {step}'
    if step in DENY:
        return f'{step} is in the resource deny-list'
    if spec.consumes_sanity is not False:
        return f'{step} may consume resources ({spec.consumes_sanity})'
    return None


def run_daily_safe(*, execute: bool = False, timeout: float = 600,
                   runs_root: Path | None = None, config_path: Path | None = None,
                   confirm: bool = False) -> dict:
    if execute and not confirm:
        raise ValueError('daily-safe executes device tasks; pass confirm=True (CLI: --confirm)')
    for step in SAFE_STEPS:
        reason = _guard(step)
        if reason:
            raise ValueError(f'budget guard rejected macro: {reason}')

    runs_root = Path(runs_root or tasklib.REPO_ROOT / 'data' / 'runs')
    if not execute:
        plans = [tasklib.plan(step, {}, runs_root, dry_run=True, create=False,
                              config_path=config_path, preflight=True)
                 for step in SAFE_STEPS]
        return {'task': 'daily-safe', 'state': 'planned', 'budget': BUDGET,
                'steps': [{'task': step, 'state': 'planned', 'argv': plan.get('argv')}
                          for step, plan in zip(SAFE_STEPS, plans)],
                'note': 'dry_run: no device input; pass --execute to run the macro'}
    ledger = tasklib.runlib.new_run('daily-safe', {'steps': SAFE_STEPS}, runs_root,
                                    dry_run=False, steps=[f'macro: {SAFE_STEPS}'])
    if not ledger.acquire():
        return {'task': 'daily-safe', 'state': 'needs_review',
                'hint': 'another process holds this macro run lock'}
    started = time.time()
    results = []
    try:
        ledger.set_state('running')
        for step in SAFE_STEPS:
            ledger.event('macro_step', step=step)
            result = tasklib.run(step, {}, execute=execute, timeout=timeout,
                                 preflight=True, config_path=config_path)
            results.append({'task': step, 'state': result.get('state'),
                            'run_id': result.get('run_id')})
            if result.get('state') != 'succeeded':
                state = result.get('state') or 'failed'
                ledger.write_summary(done=[r['task'] for r in results if r['state'] == 'succeeded'],
                                     not_done=[step], note=f'macro stopped at {step}: {state}')
                ledger.set_state('needs_review' if state == 'needs_review' else 'failed')
                return {'task': 'daily-safe', 'state': ledger.state, 'steps': results,
                        'run_id': ledger.run_id, 'elapsed': round(time.time() - started, 2),
                        'hint': result.get('hint') or f'{step} did not succeed'}
        ledger.write_summary(done=[r['task'] for r in results], not_done=[],
                             note=f'macro completed: {json.dumps(results, ensure_ascii=False)}')
        ledger.set_state('succeeded')
        tasklib._record_state(ledger, 'daily-safe', 'succeeded',
                              round(time.time() - started, 2),
                              {'chain_verified': True}, 'macro: all safe steps succeeded')
        return {'task': 'daily-safe', 'state': 'succeeded', 'steps': results,
                'run_id': ledger.run_id, 'elapsed': round(time.time() - started, 2),
                'budget': BUDGET}
    finally:
        ledger.release()
