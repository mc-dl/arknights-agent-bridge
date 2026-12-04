"""Batch-run OS-EX copilot jobs (Arknights) with ADB + OCR + arkbridge.

Assumes the game is at the 变革之路 (EX) stage map with stage labels visible
before the script runs.

Usage:
  python ex_batch.py 3 8 --dry
  python ex_batch.py 3 8 --execute
"""
import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from arkbridge.event_runtime import EventBlocked, EventRun, load_event_config

JOBS = ROOT / "data" / "copilot"
COST = {1: 10, 2: 10, 3: 15, 4: 15, 5: 15, 6: 15, 7: 20, 8: 20}


def sanity_now(run):
    """Read the x/210 number area."""
    for t, _, _, _ in run.text():
        if t.endswith("/210") or "/210" in t:
            digits = "".join(ch for ch in t.split("/")[0] if ch.isdigit())
            if digits:
                return int(digits)
    return None


def handle_post_battle(run):
    """Tap the save-formation checkmark and continue; return to map."""
    for _ in range(3):
        if run.find("保存为代理指挥阵容"):
            run.tap(1450, 350)
            time.sleep(2)
        if run.find("行动结束"):
            run.tap(960, 540)
            time.sleep(8)
            run.tap(75, 45)
            time.sleep(3)
            return True
        time.sleep(2)
    return False


def run_batch(run, args):
    for n in range(args.start, args.end + 1):
        cost = COST.get(n)
        label = f"OS-EX-{n}"
        job = JOBS / f"os-ex-{n}.json"
        if not job.exists():
            print(f"{label}: NO_JOB", flush=True)
            return 1
        p = run.find(label, exact=True)
        if not p:
            print(f"{label}: LABEL_NOT_FOUND", flush=True)
            return 1
        print(f"{label}: found at {p[0]:.0f},{p[1]:.0f}", flush=True)
        if not args.execute:
            continue
        run.tap(p[0], p[1], match_target=True)
        time.sleep(3)
        if not run.find("开始行动"):
            print(f"{label}: DETAIL_NOT_OPEN", flush=True)
            return 1
        s = sanity_now(run)
        print(f"{label}: sanity={s} cost={cost}", flush=True)
        if s is None:
            print(f"{label}: SANITY_UNREADABLE", flush=True)
            return 1
        if s < cost:
            print(f"{label}: INSUFFICIENT_SANITY", flush=True)
            return 1
        result = run.copilot(job)
        print(f"{label}: copilot_status={result['status']}", flush=True)
        if not result['chain_completed']:
            return 1
        if not handle_post_battle(run):
            print(f"{label}: RESULT_SCREEN_NOT_FOUND", flush=True)
            return 1
        print(f"{label}: OK", flush=True)
    print("ALL_DONE", flush=True)
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("start", type=int)
    parser.add_argument("end", type=int)
    parser.add_argument("--config", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry", action="store_true")
    mode.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.start <= args.end <= 8:
        parser.error("expected 1 <= start <= end <= 8")
    run = EventRun(load_event_config(ROOT, args.config), 'ex-batch', execute=args.execute)
    try:
        with run:
            run.report.update(start=args.start, end=args.end)
            code = run_batch(run, args)
            if code:
                run.stop('stage_not_completed')
            return code
    except EventBlocked as exc:
        print("BLOCKED", exc)
        return 3
    finally:
        print("RUN_ID", run.report['run_id'])


if __name__ == "__main__":
    sys.exit(main())
