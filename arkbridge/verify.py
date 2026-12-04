"""Business verification for battle results: count clear stars on the result screen.

MaaCore returning to the stage page after a Fight leaves the stage detail screen
visible (three blue diamonds for a 3-star clear). We count filled diamonds in the
top-right star row; this is a *business* check on top of `chain_verified`.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from PIL import Image

SETTLEMENT_STARS = ((135, 450), (220, 450), (305, 450))
TEMPLATES = Path(__file__).resolve().parents[1] / 'data' / 'templates'
SETTLEMENT_TEMPLATE = TEMPLATES / 'settlement_title.png'
DEFEAT_TEMPLATE = TEMPLATES / 'battle_failed.png'


def _template_score(frame: Image.Image, template_path: Path) -> float:
    """NCC score of a template against a frame (0..1)."""
    if not template_path.is_file():
        return 0.0
    try:
        from .templates import _gray_array, _ncc
        template = Image.open(template_path).convert('L')
        scores = _ncc(_gray_array(frame.convert('L')), _gray_array(template))
        return float(scores.max())
    except Exception:  # noqa: BLE001
        return 0.0


def _title_score(frame: Image.Image) -> float:
    return _template_score(frame, SETTLEMENT_TEMPLATE)


def settlement_check(frame_path: str | Path) -> dict:
    path = Path(frame_path)
    if not path.is_file():
        return {'status': 'unknown', 'reason': 'frame missing', 'business_verified': False}
    try:
        image = Image.open(path).convert('RGB')
    except Exception as exc:  # noqa: BLE001
        return {'status': 'unknown', 'reason': f'unreadable: {type(exc).__name__}',
                'business_verified': False}
    if image.size != (1920, 1080):
        image = image.resize((1920, 1080))
    filled = 0
    for x, y in SETTLEMENT_STARS:
        roi = image.crop((x - 40, y - 40, x + 40, y + 40))
        pixels = list(roi.getdata())
        if sum(1 for rgb in pixels if FILLED(rgb)) > len(pixels) * 0.15:
            filled += 1
    defeat_score = _template_score(image, DEFEAT_TEMPLATE)
    if defeat_score >= 0.75:
        return {'stars': filled, 'defeat_score': round(defeat_score, 3),
                'status': 'defeat', 'scope': 'settlement_page',
                'business_verified': False, 'observation_status': 'recognized'}
    score = _title_score(image)
    verified = score >= 0.85 and filled >= 1
    status = ('full_clear' if filled >= 3 else 'victory') if verified else 'unknown'
    return {'stars': filled, 'title_score': round(score, 3), 'status': status,
            'scope': 'settlement_page', 'business_verified': verified,
            'observation_status': 'recognized' if verified else 'unknown'}

# Star centers on the 1920x1080 stage-detail screen (guest pixels).
STAR_CENTERS = ((1562, 160), (1655, 160), (1747, 160))
FILLED = lambda rgb: rgb[2] > 120 and rgb[1] > 100 and rgb[0] < 110  # blue diamond


def count_stars(image_path: str | Path) -> dict:
    path = Path(image_path)
    if not path.is_file():
        return {'stars': None, 'error': 'image missing'}
    try:
        image = Image.open(path).convert('RGB')
    except Exception as exc:  # noqa: BLE001
        return {'stars': None, 'error': f'unreadable: {type(exc).__name__}'}
    if image.size != (1920, 1080):
        image = image.resize((1920, 1080))
    filled = 0
    samples = []
    for x, y in STAR_CENTERS:
        roi = image.crop((x - 30, y - 30, x + 30, y + 30))
        pixels = list(roi.getdata())
        blue = sum(1 for rgb in pixels if FILLED(rgb))
        samples.append(blue)
        if blue > len(pixels) * 0.15:
            filled += 1
    return {'stars': filled, 'blue_pixels': samples}


def settle_from_run(maa_run_dir: str | Path) -> dict:
    """Settlement evidence for a MaaCore run.

    Note: only ``Fight`` emits the ``EndOfAction`` callback we capture frames on.
    ``Copilot`` stops at battle start in this MAA version, so it has no settlement
    frames; its result is reported as unknown rather than inferred from the stage page.
    """
    run_dir = Path(maa_run_dir)
    result_path = run_dir / 'result.json'
    if not result_path.is_file():
        return {'stars': None, 'status': 'unknown', 'reason': 'result.json missing'}
    try:
        result = json.loads(result_path.read_text(encoding='utf-8-sig'))
    except (OSError, json.JSONDecodeError):
        return {'stars': None, 'status': 'unknown', 'reason': 'result.json unreadable'}
    frames = [Path(p) for p in (result.get('settlement_frames') or []) if Path(p).is_file()]
    if not frames:
        frames = sorted((run_dir / 'observations').glob('settlement_*.png'))
    if frames:
        groups: dict[int, list[Path]] = {}
        for frame in frames:
            match = re.search(r'settlement_b(\d+)_', frame.name)
            index = int(match.group(1)) if match else 1
            groups.setdefault(index, []).append(frame)
        settlements = [settlement_check(batch[0]) for _, batch in sorted(groups.items())]
        failed = [index + 1 for index, item in enumerate(settlements)
                  if not item.get('business_verified')]
        params = result.get('params') if isinstance(result.get('params'), dict) else {}
        combined = {
            'failed_battles': failed,
            'stars': settlements[0].get('stars') if settlements else None,
            'status': ('full_clear' if settlements and not failed
                       and all(item.get('status') == 'full_clear' for item in settlements) else
                       'partial' if settlements and failed and any(
                           item.get('business_verified') for item in settlements) else
                       'defeat' if settlements and len(failed) == len(settlements) else
                       'unknown'),
            'scope': 'settlement_page',
            'business_verified': bool(settlements) and all(item.get('business_verified') for item in settlements),
            'settlements': settlements,
            'battle': {'stage': params.get('stage'), 'times': params.get('times')},
            'frames': [str(path) for path in frames],
        }
        if not combined['business_verified']:
            combined['observation_status'] = 'unknown'
        return combined
    after = ((result.get('observations') or {}).get('after') or {}).get('image')
    if not after:
        return {'stars': None, 'status': 'unknown', 'reason': 'no after image'}
    checked_after = settlement_check(after)
    if checked_after.get('status') != 'unknown':
        # The after frame is a *screen capture at task end*, not a captured battle
        # settlement: never promote it to business_verified.
        return {**checked_after, 'frame': after, 'scope': 'after_page',
                'business_verified': False}
    counted = count_stars(after)
    stars = counted.get('stars')
    if stars is None:
        return {'stars': None, 'status': 'unknown', 'reason': counted.get('error'),
                'image': after}
    # 0 stars only means "no historical clear detected"; it is not this run's defeat.
    status = 'unknown' if stars == 0 else ('full_clear' if stars >= 3 else 'victory')
    return {'stars': stars, 'status': status, 'image': after,
            'scope': 'stage_best',  # stage page shows historical best, NOT this run's result
            'observation_status': 'recognized' if stars else 'unknown',
            'business_verified': False,
            'blue_pixels': counted.get('blue_pixels')}
