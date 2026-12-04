"""Screen identification + navigation state machine (the MAA-style layer).

`identify` scores a small set of page templates against a fresh capture and
returns the best page. `goto_workshop_panel` walks from wherever the game is to
the workshop FORMULA panel, dispatching on the identified page and retrying via
the back button when a page is unknown. Every step is recorded so the run is
auditable, and each tap still goes through the same controller lease.
"""
from __future__ import annotations

import time
from pathlib import Path

from .device import ControllerLease, Device
from .templates import locate

PAGE_TEMPLATES = {
    'home': [('page_home2', 0.90), ('page_home', 0.90)],
    'base': [('page_base_bright', 0.80), ('page_base_dim', 0.80), ('page_base_title', 0.80)],
    'room': [('page_room_sign', 0.80)],
    'panel': [('panel_vol3', 0.85), ('panel_slot', 0.88)],
    'corridor': [('page_corridor', 0.85)],
    'settings': [('page_settings', 0.90)],
}
PAGE_MARGIN = 0.06

BASE_TILE = (1490, 845)
ROOM_CRAFT = (200, 900)
BACK_BUTTON = (65, 55)


def _device(config) -> Device:
    return Device(config.adb_path, config.serial, Path(config.output_dir) / 'observations')


def identify(config, image_path: str | None = None) -> dict:
    """Return {page, score, per_template} using the page template registry.

    Captures once and scores every page template against that same frame.
    """
    if image_path is None:
        device = _device(config)
        with ControllerLease(config.output_dir):
            captured = device.capture()
        image_path = captured['image']
    scores = {}
    page_scores = {}
    for page, entries in PAGE_TEMPLATES.items():
        for name, floor in entries:
            try:
                found = locate(config, name, threshold=0.0, image_path=image_path)
            except KeyError:
                continue
            scores[name] = found['score']
            if found['score'] >= floor:
                page_scores[page] = max(page_scores.get(page, 0.0), found['score'])
    if not page_scores:
        return {'page': 'unknown', 'score': 0.0, 'scores': scores}
    ranked = sorted(page_scores.items(), key=lambda kv: -kv[1])
    best_page, best_score = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0.0
    # 页面之间分差太小说明画面在过渡或模板不够独特，宁可判 unknown 也别乱点
    if best_score - second < PAGE_MARGIN:
        return {'page': 'unknown', 'score': round(best_score, 4), 'scores': scores,
                'margin': round(best_score - second, 4)}
    return {'page': best_page, 'score': round(best_score, 4), 'scores': scores,
            'margin': round(best_score - second, 4)}


def goto_workshop_panel(config, *, max_steps: int = 14, execute: bool = True) -> dict:
    """Walk to the workshop FORMULA panel; returns a step log with the final page."""
    device = _device(config)
    log = []
    started = time.time()
    unknown_streak = 0
    for step in range(1, max_steps + 1):
        with ControllerLease(config.output_dir):
            captured = device.capture()
        page = identify(config, image_path=captured['image'])
        entry = {'step': step, 'page': page['page'], 'score': page['score'],
                 'observation_id': captured['id']}
        log.append(entry)
        if page['page'] == 'panel':
            entry['action'] = 'arrived'
            break
        if page['page'] == 'unknown':
            unknown_streak += 1
            if unknown_streak < 3:
                # 多半是页面切换/加载动画，等一下重新识别，别急着返回
                entry['action'] = 'unknown, wait and re-identify'
                time.sleep(2.5)
                continue
            unknown_streak = 0
            entry['action'] = 'unknown x3, back out'
            if execute:
                with ControllerLease(config.output_dir):
                    device.tap(*BACK_BUTTON)
            time.sleep(2.5)
            continue
        unknown_streak = 0
        if not execute:
            entry['action'] = 'preview'
            break
        action = None
        with ControllerLease(config.output_dir):
            if page['page'] == 'home':
                device.tap(*BASE_TILE)
                action = f'tap base tile {BASE_TILE}'
            elif page['page'] == 'base':
                target = None
                for name in ('label_workshop', 'label_workshop_dim', 'label_workshop_alt'):
                    try:
                        found = locate(config, name, threshold=0.80, image_path=captured['image'])
                    except KeyError:
                        continue
                    if found['matched']:
                        target = found['center']
                        action = f'tap {name} at {target}'
                        break
                if target:
                    device.tap(target[0], target[1])
                else:
                    device.tap(*BACK_BUTTON)
                    action = 'no workshop label, back out'
            elif page['page'] == 'room':
                device.tap(*ROOM_CRAFT)
                action = f'tap craft entry {ROOM_CRAFT}'
            elif page['page'] == 'settings':
                device.tap(95, 55)
                action = 'settings page, back to home'
            else:
                device.tap(*BACK_BUTTON)
                action = 'unknown page, back'
        entry['action'] = action
        time.sleep(4.0 if page['page'] in ('home', 'base') else 2.5)
    return {'steps': log, 'elapsed_s': round(time.time() - started, 1),
            'reached_panel': log[-1]['page'] == 'panel' if log else False}


def craft_vol3(config, count: int, *, execute: bool = True) -> dict:
    """One command: walk to the workshop, select 卷3 if needed, craft `count` batches."""
    started = time.time()
    nav = goto_workshop_panel(config, execute=execute)
    result = {'count': count, 'nav': nav}
    if not nav['reached_panel']:
        result.update(completed=False, reason='navigation failed')
        result['total_s'] = round(time.time() - started, 1)
        return result
    device = _device(config)
    with ControllerLease(config.output_dir):
        captured = device.capture()
    loaded = locate(config, 'panel_vol3', threshold=0.85, image_path=captured['image'])
    result['already_loaded'] = loaded['matched']
    if not loaded['matched']:
        # empty panel -> pick the recipe through the list
        for name, wait in (('panel_slot', 1.8), ('cat_skill', 1.6), ('card_vol3', 2.0)):
            with ControllerLease(config.output_dir):
                frame = device.capture()
            found = locate(config, name, threshold=0.80, image_path=frame['image'])
            if not found['matched']:
                result.update(completed=False, reason=f'recipe selection miss: {name}',
                              score=found['score'])
                result['total_s'] = round(time.time() - started, 1)
                return result
            if execute:
                with ControllerLease(config.output_dir):
                    device.tap(found['center'][0], found['center'][1])
            time.sleep(wait)
        with ControllerLease(config.output_dir):
            frame = device.capture()
        check = locate(config, 'panel_vol3', threshold=0.85, image_path=frame['image'])
        result['loaded_after_select'] = check['matched']
        if not check['matched']:
            result.update(completed=False, reason='formula did not load')
            result['total_s'] = round(time.time() - started, 1)
            return result
    craft = craft_batches(config, count, execute=execute)
    result['craft'] = craft
    result['completed'] = craft['completed']
    result['total_s'] = round(time.time() - started, 1)
    return result


def craft_batches(config, batches: int, *, execute: bool = True) -> dict:
    """In the loaded panel: press + (batches-1) times, start, dismiss popup."""
    device = _device(config)
    log = []
    for index in range(batches - 1):
        with ControllerLease(config.output_dir):
            captured = device.capture()
        found = locate(config, 'plus_btn', threshold=0.85, image_path=captured['image'])
        if not found['matched']:
            log.append({'step': f'plus{index+1}', 'matched': False, 'score': found['score']})
            return {'completed': False, 'log': log}
        if execute:
            with ControllerLease(config.output_dir):
                device.tap(found['center'][0], found['center'][1])
        log.append({'step': f'plus{index+1}', 'score': found['score']})
        time.sleep(0.2)
    # 点开始加工 → 出现「获得物资」弹窗即算成功；弹窗盖住面板时按钮匹配会失败，
    # 所以循环里先检测弹窗（标题文字模板稳定），再决定关闭还是继续点按钮。
    crafted = False
    for attempt in range(4):
        with ControllerLease(config.output_dir):
            captured = device.capture()
        if locate(config, 'popup_title', threshold=0.90,
                  image_path=captured['image'])['matched']:
            log.append({'step': f'popup-detected@{attempt+1}', 'matched': True})
            crafted = True
            if execute:
                with ControllerLease(config.output_dir):
                    device.tap(970, 935)
                time.sleep(0.8)
            break
        start = locate(config, 'start_btn', threshold=0.72, image_path=captured['image'])
        log.append({'step': f'start-try{attempt+1}', 'matched': start['matched'],
                    'score': start['score']})
        if start['matched']:
            if execute:
                with ControllerLease(config.output_dir):
                    device.tap(start['center'][0], start['center'][1])
            time.sleep(4.5)
            continue
        plus = locate(config, 'plus_btn', threshold=0.85, image_path=captured['image'])
        log.append({'step': f'plus-recover{attempt+1}', 'matched': plus['matched'],
                    'score': plus['score']})
        if plus['matched'] and execute:
            with ControllerLease(config.output_dir):
                device.tap(plus['center'][0], plus['center'][1])
        time.sleep(0.4)
    return {'completed': crafted, 'log': log,
            'observation_id': log[-1].get('observation_id')}
