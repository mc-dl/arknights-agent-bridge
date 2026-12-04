"""Detect common blocking overlays (sync dialog, announcement popup) and dismiss them.

Templates live in ``data/templates/overlay_*.png`` and are matched with the same
NCC used elsewhere. Dismissal only taps the known close/confirm control; anything
unrecognized is reported as unknown and left untouched.
"""
from __future__ import annotations

import time
from pathlib import Path

from PIL import Image

from . import templates as tpl

TEMPLATES = Path(__file__).resolve().parents[1] / 'data' / 'templates'
OVERLAYS = (
    {'name': 'sync_dialog', 'template': TEMPLATES / 'overlay_sync.png',
     'action': (960, 790)},
    {'name': 'announcement', 'template': TEMPLATES / 'overlay_announce.png',
     'action': (1810, 105)},
)
THRESHOLD = 0.80


def _score(image: Image.Image, template_path: Path) -> float:
    if not template_path.is_file():
        return 0.0
    try:
        template = Image.open(template_path).convert('L')
        scores = tpl._ncc(tpl._gray_array(image.convert('L')), tpl._gray_array(template))
        return float(scores.max())
    except Exception:  # noqa: BLE001
        return 0.0


def detect(image_path: str | Path) -> list[dict]:
    path = Path(image_path)
    if not path.is_file():
        return []
    try:
        image = Image.open(path).convert('RGB')
    except Exception:  # noqa: BLE001
        return []
    found = []
    for overlay in OVERLAYS:
        score = _score(image, overlay['template'])
        if score >= THRESHOLD:
            found.append({'name': overlay['name'], 'score': round(score, 3),
                          'action': overlay['action']})
    return found


def ensure_ready(config, run_dir: str | Path) -> dict:
    """Dismiss a lingering settlement screen so MAA starts from the stage page.

    Runs inside the controller lease; never raises.
    """
    from .device import ControllerLease, Device
    from .verify import settlement_check
    out_dir = Path(run_dir) / 'overlays'
    out_dir.mkdir(parents=True, exist_ok=True)
    tapped = 0
    try:
        with ControllerLease(getattr(config, 'output_dir', out_dir.parent)):
            device = Device(config.adb_path, config.serial, out_dir)
            for _ in range(3):
                shot = device.capture()
                image_path = shot.get('image') or shot.get('path')
                if not image_path:
                    break
                checked = settlement_check(image_path)
                if checked.get('status') not in ('full_clear', 'victory'):
                    break
                device.tap(960, 950)
                tapped += 1
                time.sleep(1.5)
        return {'status': 'ready', 'settlement_screens_dismissed': tapped}
    except Exception as exc:  # noqa: BLE001
        return {'status': 'unknown', 'error': type(exc).__name__}


def dismiss(config, run_dir: str | Path) -> dict:
    """Capture once and dismiss any recognized overlay; never raises."""
    from .device import ControllerLease, Device
    out_dir = Path(run_dir) / 'overlays'
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        with ControllerLease(getattr(config, 'output_dir', out_dir.parent)):
            return _dismiss_locked(config, out_dir)
    except Exception as exc:  # noqa: BLE001 - lease busy or device error: do not tap
        return {'detected': [], 'dismissed': [], 'status': 'blocked',
                'error': type(exc).__name__}


def _dismiss_locked(config, out_dir: Path) -> dict:
    from .device import Device
    try:
        device = Device(config.adb_path, config.serial, out_dir)
        shot = device.capture()
        image_path = shot.get('image') or shot.get('path')
        found = detect(image_path) if image_path else []
        dismissed = []
        for overlay in found:
            x, y = overlay['action']
            try:
                device.tap(x, y)
                dismissed.append(overlay['name'])
            except Exception:  # noqa: BLE001
                pass
        remaining = []
        if dismissed:
            try:
                time.sleep(0.8)
                recheck = device.capture()
                recheck_path = recheck.get('image') or recheck.get('path')
                remaining = [item['name'] for item in detect(recheck_path)] if recheck_path else []
            except Exception:  # noqa: BLE001
                remaining = ['unknown']
        return {'detected': [item['name'] for item in found], 'dismissed': dismissed,
                'remaining': remaining, 'status': 'ok', 'image': image_path}
    except Exception as exc:  # noqa: BLE001
        return {'detected': [], 'dismissed': [], 'status': 'unknown',
                'error': type(exc).__name__}
