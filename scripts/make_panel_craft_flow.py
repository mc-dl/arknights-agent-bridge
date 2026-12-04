"""Generate a full "empty panel -> craft N batches" flow (template driven).

Sequence: empty socket -> category -> formula card (jumps straight into the
panel on this UI version) -> gate that the formula loaded -> N-1 plus presses ->
start -> dismiss the reward popup.
"""
import argparse
import json
from pathlib import Path


def build(count: int, name: str | None = None) -> dict:
    steps = [
        {'action': 'tap-template', 'template': 'panel_slot', 'threshold': 0.85,
         'after_sleep_ms': 1800, 'reason': '空面板点中央配方槽'},
        {'action': 'tap-template', 'template': 'cat_skill', 'threshold': 0.85,
         'after_sleep_ms': 1600, 'reason': '切技巧概要分类'},
        {'action': 'tap-template', 'template': 'card_vol3', 'threshold': 0.80,
         'after_sleep_ms': 2000, 'reason': '点卷3配方卡（直接进面板）'},
        {'action': 'expect-template', 'template': 'panel_vol3', 'threshold': 0.85,
         'reason': '确认卷3已载入'},
    ]
    for _ in range(max(0, count - 1)):
        steps.append({'action': 'tap-template', 'template': 'plus_btn', 'threshold': 0.85,
                      'after_sleep_ms': 180, 'reason': '份数+1'})
    steps += [
        {'action': 'tap-template', 'template': 'start_btn', 'threshold': 0.72,
         'after_sleep_ms': 4500, 'reason': f'开始加工{count}份'},
        {'action': 'tap-template', 'template': 'popup_ok', 'threshold': 0.65,
         'after_sleep_ms': 1200, 'reason': '关闭获得物资弹窗'},
    ]
    return {'name': name or f'craft-full-{count}',
            'description': f'空面板起：选卷3→合成{count}批（模板驱动，零模型调用）',
            'steps': steps}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    parser.add_argument('--count', type=int, required=True)
    parser.add_argument('--name')
    args = parser.parse_args()
    flow = build(args.count, args.name)
    Path(args.out).write_text(json.dumps(flow, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'wrote {args.out} steps={len(flow["steps"])} count={args.count}')


if __name__ == '__main__':
    main()
