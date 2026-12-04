"""Agent-facing run ledger: durable, resumable session directories.

Layout (default under ``data/runs``)::

    <run_id>/
      meta.json      # task name, params, state, timings, dry_run flag
      plan.json      # the exact steps the agent agreed to run
      events.jsonl   # append-only event log (created/state/step/summary)
      summary.json   # written by finish(): what was done / not done
      artifacts/     # screenshots / stdout captured during the run

``state`` moves through ``planned -> running -> succeeded|failed|aborted``.
A run left in ``planned`` or ``running`` can be resumed after a crash;
terminal runs are never replayed.

The low-level ``arkbridge.runs`` module remains the JSON primitive used by
craft/flow/maa-runner; this module is the higher-level session ledger.
"""
from __future__ import annotations

import json
import os
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

STATES = ('planned', 'running', 'succeeded', 'failed', 'aborted', 'needs_review')
TERMINAL = frozenset({'succeeded', 'failed', 'aborted', 'needs_review'})


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, path)


@dataclass
class Run:
    run_id: str
    task: str
    params: dict
    state: str
    dry_run: bool
    created_at: str
    updated_at: str
    root: Path
    steps: list = field(default_factory=list)
    outputs: list = field(default_factory=list)

    @property
    def meta_path(self) -> Path:
        return self.root / 'meta.json'

    @property
    def plan_path(self) -> Path:
        return self.root / 'plan.json'

    @property
    def events_path(self) -> Path:
        return self.root / 'events.jsonl'

    @property
    def summary_path(self) -> Path:
        return self.root / 'summary.json'

    @property
    def artifacts_dir(self) -> Path:
        return self.root / 'artifacts'

    @property
    def lock_path(self) -> Path:
        return self.root / 'run.lock'

    def acquire(self) -> bool:
        """Best-effort per-run mutex; False when another process holds it."""
        try:
            handle = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        os.write(handle, str(os.getpid()).encode('ascii'))
        os.close(handle)
        return True

    def release(self) -> None:
        try:
            self.lock_path.unlink()
        except FileNotFoundError:
            pass

    def save(self) -> None:
        self.updated_at = _now()
        _atomic_write(self.meta_path, {
            'run_id': self.run_id,
            'task': self.task,
            'params': self.params,
            'state': self.state,
            'dry_run': self.dry_run,
            'created_at': self.created_at,
            'updated_at': self.updated_at,
            'steps': self.steps,
            'outputs': self.outputs,
        })

    def event(self, kind: str, **payload) -> None:
        record = {'at': _now(), 'kind': kind, **payload}
        self.root.mkdir(parents=True, exist_ok=True)
        with self.events_path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + '\n')

    def set_state(self, state: str) -> None:
        if state not in STATES:
            raise ValueError(f'unknown run state: {state}')
        if self.state in TERMINAL and state != self.state:
            raise ValueError(f'run {self.run_id} already terminal ({self.state})')
        self.state = state
        self.save()
        self.event('state', state=state)

    def add_output(self, path: Path, note: str = '') -> None:
        rel = path.relative_to(self.root).as_posix() if path.is_relative_to(self.root) else str(path)
        self.outputs.append({'path': rel, 'note': note})
        self.save()

    def write_summary(self, *, done: list, not_done: list, note: str = '') -> dict:
        summary = {
            'run_id': self.run_id,
            'task': self.task,
            'state': self.state,
            'dry_run': self.dry_run,
            'done': done,
            'not_done': not_done,
            'note': note,
            'finished_at': _now(),
        }
        _atomic_write(self.summary_path, summary)
        self.event('summary', done=done, not_done=not_done)
        return summary


def new_run(task: str, params: dict, runs_root: Path, *, dry_run: bool = True,
            steps: list | None = None) -> Run:
    runs_root = Path(runs_root)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    run_id = f'{stamp}-{task.replace(" ", "_")}-{secrets.token_hex(2)}'
    root = runs_root / run_id
    root.mkdir(parents=True, exist_ok=False)
    run = Run(
        run_id=run_id, task=task, params=dict(params), state='planned',
        dry_run=dry_run, created_at=_now(), updated_at=_now(), root=root,
        steps=list(steps or []),
    )
    run.save()
    _atomic_write(run.plan_path, {'task': task, 'params': params,
                                  'steps': run.steps, 'dry_run': dry_run})
    run.event('created', task=task, params=params, dry_run=dry_run)
    return run


def load_run(run_dir: Path) -> Run:
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / 'meta.json').read_text(encoding='utf-8'))
    return Run(
        run_id=meta['run_id'], task=meta['task'], params=meta.get('params', {}),
        state=meta['state'], dry_run=meta.get('dry_run', True),
        created_at=meta['created_at'], updated_at=meta['updated_at'],
        root=run_dir, steps=meta.get('steps', []), outputs=meta.get('outputs', []),
    )


def list_runs(runs_root: Path, limit: int = 20, *, task: str | None = None,
              state: str | None = None) -> list[dict]:
    runs_root = Path(runs_root)
    if not runs_root.is_dir():
        return []
    rows = []
    for path in sorted(runs_root.iterdir(), key=lambda p: p.name, reverse=True):
        meta = path / 'meta.json'
        if not meta.is_file():
            continue
        try:
            data = json.loads(meta.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            continue
        if task is not None and data.get('task') != task:
            continue
        if state is not None and data.get('state') != state:
            continue
        rows.append({
            'run_id': data.get('run_id', path.name),
            'task': data.get('task', ''),
            'state': data.get('state', ''),
            'dry_run': data.get('dry_run', True),
            'updated_at': data.get('updated_at', ''),
            'path': str(path),
        })
        if len(rows) >= limit:
            break
    return rows


def read_events(run: Run, limit: int = 20) -> list[dict]:
    rows = []
    if run.events_path.is_file():
        for line in run.events_path.read_text(encoding='utf-8').splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows[-limit:]


def resume_plan(run: Run) -> dict:
    events = []
    if run.events_path.is_file():
        for line in run.events_path.read_text(encoding='utf-8').splitlines():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    done_steps = [e.get('step') for e in events if e.get('kind') == 'step' and e.get('ok')]
    done_steps = [s for s in done_steps if s is not None]
    remaining = [s for s in run.steps if s not in done_steps]
    return {
        'run_id': run.run_id,
        'task': run.task,
        'state': run.state,
        'dry_run': run.dry_run,
        'done_steps': done_steps,
        'remaining_steps': remaining,
        'continue_remaining': run.state in ('planned', 'running') and bool(remaining),
        'terminal': run.state in TERMINAL,
        'needs_review': run.state == 'needs_review',
        'events': len(events),
    }


def finish(run: Run, *, done: list, not_done: list, note: str = '') -> dict:
    """Close a run with a human conclusion. Requires a note and at least one item."""
    if not (note or '').strip():
        raise ValueError('finish requires a non-empty note describing the evidence-based conclusion')
    done = [item for item in (done or []) if str(item).strip()]
    not_done = [item for item in (not_done or []) if str(item).strip()]
    if not done and not not_done:
        raise ValueError('finish requires at least one done/not_done item')
    if run.state not in TERMINAL:
        run.set_state('succeeded' if not not_done else 'failed')
    run.release()
    return run.write_summary(done=done, not_done=not_done, note=note)
