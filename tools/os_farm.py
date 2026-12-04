"""Farm an Arknights stage with 代理指挥 (auto-deploy) using ADB + RapidOCR.

State machine (1920x1080):
  map -> tap stage label -> detail -> tap 开始行动 -> squad (代理) -> tap 开始行动
      -> wait battle end -> tap continue -> map ...

Usage:
  python os_farm.py OS-10 3 --execute
"""
import argparse
import sys
import time
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from arkbridge.event_runtime import EventBlocked, EventRun, load_event_config


def tap_text(run, sub: str, wait=2.0) -> bool:
    p = run.find(sub)
    if not p:
        return False
    run.tap(p[0], p[1], match_target=True)
    time.sleep(wait)
    return True


def ensure_map(run, stage: str) -> bool:
    for i in range(8):
        if run.find(stage, exact=True):
            return True
        # pan: alternate directions to scan
        if i % 2 == 0:
            run.swipe(1500, 450, 900, 450, 400)
        else:
            run.swipe(900, 450, 1500, 450, 400)
        time.sleep(1.0)
    return False


def wait_battle_end(run, timeout=270) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(10)
        if run.find("行动结束") or run.find("MISSION RESULTS"):
            return True
        # occasionally the end screen needs a tap to reveal
    return False


def run_once(run, stage: str) -> str:
    if not ensure_map(run, stage):
        return "map_not_found"
    p = run.find(stage, exact=True)
    if not p:
        return "stage_not_found"
    run.tap(p[0] - 150, p[1], match_target=True)
    time.sleep(3.5)

    # detail: check proxy checkbox; tap it if unchecked (sample left of label)
    label = run.find("代理指挥")
    if not label:
        return "no_proxy_button"
    box_x, box_y = label[0] - 175, label[1]
    # sample pixel around checkbox
    try:
        im = Image.open(run.frame['image'])
        r, g, b = im.getpixel((int(box_x), int(box_y)))[:3]
        checked = r > 180 and g > 180 and b > 180
    except Exception:
        checked = False
    if not checked:
        for _ in range(2):
            run.tap(box_x, box_y)
            time.sleep(0.8)
            run.find("代理指挥")  # refresh screenshot
            try:
                im = Image.open(run.frame['image'])
                r, g, b = im.getpixel((int(box_x), int(box_y)))[:3]
                if r > 180 and g > 180 and b > 180:
                    checked = True
                    break
            except Exception:
                pass
        if not checked:
            return "proxy_toggle_failed"

    if not tap_text(run, "开始行动", 3.0):
        return "no_start"
    run.tap(1610, 770)
    time.sleep(3)

    if not wait_battle_end(run):
        return "battle_timeout"
    run.tap(960, 540)
    time.sleep(8)
    return "done"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("stage")
    parser.add_argument("runs", type=int)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("runs must be positive")
    run = EventRun(load_event_config(ROOT, args.config), 'os-farm', execute=args.execute)
    try:
        with run:
            run.report.update(stage=args.stage, requested_runs=args.runs, completed_runs=0)
            if not args.execute:
                print("PREVIEW", args.stage, args.runs)
                return 0
            for number in range(1, args.runs + 1):
                status = run_once(run, args.stage)
                print(f"run {number}/{args.runs}: {status}", flush=True)
                if status != "done":
                    run.stop(status)
                    return 1
                run.report['completed_runs'] = number
        return 0
    except EventBlocked as exc:
        print("BLOCKED", exc)
        return 3
    finally:
        print("RUN_ID", run.report['run_id'])


if __name__ == "__main__":
    sys.exit(main())
