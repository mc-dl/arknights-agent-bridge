"""Tap text on screen via ADB screenshot + RapidOCR (for Arknights UI automation).

Usage:
  python os_tap.py "OS-10" --execute # tap the center of the first matching OCR box
  python os_tap.py "OS-10" --dry     # print matches and click points only
  python os_tap.py --home --execute  # press HOME

Screenshot is taken with `adb exec-out screencap -p`; OCR uses rapidocr_onnxruntime.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from arkbridge.event_runtime import EventBlocked, EventRun, load_event_config


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("text", nargs="?")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry", action="store_true")
    mode.add_argument("--execute", action="store_true")
    ap.add_argument("--config", type=Path)
    ap.add_argument("--home", action="store_true")
    ap.add_argument("--min-score", type=float, default=0.5)
    args = ap.parse_args()

    if not args.text and not args.home:
        ap.error("text is required unless --home")
    run = EventRun(load_event_config(ROOT, args.config), 'os-tap', execute=args.execute)
    try:
        with run:
            if args.home:
                if args.execute:
                    run.home()
                return 0
            target = args.text.casefold()
            for label, x, y, score in run.text(min_score=args.min_score):
                if target in label.casefold():
                    print("MATCH", label, round(score, 3), int(x), int(y))
                    if args.execute:
                        run.tap(x, y, match_target=True)
                    return 0
            run.stop("text_not_found")
            print("NOT_FOUND", args.text)
            return 1
    except EventBlocked as exc:
        print("BLOCKED", exc)
        return 3
    finally:
        print("RUN_ID", run.report['run_id'])


if __name__ == "__main__":
    sys.exit(main())
