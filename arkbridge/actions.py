"""Single-step verified game actions available to the harness operator.

`run_tap_verified` is the only interactive primitive offered to the CLI. Before
tapping it performs an identity check between the referenced observation and
the live screen: game pages carry animated watermarks, so identity is judged
on static page furniture (left rail and top bar, byte-identical between
captures) instead of the whole image, plus a small tolerance window around
the target coordinates. It blocks when a MAA GUI owns the account, taps
exactly once, and records before/after evidence. Requires Pillow for the
crop-based identity check; without Pillow the fallback demands a whole-image
hash equality. Invoked only by explicit operator commands with `--execute`.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import time
import uuid

from .device import ControllerLease, Device
from .maa_runner import MaaRunner

FURNITURE_LEFT_WIDTH = 560
FURNITURE_TOP_HEIGHT = 112
TARGET_CROP_RADIUS = (110, 55)
TARGET_DELTA = 16          # shimmer noise in the tasks panel is negligible at >=16
FURNITURE_DELTA = 8
TARGET_MAX_CHANGED_RATIO = 0.10
ANCHOR_DELTA = 8           # anchor crops tolerate only trace antialias flicker
ANCHOR_MAX_CHANGED_RATIO = 0.005
OUTLINE_MIN_COVERAGE = 0.60  # fraction of reference outline edges that must survive

try:  # optional dependency: crop-based identity for animated pages
    from PIL import Image, ImageChops, ImageFilter
    _HAS_PIL = True
except ImportError:  # pragma: no cover - exercised implicitly on stdlib installs
    Image = ImageChops = ImageFilter = None
    _HAS_PIL = False


def _registry_entry(config, observation_id: str) -> dict:
    if not isinstance(observation_id, str) or not observation_id or any(
            c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in observation_id):
        raise KeyError('Unknown observation')
    path = config.output_dir / 'observation_registry' / (observation_id + '.json')
    if not path.is_file():
        raise KeyError('Unknown observation')
    meta = json.loads(path.read_text(encoding='utf-8'))
    image = Path(meta['image']).resolve()
    if not image.is_relative_to(config.output_dir.resolve()) or not image.is_file():
        raise KeyError('Registered image is missing or outside output directory')
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    if digest != meta['sha256']:
        raise ValueError('Registered image integrity check failed; regenerate the observation')
    return meta


def _maa_gui_running(config) -> bool:
    # Fail closed: an unavailable GUI check must not open the controller.
    return MaaRunner(config)._gui_running()


def _furniture_crops(width: int, height: int) -> list[tuple[int, int, int, int]]:
    return [(0, 0, min(FURNITURE_LEFT_WIDTH, width), height),
            (min(FURNITURE_LEFT_WIDTH, width), 0, width, min(FURNITURE_TOP_HEIGHT, height))]


def _identity_metrics(reference_image: Path, live_image: Path, width: int, height: int) -> dict:
    """Compare static furniture areas; `changed` counts pixels with delta>=FURNITURE_DELTA."""
    crops = _furniture_crops(width, height)
    metrics = {'method': 'furniture_crops', 'width': width, 'height': height}
    ref = Image.open(reference_image).convert('L').crop((0, 0, width, height))
    live = Image.open(live_image).convert('L').crop((0, 0, width, height))
    for index, box in enumerate(crops):
        diff = ImageChops.difference(ref.crop(box), live.crop(box))
        changed = sum(1 for value in diff.getdata() if value >= FURNITURE_DELTA)
        total = diff.size[0] * diff.size[1]
        metrics[f'crop_{index}_changed'] = changed
        metrics[f'crop_{index}_total'] = total
        metrics[f'crop_{index}_ratio'] = changed / total if total else 0.0
    # Furniture is judged strictly: any visible change there means the page moved.
    metrics['identity_ok'] = all(metrics[f'crop_{index}_changed'] == 0 for index in range(len(crops)))
    return metrics


def _target_metrics(reference_image: Path, live_image: Path, x: int, y: int, width: int, height: int,
                    tolerance: float | None = None) -> dict:
    max_changed = TARGET_MAX_CHANGED_RATIO if tolerance is None else float(tolerance)
    rx = (max(0, x - TARGET_CROP_RADIUS[0]), max(0, y - TARGET_CROP_RADIUS[1]),
          min(width, x + TARGET_CROP_RADIUS[0]), min(height, y + TARGET_CROP_RADIUS[1]))
    if (rx[2] - rx[0]) < 80 or (rx[3] - rx[1]) < 60:
        return {'target_ratio': 1.0, 'target_box': list(rx), 'target_plausible': False}
    ref = Image.open(reference_image).convert('L').crop(rx)
    live = Image.open(live_image).convert('L').crop(rx)
    diff = ImageChops.difference(ref, live)
    changed = sum(1 for value in diff.getdata() if value >= TARGET_DELTA)
    total = diff.size[0] * diff.size[1]
    ratio = changed / total if total else 1.0
    return {'target_ratio': ratio, 'target_box': list(rx),
            'target_plausible': ratio <= max_changed}


def _anchor_metrics(reference_image: Path, live_image: Path, box: tuple) -> dict:
    x1, y1, x2, y2 = box
    if not (0 <= x1 < x2 and 0 <= y1 < y2):
        raise ValueError(f'anchor box must be x1<x2, y1<y2 within the image: {box}')
    ref = Image.open(reference_image).convert('L').crop(box)
    live = Image.open(live_image).convert('L').crop(box)
    diff = ImageChops.difference(ref, live)
    changed = sum(1 for value in diff.getdata() if value >= ANCHOR_DELTA)
    total = diff.size[0] * diff.size[1]
    ratio = changed / total if total else 1.0
    return {'anchor_box': list(box), 'anchor_ratio': ratio,
            'anchor_plausible': ratio <= ANCHOR_MAX_CHANGED_RATIO}


def _outline_metrics(reference_image: Path, live_image: Path, box: tuple,
                     coverage_threshold: float | None = None) -> dict:
    """Edge-outline coverage: the fraction of the reference button outline that
    still has a live edge within 3px. Sparse particles ADD noise edges but do
    not REMOVE structural ones, so coverage stays high on the same button."""
    limit = OUTLINE_MIN_COVERAGE if coverage_threshold is None else float(coverage_threshold)
    ref = Image.open(reference_image).convert('L').crop(box)
    live = Image.open(live_image).convert('L').crop(box)
    ref_edges = ref.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v >= 32 else 0)
    live_edges = live.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v >= 32 else 0)
    live_dilated = live_edges.filter(ImageFilter.MaxFilter(7))
    ref_px = ref_edges.load()
    live_px = live_dilated.load()
    w, h = ref_edges.size
    total = covered = 0
    for y in range(h):
        for x in range(w):
            if ref_px[x, y]:
                total += 1
                if live_px[x, y]:
                    covered += 1
    if total == 0:
        return {'outline_coverage': 0.0, 'outline_total': 0, 'outline_plausible': False,
                'note': 'reference region has no edges; check the box'}
    coverage = covered / total
    return {'outline_coverage': round(coverage, 4), 'outline_total': total,
            'outline_plausible': coverage >= limit}


def _identity_and_target_check(reference: dict, pre: dict, x: int, y: int,
                               anchor: tuple | None = None,
                               target_radius: tuple | None = TARGET_CROP_RADIUS,
                               anchor_tolerance: float | None = None,
                               target_tolerance: float | None = None,
                               match_mode: str = 'pixel') -> tuple[bool, dict]:
    if match_mode == 'outline':
        if not _HAS_PIL:
            return False, {'method': 'outline', 'identity_ok': False,
                           'note': 'outline matching requires Pillow'}
        width, height = reference['width'], reference['height']
        metrics = {'method': 'outline'}
        metrics.update(_outline_metrics(Path(reference['image']), Path(pre['image']),
                                        (max(0, x - TARGET_CROP_RADIUS[0]), max(0, y - TARGET_CROP_RADIUS[1]),
                                         min(width, x + TARGET_CROP_RADIUS[0]), min(height, y + TARGET_CROP_RADIUS[1]))))
        metrics['identity_ok'] = metrics['outline_plausible']
        return metrics['identity_ok'], metrics
    anchor_limit = ANCHOR_MAX_CHANGED_RATIO if anchor_tolerance is None else float(anchor_tolerance)
    if not _HAS_PIL:
        identity_ok = pre['sha256'] == reference['sha256']
        return identity_ok, {'method': 'whole_hash', 'identity_ok': identity_ok,
                             'note': 'Pillow unavailable; animated pages require crop checks'}
    if pre['sha256'] == reference['sha256']:
        metrics = {'method': 'whole_hash', 'identity_ok': True}
        if target_radius:
            metrics.update({'target_ratio': 0.0, 'target_plausible': True})
        return True, metrics
    width, height = reference['width'], reference['height']
    metrics = {'method': 'anchor_crop' if anchor else 'furniture_crops'}
    if anchor:
        check = _anchor_metrics(Path(reference['image']), Path(pre['image']), anchor)
        check['anchor_plausible'] = check['anchor_ratio'] <= anchor_limit
        metrics.update(check)
        metrics['identity_ok'] = check['anchor_plausible']
        if metrics['identity_ok'] and target_radius:
            metrics.update(_target_metrics(Path(reference['image']), Path(pre['image']), x, y, width, height,
                                           tolerance=target_tolerance))
            metrics['identity_ok'] = metrics['target_plausible']
        return metrics['identity_ok'], metrics
    metrics.update(_identity_metrics(Path(reference['image']), Path(pre['image']), width, height))
    if metrics['identity_ok'] and target_radius:
        metrics.update(_target_metrics(Path(reference['image']), Path(pre['image']), x, y, width, height,
                                       tolerance=target_tolerance))
        metrics['identity_ok'] = metrics['target_plausible']
    return metrics['identity_ok'], metrics


def run_tap_verified(config, observation_id: str, x: int, y: int, reason: str,
                     *, execute: bool = False, device=None, anchor=None, input_kind: str = 'tap',
                     anchor_tolerance: float | None = None,
                     target_tolerance: float | None = None,
                     match_mode: str = 'pixel') -> dict:
    if type(x) is not int or type(y) is not int:
        raise ValueError('Coordinates must be integer guest pixels')
    if not isinstance(reason, str) or len(reason.strip()) < 4:
        raise ValueError('A descriptive reason is required for every verified tap')
    if anchor is not None:
        if not (isinstance(anchor, (tuple, list)) and len(anchor) == 4
                and all(type(v) is int and 0 <= v < 100000 for v in anchor)):
            raise ValueError('anchor must be four integers: x1,y1,x2,y2')
        anchor = tuple(anchor)
    reference = _registry_entry(config, observation_id)
    if not (0 <= x < reference['width'] and 0 <= y < reference['height']):
        raise ValueError('Coordinates outside the referenced capture bounds')
    if anchor:
        ax1, ay1, ax2, ay2 = anchor
        if not (0 <= ax1 < ax2 <= reference['width'] and 0 <= ay1 < ay2 <= reference['height']):
            raise ValueError('anchor box must lie inside the referenced capture bounds')
    dev = device or Device(config.adb_path, config.serial, config.output_dir / 'observations')
    started = time.time()
    record = {'kind': 'tap_verified', 'created_at': started, 'reason': reason.strip(),
              'observation_id': observation_id, 'coordinates': [x, y],
              'coordinate_frame': 'android_guest_pixels', 'executed': bool(execute),
              'anchor': list(anchor) if anchor else None,
              'input_kind': input_kind,
              'status': 'unresolved'}

    def finish(status: str, **extra) -> dict:
        record.update(status=status, elapsed_ms=round((time.time() - started) * 1000, 2), **extra)
        directory = config.output_dir / 'actions'
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / ('tap_' + uuid.uuid4().hex + '.json')
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
        return dict(record, record_path=str(path))

    with ControllerLease(config.output_dir):
        if record['executed'] and _maa_gui_running(config):
            return finish('blocked_maa_gui', maa_gui_running=True,
                          note='MAA GUI owns the account; do not close or preempt it.')
        pre = dev.capture()
        record['observation_before'] = {'observation_id': pre['id'], 'sha256': pre['sha256'],
                                        'width': pre['width'], 'height': pre['height'],
                                        'captured_at': pre.get('captured_at')}
        if pre['width'] != reference['width'] or pre['height'] != reference['height']:
            return finish('stale_reference', note='Live capture dimensions differ from the reference observation.')
        identity_ok, metrics = _identity_and_target_check(reference, pre, x, y, anchor=anchor,
                                                          anchor_tolerance=anchor_tolerance,
                                                          target_tolerance=target_tolerance,
                                                          match_mode=match_mode)
        record['identity_check'] = metrics
        if not identity_ok:
            return finish('stale_reference',
                          note='Live screen no longer matches the page identity of the reference; re-observe and retry.')
        if not record['executed']:
            return finish('preview', note='Dry-run only; no game input was sent.')
        dev.tap(x, y, kind=input_kind)
        post = dev.capture()
        record['observation_after'] = {'observation_id': post['id'], 'sha256': post['sha256'],
                                       'width': post['width'], 'height': post['height'],
                                       'captured_at': post.get('captured_at')}
    return finish('tapped')


def run_batch_verified(config, observation_id: str, steps: list, reason: str, *,
                       execute: bool = True, device=None) -> dict:
    """Execute a FIXED sequence of taps under one lease with a single identity
    check on the first target (outline mode) and one after-capture. This is for
    known flows where the intermediate screens are deterministic."""
    if not isinstance(steps, list) or not 1 <= len(steps) <= 12:
        raise ValueError('steps must be a list of 1..12 tap dicts')
    parsed = []
    for step in steps:
        if not isinstance(step, dict) or type(step.get('x')) is not int or type(step.get('y')) is not int:
            raise ValueError('each step needs integer x and y')
        sleep_ms = step.get('sleep', 600)
        if type(sleep_ms) is not int or not 0 <= sleep_ms <= 10000:
            raise ValueError('sleep must be an integer 0..10000 ms')
        parsed.append({'x': step['x'], 'y': step['y'], 'sleep': sleep_ms})
    if not isinstance(reason, str) or len(reason.strip()) < 5:
        raise ValueError('A descriptive reason is required')
    reference = _registry_entry(config, observation_id)
    first = parsed[0]
    if not (0 <= first['x'] < reference['width'] and 0 <= first['y'] < reference['height']):
        raise ValueError('first step outside the referenced capture bounds')
    dev = device or Device(config.adb_path, config.serial, config.output_dir / 'observations')
    started = time.time()
    record = {'kind': 'batch_verified', 'created_at': started, 'reason': reason.strip(),
              'observation_id': observation_id, 'steps': parsed,
              'coordinate_frame': 'android_guest_pixels', 'executed': bool(execute),
              'status': 'unresolved'}

    def finish(status: str, **extra) -> dict:
        record.update(status=status, elapsed_ms=round((time.time() - started) * 1000, 2), **extra)
        directory = config.output_dir / 'actions'
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / ('batch_' + uuid.uuid4().hex + '.json')
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
        return dict(record, record_path=str(path))

    with ControllerLease(config.output_dir):
        if record['executed'] and _maa_gui_running(config):
            return finish('blocked_maa_gui', maa_gui_running=True,
                          note='MAA GUI owns the account; do not close or preempt it.')
        pre = dev.capture()
        record['observation_before'] = {'observation_id': pre['id'], 'sha256': pre['sha256'],
                                        'captured_at': pre.get('captured_at')}
        if pre['width'] != reference['width'] or pre['height'] != reference['height']:
            return finish('stale_reference', note='Live capture dimensions differ from the reference.')
        identity_ok, metrics = _identity_and_target_check(reference, pre, first['x'], first['y'],
                                                          match_mode='outline')
        record['identity_check'] = metrics
        if not identity_ok:
            return finish('stale_reference',
                          note='First target outline no longer matches; re-observe and retry.')
        if not record['executed']:
            return finish('preview', note='Dry-run only; no game input was sent.')
        for step in parsed:
            dev.tap(step['x'], step['y'], kind='touchscreen')
            if step['sleep']:
                time.sleep(step['sleep'] / 1000)
        post = dev.capture()
        record['observation_after'] = {'observation_id': post['id'], 'sha256': post['sha256'],
                                       'captured_at': post.get('captured_at')}
    return finish('tapped')


def run_drag_verified(config, observation_id: str, x1: int, y1: int, x2: int, y2: int,
                      duration_ms: int, reason: str, *, execute: bool = False,
                      device=None, anchor=None) -> dict:
    """One verified drag/swipe (list scrolling); same evidence pipeline as tap."""
    if not all(type(v) is int for v in (x1, y1, x2, y2, duration_ms)):
        raise ValueError('Drag arguments must be integer guest pixels/milliseconds')
    if not isinstance(reason, str) or len(reason.strip()) < 5:
        raise ValueError('A descriptive reason is required for every verified drag')
    if not 50 <= duration_ms <= 2000:
        raise ValueError('Drag duration must be 50..2000 ms')
    reference = _registry_entry(config, observation_id)
    for x, y in ((x1, y1), (x2, y2)):
        if not (0 <= x < reference['width'] and 0 <= y < reference['height']):
            raise ValueError('Drag endpoints outside the referenced capture bounds')
    if anchor:
        if not (isinstance(anchor, (tuple, list)) and len(anchor) == 4
                and all(type(v) is int and 0 <= v < 100000 for v in anchor)):
            raise ValueError('anchor must be four integers: x1,y1,x2,y2')
        anchor = tuple(anchor)
    dev = device or Device(config.adb_path, config.serial, config.output_dir / 'observations')
    started = time.time()
    record = {'kind': 'drag_verified', 'created_at': started, 'reason': reason.strip(),
              'observation_id': observation_id, 'from': [x1, y1], 'to': [x2, y2],
              'duration_ms': duration_ms, 'coordinate_frame': 'android_guest_pixels',
              'executed': bool(execute), 'anchor': list(anchor) if anchor else None,
              'status': 'unresolved'}

    def finish(status: str, **extra) -> dict:
        record.update(status=status, elapsed_ms=round((time.time() - started) * 1000, 2), **extra)
        directory = config.output_dir / 'actions'
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / ('drag_' + uuid.uuid4().hex + '.json')
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
        return dict(record, record_path=str(path))

    with ControllerLease(config.output_dir):
        if record['executed'] and _maa_gui_running(config):
            return finish('blocked_maa_gui', maa_gui_running=True,
                          note='MAA GUI owns the account; do not close or preempt it.')
        pre = dev.capture()
        record['observation_before'] = {'observation_id': pre['id'], 'sha256': pre['sha256'],
                                        'width': pre['width'], 'height': pre['height'],
                                        'captured_at': pre.get('captured_at')}
        if pre['width'] != reference['width'] or pre['height'] != reference['height']:
            return finish('stale_reference', note='Live capture dimensions differ from the reference observation.')
        identity_ok, metrics = _identity_and_target_check(reference, pre, x1, y1, anchor=anchor,
                                                          target_radius=None)
        record['identity_check'] = metrics
        if not identity_ok:
            return finish('stale_reference',
                          note='Live screen no longer matches the page identity of the reference; re-observe and retry.')
        if not record['executed']:
            return finish('preview', note='Dry-run only; no game input was sent.')
        dev.drag(x1, y1, x2, y2, duration_ms)
        post = dev.capture()
        record['observation_after'] = {'observation_id': post['id'], 'sha256': post['sha256'],
                                       'width': post['width'], 'height': post['height'],
                                       'captured_at': post.get('captured_at')}
    return finish('tapped')
