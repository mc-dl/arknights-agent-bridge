"""Template score calibration: report NCC scores of shipped templates on real frames.

Usage::

    python tools/calibrate_templates.py [--out docs/reviews/template-calibration.md]

It scans a set of known real screenshots (docs/*.png, run observations) and prints
the max NCC of each template per frame, so thresholds can be chosen from evidence
instead of guesswork. Read-only.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT))

from arkbridge.templates import _gray_array, _ncc  # noqa: E402

TEMPLATES = {
    'settlement_title': ROOT / 'data' / 'templates' / 'settlement_title.png',
    'battle_failed': ROOT / 'data' / 'templates' / 'battle_failed.png',
    'overlay_sync': ROOT / 'data' / 'templates' / 'overlay_sync.png',
    'overlay_announce': ROOT / 'data' / 'templates' / 'overlay_announce.png',
}

FRAME_GLOBS = [
    'docs/*.png',
    'data/runs/maa_*/observations/*.png',
]


def score(frame: Path, template: Path) -> float:
    try:
        image = Image.open(frame).convert('L')
        tpl = Image.open(template).convert('L')
        return float(_ncc(_gray_array(image), _gray_array(tpl)).max())
    except Exception:  # noqa: BLE001
        return 0.0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', default='docs/reviews/template-calibration.md')
    parser.add_argument('--limit', type=int, default=40)
    args = parser.parse_args()

    frames = []
    for pattern in FRAME_GLOBS:
        frames.extend(sorted(ROOT.glob(pattern)))
    frames = frames[: args.limit]
    rows = []
    for frame in frames:
        row = {'frame': str(frame.relative_to(ROOT)), 'scores': {}}
        for name, template in TEMPLATES.items():
            row['scores'][name] = round(score(frame, template), 3)
        rows.append(row)

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = ['# Template calibration', '',
             f'frames: {len(rows)}', '',
             '| frame | settlement_title | battle_failed | overlay_sync | overlay_announce |',
             '|---|---|---|---|---|']
    for row in rows:
        s = row['scores']
        lines.append(f"| {row['frame']} | {s['settlement_title']} | {s['battle_failed']} | "
                     f"{s['overlay_sync']} | {s['overlay_announce']} |")
    out.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps({'report': str(out), 'frames': len(rows)}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
