"""Plan and execute one bounded workshop crafting task."""
from __future__ import annotations

import json
from pathlib import Path
import re
import time
import uuid

from .device import ControllerLease, Device
from .maa_runner import MaaRunner
from .runs import read_run, write_report

QUALITY_XY = {'all': (1755, 170), 'common': (1755, 275), 'rare': (1755, 325),
              'epic': (1755, 427), 'legend': (1755, 480)}
CATEGORY_XY = {'base': (170, 210), 'elite': (170, 372), 'skill': (170, 490),
               'chip': (170, 600), 'furniture': (170, 700)}
MAX_BATCHES = 99


def craft_status(config, run_id: str) -> dict:
    if not re.fullmatch(r'craft_[0-9a-f]{32}', run_id):
        raise ValueError('Invalid craft run ID')
    return read_run(config, run_id)


def plan_craft(config, card_template: str, category: str, quality: str, batches: int) -> dict:
    """Describe the requested operation without contacting the emulator."""
    if category not in CATEGORY_XY or quality not in QUALITY_XY:
        raise ValueError('Unknown workshop category or quality')
    if type(batches) is not int or not 1 <= batches <= MAX_BATCHES:
        raise ValueError(f'batches must be an integer in 1..{MAX_BATCHES}')
    if not isinstance(card_template, str) or not re.fullmatch(r'card_[a-zA-Z0-9_-]+', card_template):
        raise ValueError('Use a registered card_* recipe template')

    directory = config.output_dir.parent / 'templates'
    index = directory / 'index.json'
    templates = json.loads(index.read_text(encoding='utf-8')) if index.is_file() else {}
    names = ['panel_slot', card_template, 'start_btn', 'popup_title']
    if card_template == 'card_vol3':
        names.append('panel_vol3')
    if batches > 1:
        names.append('plus_btn')
    missing = [name for name in names if name not in templates
               or not (directory / templates[name]['file']).is_file()]
    return {
        'schema_version': 1, 'task': 'craft-item',
        'status': 'blocked_missing_templates' if missing else 'preview',
        'card_template': card_template, 'category': category, 'quality': quality,
        'requested_batches': batches, 'confirmed_batches': None,
        'executed': False, 'submission_attempted': False, 'submitted': False,
        'completed': False, 'business_verified': False, 'missing_templates': missing,
        'preconditions': ['empty_workshop_panel', '1920x1080', 'exclusive_controller'],
        'verification': 'reward_popup_only',
    }


class WorkshopBlocked(RuntimeError):
    """A required observation was missing before submitting the craft."""


def craft_item(config, card_template: str, category: str, quality: str, batches: int,
               execute: bool = False) -> dict:
    if type(execute) is not bool:
        raise ValueError('execute must be boolean')
    result = plan_craft(config, card_template, category, quality, batches)
    if not execute or result['status'] != 'preview':
        return result

    from .templates import locate

    run_id = 'craft_' + uuid.uuid4().hex
    directory = config.output_dir / run_id
    directory.mkdir(parents=True)
    record = directory / 'report.json'
    result.update(run_id=run_id, record_path=str(record), log=[], status='checking')
    device = Device(config.adb_path, config.serial, directory)

    def save():
        write_report(record, result)

    def capture():
        frame = device.capture()
        if (frame['width'], frame['height']) != (1920, 1080):
            raise WorkshopBlocked('Expected a 1920x1080 emulator screen')
        return frame

    def match(frame, name, threshold):
        found = locate(config, name, threshold=threshold, image_path=frame['image'])
        result['log'].append({'template': name, 'score': found['score'],
                              'matched': found['matched'], 'observation': frame})
        return found

    def require(frame, name, threshold):
        found = match(frame, name, threshold)
        if not found['matched']:
            raise WorkshopBlocked(f'Required template not found: {name}')
        return found['center']

    def tap(point, wait):
        result['executed'] = True
        device.tap(*point, kind='touchscreen')
        time.sleep(wait)

    save()
    try:
        with ControllerLease(config.output_dir):
            maa = MaaRunner(config)
            if maa._gui_running():
                raise WorkshopBlocked('MAA GUI owns the controller')
            frame = capture()
            if match(frame, 'popup_title', 0.90)['matched']:
                raise WorkshopBlocked('A reward popup was already present before navigation')
            tap(require(frame, 'panel_slot', 0.85), 1.8)
            tap(CATEGORY_XY[category], 1.6)
            tap((1755, 60), 1.4)
            tap(QUALITY_XY[quality], 1.8)
            tap(require(capture(), card_template, 0.80), 2.0)
            if card_template == 'card_vol3':
                require(capture(), 'panel_vol3', 0.85)
            for _ in range(batches - 1):
                tap(require(capture(), 'plus_btn', 0.85), 0.4)

            frame = capture()
            if match(frame, 'popup_title', 0.90)['matched']:
                raise WorkshopBlocked('A reward popup was already present before submission')
            start = require(frame, 'start_btn', 0.80)
            if maa._gui_running():
                raise WorkshopBlocked('MAA GUI owns the controller')
            result.update(status='submission_pending', submission_attempted=True)
            save()
            tap(start, 0)
            result.update(status='submitted_pending_verification', submitted=True)
            save()

            for _ in range(4):
                time.sleep(1.5)
                if match(capture(), 'popup_title', 0.90)['matched']:
                    result['status'] = 'reward_popup_observed'
                    break
            else:
                result['status'] = 'needs_review'
                result['reason'] = 'Reward popup not observed after submission'
    except (FileExistsError, WorkshopBlocked) as exc:
        result.update(status='needs_review' if result['submission_attempted'] else 'blocked',
                      reason=str(exc))
    except (Exception, KeyboardInterrupt) as exc:
        result.update(status='needs_review' if result['submission_attempted'] else 'failed',
                      reason=type(exc).__name__)
        if isinstance(exc, KeyboardInterrupt):
            raise
    finally:
        save()
    return result
