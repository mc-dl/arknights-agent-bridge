"""Declarative daily-flow runner: solidify repeated routines into data files.

A flow file is JSON:
{
  "name": "daily-claims",
  "preconditions": ["maa_gui_closed"],
  "steps": [
    {"action": "tap", "x": 150, "y": 165, "match_mode": "outline", "after_sleep_ms": 3000},
    {"action": "tap", "x": 1400, "y": 620, "match_mode": "outline", "after_sleep_ms": 3000},
    {"action": "settle", "max_wait_ms": 6000, "threshold": 0.03}
  ],
  "verify": {"observation_required": true}
}

`run_flow` records an input intent before each tap and saves step evidence
as it runs. A paused report identifies the step to inspect. Restarting the
command creates a separate run from step one.
"""
from __future__ import annotations

import json
from pathlib import Path
import time
import uuid

from .actions import _maa_gui_running, run_tap_verified
from .runs import write_report

MIN_STEP_SLEEP_MS = 500
SETTLE_THRESHOLD = 0.03


def _changed_ratio(a_path: Path, b_path: Path) -> float:
    from PIL import Image, ImageChops
    a = Image.open(a_path).convert('L')
    b = Image.open(b_path).convert('L')
    diff = ImageChops.difference(a, b)
    hist = diff.histogram()
    total = diff.size[0] * diff.size[1]
    return sum(hist[8:]) / total if total else 1.0


def _settle(config, max_wait_ms: int, threshold: float) -> dict:
    """Capture repeatedly until two frames 700ms apart differ < threshold."""
    from .device import ControllerLease, Device
    device = Device(config.adb_path, config.serial, config.output_dir / 'observations')
    started = time.time()
    attempts = 0
    with ControllerLease(config.output_dir):
        prev = device.capture()
        while True:
            attempts += 1
            time.sleep(0.7)
            curr = device.capture()
            ratio = _changed_ratio(Path(prev['image']), Path(curr['image']))
            prev = curr
            if ratio < threshold:
                return {'settled': True, 'attempts': attempts, 'ratio': round(ratio, 4)}
            if (time.time() - started) * 1000 >= max_wait_ms:
                return {'settled': False, 'attempts': attempts, 'ratio': round(ratio, 4)}


def load_flow(path: str | Path) -> dict:
    data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict) or data.get('name') and not isinstance(data['name'], str):
        raise ValueError('flow file must be a JSON object with a name')
    if not isinstance(data.get('steps'), list) or not data['steps']:
        raise ValueError('flow must contain a nonempty steps list')
    return data


def run_flow(config, flow: dict, *, execute: bool = True) -> dict:
    if type(execute) is not bool:
        raise ValueError('execute must be boolean')
    name = flow.get('name', 'flow')
    steps = flow['steps']
    for step in steps:
        if not isinstance(step, dict) or step.get('action', 'tap') not in {
                'wait', 'settle', 'expect-template', 'tap-template', 'tap'}:
            raise ValueError('Flow contains an unsupported step')
    run_id = 'flow_' + uuid.uuid4().hex
    directory = config.output_dir / run_id
    directory.mkdir(parents=True)
    path = directory / 'report.json'
    record = {'schema_version': 1, 'kind': 'flow_run', 'run_id': run_id,
              'record_path': str(path), 'flow': name, 'execute_requested': execute,
              'executed': False, 'input_uncertain': False, 'business_verified': False,
              'started_at': time.time(), 'status': 'running', 'steps': [],
              'active_step': None, 'next_step': 1, 'resumable': False}

    for number, step in enumerate(steps, start=1):
        action = step.get('action', 'tap')
        input_step = execute and action in ('tap', 'tap-template')
        record.update(active_step=number, next_step=None,
                      status='input_pending' if input_step else 'running',
                      input_uncertain=input_step)
        write_report(path, record)
        try:
            outcome = _run_step(config, name, number, step, action, execute)
        except (Exception, KeyboardInterrupt) as exc:
            record.update(status='needs_review' if input_step or record['executed'] else 'failed',
                          error=type(exc).__name__)
            write_report(path, record)
            if isinstance(exc, KeyboardInterrupt):
                raise
            return record

        record['steps'].append({'step': number, 'action': action, **outcome})
        record['executed'] |= outcome.get('status') == 'tapped'
        record['input_uncertain'] = False
        if outcome.get('status', '').startswith('paused_'):
            record.update(status=outcome['status'], next_step=number)
            break
        record.update(status='running', active_step=None, next_step=number + 1)
        write_report(path, record)
        if input_step:
            time.sleep(max(step.get('after_sleep_ms', MIN_STEP_SLEEP_MS), MIN_STEP_SLEEP_MS) / 1000)
    else:
        record.update(status='completed' if execute else 'preview', next_step=None)
    write_report(path, record)
    return record


def _run_step(config, name, number, step, action, execute):
    if action == 'wait':
        ms = step.get('ms', 1000)
        if execute:
            time.sleep(max(0, min(30000, ms)) / 1000)
        return {'ms': ms}
    if action == 'settle':
        outcome = _settle(config, step.get('max_wait_ms', 6000),
                          step.get('threshold', SETTLE_THRESHOLD))
        if not outcome['settled']:
            outcome['status'] = 'paused_unsettled'
        return outcome
    if action in ('expect-template', 'tap-template'):
        return _template_step(config, step, action, execute)

    observation_id = step.get('observation_id') or _fresh_observation(config)
    result = run_tap_verified(
        config, observation_id, step['x'], step['y'], step.get('reason', f'{name} step {number}'),
        execute=execute, anchor=step.get('anchor'),
        anchor_tolerance=step.get('anchor_tolerance'),
        target_tolerance=step.get('target_tolerance'),
        match_mode=step.get('match_mode', 'outline'),
        input_kind=step.get('input_kind', 'touchscreen'))
    status = result['status']
    expected = 'tapped' if execute else 'preview'
    return {'x': step['x'], 'y': step['y'], 'record_path': result['record_path'],
            'status': status if status == expected else f'paused_{status}'}


def _template_step(config, step, action, execute):
    from .device import ControllerLease, Device
    from .templates import locate

    should_tap = execute and action == 'tap-template'
    device = Device(config.adb_path, config.serial, config.output_dir / 'observations')
    with ControllerLease(config.output_dir):
        if should_tap and _maa_gui_running(config):
            return {'status': 'paused_blocked_maa_gui'}
        captured = device.capture()
        found = locate(config, step['template'], threshold=step.get('threshold', 0.85),
                       roi=tuple(step['roi']) if step.get('roi') else None,
                       image_path=captured['image'])
        evidence = dict(found, reason=step.get('reason', step['template']),
                        observation_id=captured['id'])
        if not found['matched']:
            evidence['status'] = ('paused_template_miss' if action == 'tap-template'
                                  else 'paused_expectation_failed')
        elif should_tap:
            x, y = found['center']
            device.tap(x + int(step.get('dx', 0)), y + int(step.get('dy', 0)), kind='touchscreen')
            evidence['status'] = 'tapped'
        return evidence

def _fresh_observation(config) -> str:
    from .device import ControllerLease, Device
    device = Device(config.adb_path, config.serial, config.output_dir / 'observations')
    with ControllerLease(config.output_dir):
        result = device.capture()
        result['observation_id'] = result['id']
        directory = config.output_dir / 'observation_registry'
        directory.mkdir(parents=True, exist_ok=True)
        (directory / (result['id'] + '.json')).write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result['id']

