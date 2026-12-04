"""Read-only roster inventory and optional detail screenshots; no upgrades.

Starts on the visible operator roster. Uses the sibling MAA project's pinned
OCR worker and guarded BlueStacks adapter. Does not start MAA or the game.
"""
from pathlib import Path
import argparse
import json
import re
import sys
import time


def compact(text):
    return re.sub(r'\s+', '', text)


def roster(rows):
    texts = [str(row[1]) for row in rows]
    if not all(any(label in text for text in texts) for label in ('等级', '稀有度', '获取时间')):
        raise RuntimeError('Operator roster not semantically verified; no tap/swipe sent')
    found = {}
    for box, text, score in rows:
        x = (box[0][0] + box[2][0]) / 2
        y = (box[0][1] + box[2][1]) / 2
        # These are NAME strips, not portraits. Ignore clipped edge columns.
        if score >= .8 and box[0][0] > 30 and box[2][0] < 1780 and (530 < y < 560 or 1010 < y < 1040):
            name = compact(text)
            if re.search(r'[\u4e00-\u9fffA-Za-z]', name) and name not in ('ISLAND', 'ALL'):
                found[name] = (max(60, round(x - 65)), 330 if y < 600 else 800)
    if len(found) < 3:
        raise RuntimeError('Too few reliable operator names; no coordinate fallback')
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, default=Path(__file__).resolve().parents[2] / 'maa-arknights-ai-automation/skill/runtime')
    parser.add_argument('--output', type=Path, default=Path(__file__).resolve().parents[1] / 'shots/roster-v2')
    parser.add_argument('--adb', default=r'C:\Program Files\BlueStacks_nxt\HD-Adb.exe')
    parser.add_argument('--device', default='127.0.0.1:5555')
    parser.add_argument('--package', default='com.hypergryph.arknights')
    parser.add_argument('--max-pages', type=int, default=40)
    parser.add_argument('--details', action='store_true', help='Also capture detail pages; mastery values remain for manual inspection')
    parser.add_argument('--expected-count', type=int, help='Current filtered roster total; required to claim complete coverage')
    parser.add_argument('--replay', type=Path, help='Offline PNG: print visible names, send no ADB commands')
    args = parser.parse_args()
    if not 1 <= args.max_pages <= 80:
        parser.error('max-pages must be 1..80')
    sys.path.insert(0, str(args.runtime.resolve()))
    from local_ocr_v6_small_v1 import Worker
    from bluestacks_diagnostics_v1 import BlueStacksDevice
    args.output.mkdir(parents=True, exist_ok=True)
    worker = Worker(args.runtime.resolve())
    records, evidence = {}, []
    result = dict(status='partial', coverage='unverified', operators=records, evidence=evidence,
                  mastery_reading='manual: inspect three dot groups; never infer M3 from level 90')
    report = args.output / ('scan-' + time.strftime('%Y%m%d-%H%M%S') + '.json')

    def save():
        report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')

    def read(path):
        evidence.append(str(path))
        return worker.request('scan', path=str(Path(path).resolve()), use_det=True, use_cls=False)['rows']

    try:
        if args.replay:
            print(json.dumps(roster(read(args.replay)), ensure_ascii=False, indent=2))
            return
        dev = BlueStacksDevice(args.adb, args.device, args.package, args.output)
        with dev.controller():
            # First reach the left edge; two identical name sets after rightward
            # gestures are evidence of a boundary, not PNG byte/hash equality.
            previous, stable = None, 0
            for _ in range(args.max_pages):
                names = roster(read(dev.capture('left-boundary')))
                signature = tuple(sorted(names))
                stable = stable + 1 if signature == previous else 0
                if stable >= 2:
                    break
                previous = signature
                dev.input('swipe', 400, 550, 1600, 550, 900)
                time.sleep(2)
            else:
                raise RuntimeError('Left boundary not verified within page budget')

            previous, stable = None, 0
            for page in range(args.max_pages):
                path = dev.capture('list')
                names = roster(read(path))
                signature = tuple(sorted(names))
                stable = stable + 1 if signature == previous else 0
                for name, point in names.items():
                    row = records.setdefault(name, dict(name=name, list_evidence=path, detail=None, mastery=None))
                    if not args.details or row['detail']:
                        continue
                    # Returning from detail can preserve OR reset scroll. Always
                    # re-recognize and relocate; never reuse a whole stale grid.
                    fresh = roster(read(dev.capture('before-detail')))
                    if name not in fresh:
                        break
                    dev.input('tap', *fresh[name])
                    time.sleep(2.5)
                    detail = dev.capture('detail')
                    texts = ''.join(str(r[1]) for r in read(detail))
                    if 'RANK' not in texts or '精英化' not in texts or compact(name) not in compact(texts):
                        row['uncertain_detail'] = detail
                        save()
                        raise RuntimeError('Detail identity not verified; stopped without retry')
                    row['detail'] = detail
                    save()
                    dev.input('keyevent', 4, source='keyboard')
                    time.sleep(2)
                    roster(read(dev.capture('after-back')))
                save()
                if stable >= 2:
                    result['right_boundary_observed'] = True
                    break
                previous = signature
                dev.input('swipe', 1600, 550, 640, 550, 900)
                time.sleep(2)
            target_ok = args.expected_count is not None and len(records) == args.expected_count
            details_ok = not args.details or all(r['detail'] for r in records.values())
            if result.get('right_boundary_observed') and target_ok and details_ok:
                result.update(status='succeeded', coverage='matches_user_supplied_filtered_total')
            result.update(count=len(records), expected_count=args.expected_count)
    except Exception as exc:
        result['error'] = f'{type(exc).__name__}: {exc}'
        raise
    finally:
        save()
        worker.close()
        print(str(report))


if __name__ == '__main__':
    main()
