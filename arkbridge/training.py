"""Training-room specialization (专精) task.

This is a deterministic, evidence-first UI flow for the CN client at 1920x1080.
It is deliberately conservative:

* materials are checked *before* any tap; insufficient stock returns
  ``needs_review`` without touching the game;
* every step captures a screenshot into the run's artifacts;
* success requires the "训练中" badge to be visible on the final frame;
* aborting at any step leaves the game on a safe screen (back keys only).

Coordinates are calibrated for the CN client at 1920x1080.
"""
from __future__ import annotations

import time
from pathlib import Path

# 专精 1 requirements for the reported operator (斩业星熊 · 技能1)
MASTERY1 = {'重相位对映体': 6, '技巧概要·卷3': 15, '双极纳米片': 1}

# Only targets with real-device calibration may run; skill/operator/materials
# are tied to that calibration (Codex review P1: operator was record-only).
CALIBRATED_TARGETS = {'斩业星熊': {1}}

# Skill 2/3 UI steps exist (structure) but their *material tables* need a real
# device calibration before use; never invent placeholder item names here.
PENDING_SKILLS = frozenset({2, 3})
SKILL_MATERIALS: dict[int, dict[str, int]] = {1: MASTERY1}

# Steps from the main screen; (name, coordinate, settle seconds)
_BASE_STEPS = [
    ('open-operators', (1448, 505), 3.0),
    ('select-operator', (1770, 880), 3.0),
    ('open-mastery', (1792, 543), 3.0),
]
_CONFIRM_STEP = ('confirm', (1720, 900), 2.0)  # blue check in the dialog

SKILL_STEPS: dict[int, list[tuple[str, tuple[int, int], float]]] = {
    1: [
        *_BASE_STEPS,
        ('pick-skill1', (580, 300), 2.0),      # up-chevron selects skill 1
        _CONFIRM_STEP,
    ],
    2: [
        *_BASE_STEPS,
        ('open-skill-selector', (580, 300), 1.5),  # TODO: 待真机校准
        ('pick-skill2', (580, 420), 2.0),          # TODO: 待真机校准
        _CONFIRM_STEP,
    ],
    3: [
        *_BASE_STEPS,
        ('open-skill-selector', (580, 300), 1.5),  # TODO: 待真机校准
        ('scroll-skill-selector', (580, 480), 1.5),  # TODO: 待真机校准
        ('pick-skill3', (580, 540), 2.0),          # TODO: 待真机校准
        _CONFIRM_STEP,
    ],
}

# Backwards-compatible default alias (skill 1)
STEPS = SKILL_STEPS[1]

STATUS_STEPS = [  # navigate to the operator's mastery page, no state change
    ('open-operators', (1448, 505), 3.0),
    ('select-operator', (1770, 880), 3.0),
    ('open-mastery', (1792, 543), 3.0),
]

BADGE_TEMPLATE = Path(__file__).resolve().parents[1] / 'data' / 'templates' / 'training_badge.png'
SKILL1_TEXT_TEMPLATE = (Path(__file__).resolve().parents[1] / 'data' / 'templates'
                        / 'skill1_rank7_text.png')
SKILL1_TEXT_CROP = (820, 235, 1160, 330)
PORTRAIT_TEMPLATE = (Path(__file__).resolve().parents[1] / 'data' / 'templates'
                     / 'training_portrait.png')
PORTRAIT_CROP = (60, 170, 200, 330)


def _validate_skill(skill: int) -> int:
    if isinstance(skill, bool) or not isinstance(skill, int) or skill not in SKILL_STEPS:
        raise ValueError(f'unsupported skill {skill!r}; expected one of {sorted(SKILL_STEPS)}')
    return skill


def materials_for_skill(skill: int = 1) -> dict[str, int]:
    """Return the material requirement table for ``skill`` (1 calibrated)."""
    skill = _validate_skill(skill)
    if skill in PENDING_SKILLS:
        raise ValueError(f'skill {skill} material table pending real-device calibration')
    return SKILL_MATERIALS[skill]


def steps_for_skill(skill: int = 1) -> list[tuple[str, tuple[int, int], float]]:
    """Return the UI tap steps for ``skill`` (1/2/3)."""
    return SKILL_STEPS[_validate_skill(skill)]


def materials_from_inventory() -> dict[str, int]:
    """Map a fresh depot snapshot (itemId -> count) to names used in MASTERY1."""
    from .briefing import ITEM_NAMES_BY_ID
    from . import memory
    snapshot = memory.inventory_snapshot() or {}
    if not snapshot.get('fresh') or not isinstance(snapshot.get('items'), dict):
        return {}
    out: dict[str, int] = {}
    for item_id, qty in snapshot['items'].items():
        name = ITEM_NAMES_BY_ID.get(str(item_id))
        if name and isinstance(qty, int):
            out[name] = out.get(name, 0) + qty
    return out


def check_materials(have: dict | None, skill: int = 1) -> tuple[bool, list[str]]:
    """Return (ok, missing) against the skill's material table; unknown stock is not ok."""
    required = materials_for_skill(skill)
    if not have:
        return False, [f'{name} (need {qty}, have unknown)' for name, qty in required.items()]
    missing = []
    for name, qty in required.items():
        owned = have.get(name)
        if not isinstance(owned, int) or isinstance(owned, bool) or owned < qty:
            missing.append(f'{name} (need {qty}, have {owned})')
    return not missing, missing


def skill_text_score(image_path: str | Path) -> float | None:
    """NCC of the skill-1 description crop against the RANK 7 template."""
    from PIL import Image
    from .templates import _gray_array, _ncc
    image = _valid_screen(image_path)
    if image is None:
        return None
    try:
        crop = image.crop(SKILL1_TEXT_CROP)
        template = Image.open(SKILL1_TEXT_TEMPLATE).convert('L')
        return float(_ncc(_gray_array(crop), _gray_array(template)).max())
    except Exception:  # noqa: BLE001
        return None


def portrait_score(image_path: str | Path) -> float | None:
    """NCC of the operator portrait area: proves we are on the target page."""
    from PIL import Image
    from .templates import _gray_array, _ncc
    try:
        image = Image.open(image_path).convert('L').crop(PORTRAIT_CROP)
        template = Image.open(PORTRAIT_TEMPLATE).convert('L')
        return float(_ncc(_gray_array(image), _gray_array(template)).max())
    except Exception:  # noqa: BLE001
        return None


def mastery_completed(image_path: str | Path) -> dict:
    """A finished specialization: no training badge and changed skill text.

    Missing/invalid/blank screenshots are ``unknown`` — never "completed"
    (Codex review P1: both scores fell back to 0 and looked like completion).
    """
    badge = badge_score(image_path)
    text = skill_text_score(image_path)
    portrait = portrait_score(image_path)
    if badge is None or text is None or portrait is None:
        return {'completed': False, 'unknown': True,
                'badge_score': badge, 'skill_text_score': text,
                'portrait_score': portrait}
    on_page = portrait >= 0.80
    if not on_page:
        return {'completed': False, 'unknown': True,
                'badge_score': round(badge, 3), 'skill_text_score': round(text, 3),
                'portrait_score': round(portrait, 3)}
    return {'completed': badge < 0.50 and text < 0.85,
            'badge_score': round(badge, 3), 'skill_text_score': round(text, 3),
            'portrait_score': round(portrait, 3)}


def _valid_screen(image_path: str | Path):
    """Return a grayscale image or None when the file is missing/invalid/blank."""
    from PIL import Image
    from PIL import ImageStat
    try:
        image = Image.open(image_path).convert('L')
    except Exception:  # noqa: BLE001
        return None
    if image.width < 1800 or image.height < 1000:
        return None
    crop = image.crop(SKILL1_TEXT_CROP)
    if ImageStat.Stat(crop).stddev[0] < 8:
        return None
    return image


def badge_score(image_path: str | Path) -> float | None:
    from PIL import Image
    from .templates import _gray_array, _ncc
    image = _valid_screen(image_path)
    if image is None:
        return None
    try:
        template = Image.open(BADGE_TEMPLATE).convert('L')
        return float(_ncc(_gray_array(image), _gray_array(template)).max())
    except Exception:  # noqa: BLE001
        return None


def run(config, ledger, params: dict, execute: bool = True) -> dict:
    """Drive the specialization flow. Returns evidence dict for tasks.run."""
    from .device import ControllerLease, Device

    operator = str(params.get('operator') or '')
    skill = _validate_skill(params.get('skill', 1))
    if skill in PENDING_SKILLS:
        return {'status': 'blocked', 'reason': 'pending_calibration', 'skill': skill,
                'executed': False,
                'hint': 'skill 2/3 material table needs real-device calibration'}
    if skill not in CALIBRATED_TARGETS.get(operator, set()):
        return {'status': 'blocked', 'reason': 'uncalibrated_target',
                'operator': operator, 'skill': skill, 'executed': False,
                'hint': 'operator/skill pair has no real-device calibration'}
    required = materials_for_skill(skill)
    steps = steps_for_skill(skill)

    have = params.get('materials') if isinstance(params.get('materials'), dict) else None
    if not have:
        have = materials_from_inventory() or None
    ok, missing = check_materials(have, skill=skill)
    if not ok:
        return {'status': 'blocked', 'reason': 'materials', 'missing': missing,
                'skill': skill, 'materials': required, 'executed': False}
    if not execute:
        return {'status': 'planned', 'skill': skill, 'materials': required,
                'steps': [s[0] for s in steps]}

    artifacts = ledger.root / 'artifacts'
    artifacts.mkdir(parents=True, exist_ok=True)
    shots = []
    with ControllerLease(config.output_dir):
        device = Device(config.adb_path, config.serial, artifacts)
        first = device.capture()
        first_path = first.get('image') or first.get('path') or ''
        if not first_path or _valid_screen(first_path) is None:
            return {'status': 'blocked', 'reason': 'unexpected_page', 'skill': skill,
                    'executed': False,
                    'hint': 'pre-frame is missing or not a training page'}
        badge = badge_score(first_path)
        if badge is not None and badge >= 0.80:
            return {'status': 'blocked', 'reason': 'already_training',
                    'skill': skill, 'badge_score': round(badge, 3),
                    'executed': False}
        text = skill_text_score(first_path)
        portrait = portrait_score(first_path)
        if (text is None or text < 0.85) or (portrait is None or portrait < 0.80):
            return {'status': 'blocked', 'reason': 'unexpected_page', 'skill': skill,
                    'skill_text_score': None if text is None else round(text, 3),
                    'portrait_score': None if portrait is None else round(portrait, 3),
                    'executed': False,
                    'hint': 'open the target operator skill page before running'}
        for name, (x, y), settle in steps:
            device.tap(x, y)
            time.sleep(settle)
            shot = device.capture()
            path = shot.get('image') or shot.get('path')
            if path:
                shots.append({'step': name, 'image': str(path)})
    final = shots[-1]['image'] if shots else ''
    score = badge_score(final) if final else 0.0
    text_score = skill_text_score(final) if final else None
    return {'status': 'succeeded' if score >= 0.80 else 'needs_review',
            'skill': skill, 'badge_score': round(score, 3),
            'skill_text_score': None if text_score is None else round(text_score, 3),
            'steps': shots, 'materials': required, 'executed': True}


def status(config, ledger, params: dict, execute: bool = True) -> dict:
    """Navigate to the operator mastery page and judge completion (read-only)."""
    from .device import ControllerLease, Device

    operator = str(params.get('operator') or '')
    if operator not in CALIBRATED_TARGETS:
        return {'status': 'blocked', 'reason': 'uncalibrated_target',
                'operator': operator, 'executed': False}
    if not execute:
        return {'status': 'planned', 'steps': [s[0] for s in STATUS_STEPS]}
    artifacts = ledger.root / 'artifacts'
    artifacts.mkdir(parents=True, exist_ok=True)
    with ControllerLease(config.output_dir):
        device = Device(config.adb_path, config.serial, artifacts)
        first = device.capture()  # required before any input
        first_path = first.get('image') or first.get('path') or ''
        if first_path and (portrait_score(first_path) or 0.0) >= 0.80:
            shot = first  # already on the target page: do not tap
        else:
            for _name, (x, y), settle in STATUS_STEPS:
                device.tap(x, y)
                time.sleep(settle)
            shot = device.capture()
    path = shot.get('image') or shot.get('path') or ''
    verdict = mastery_completed(path) if path else {'completed': False, 'unknown': True}
    completed = bool(verdict.get('completed'))
    return {'status': 'completed' if completed else ('unknown' if verdict.get('unknown')
                                                     else 'in_progress'),
            'operator': operator, 'image': str(path), 'executed': True, **verdict}
