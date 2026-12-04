"""Generate a workshop crafting flow file from parameters.

The workshop UI is fully deterministic once you are inside the room, so the
whole craft can be scripted: 点击进行加工 → 中央配方槽 → 分类 → 配方卡 → 跳转 →
份数(«+» × (n-1)) → 开始加工 → 关闭获得物资弹窗.

Usage:
  python scripts/make_craft_flow.py --out flows/craft-vol3-24.json \
      --category-x 170 --category-y 490 --card-x 1210 --card-y 280 --count 24
"""
import argparse
import json
from pathlib import Path

ROOM_PROMPT = (200, 900)      # 「点击进行加工」card, workshop room (validated)
FORMULA_SLOT = (920, 660)     # empty FORMULA centre socket opens the recipe list
GOTO_BUTTON = (1195, 628)     # 跳转 in the item-detail popup
PLUS_BUTTON = (1620, 380)     # 加工份数 «+»
START_CRAFT = (1720, 900)     # 开始加工
CLOSE_POPUP = (960, 960)      # ✓ on the 获得物资 popup


def build(steps_meta: dict) -> dict:
    count = steps_meta['count']
    steps = [
        {'action': 'tap', 'x': ROOM_PROMPT[0], 'y': ROOM_PROMPT[1], 'match_mode': 'outline',
         'after_sleep_ms': 2000, 'reason': '加工站房间点「点击进行加工」'},
        {'action': 'settle', 'max_wait_ms': 8000, 'threshold': 0.03},
        {'action': 'tap', 'x': FORMULA_SLOT[0], 'y': FORMULA_SLOT[1], 'match_mode': 'outline',
         'after_sleep_ms': 1800, 'reason': '点中央配方槽打开配方列表'},
        {'action': 'settle', 'max_wait_ms': 8000, 'threshold': 0.03},
        {'action': 'tap', 'x': steps_meta['category_x'], 'y': steps_meta['category_y'],
         'match_mode': 'outline', 'after_sleep_ms': 1800,
         'reason': f"切{steps_meta['category_name']}分类"},
        {'action': 'settle', 'max_wait_ms': 8000, 'threshold': 0.03},
        {'action': 'tap', 'x': steps_meta['card_x'], 'y': steps_meta['card_y'],
         'match_mode': 'outline', 'after_sleep_ms': 2000,
         'reason': f"点「{steps_meta['item_name']}」配方卡(需按产物图标人工确认过位置)"},
        {'action': 'settle', 'max_wait_ms': 6000, 'threshold': 0.03},
        {'action': 'tap', 'x': GOTO_BUTTON[0], 'y': GOTO_BUTTON[1], 'match_mode': 'outline',
         'after_sleep_ms': 2000, 'reason': '详情弹窗点跳转到加工面板'},
        {'action': 'settle', 'max_wait_ms': 8000, 'threshold': 0.03},
    ]
    for _ in range(max(0, count - 1)):
        steps.append({'action': 'tap', 'x': PLUS_BUTTON[0], 'y': PLUS_BUTTON[1],
                      'match_mode': 'outline', 'after_sleep_ms': 260,
                      'reason': '加工份数 +1'})
    steps += [
        {'action': 'tap', 'x': START_CRAFT[0], 'y': START_CRAFT[1], 'match_mode': 'outline',
         'after_sleep_ms': 4500, 'reason': f"开始加工 {steps_meta['item_name']}×{count}"},
        # 奖励弹窗自带粒子动画，帧差异永远不会低于阈值，所以这里用固定等待而非 settle
        {'action': 'tap', 'x': CLOSE_POPUP[0], 'y': CLOSE_POPUP[1], 'match_mode': 'outline',
         'after_sleep_ms': 1500, 'reason': '关闭获得物资弹窗'},
    ]
    return {
        'name': steps_meta['name'],
        'description': (f"加工站合成 {steps_meta['item_name']}×{count}。前置：需先进入加工站房间"
                        "（主页→环形导航「基建」→总览→加工站卡片）；布局漂移时首步会 fail-closed 暂停。"),
        'steps': steps,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    parser.add_argument('--name', default=None)
    parser.add_argument('--item-name', default='技巧概要·卷3')
    parser.add_argument('--category-name', default='技巧概要')
    parser.add_argument('--category-x', type=int, required=True)
    parser.add_argument('--category-y', type=int, required=True)
    parser.add_argument('--card-x', type=int, required=True)
    parser.add_argument('--card-y', type=int, required=True)
    parser.add_argument('--count', type=int, required=True)
    args = parser.parse_args()

    meta = {'name': args.name or f'craft-{args.item_name}-{args.count}',
            'item_name': args.item_name, 'category_name': args.category_name,
            'category_x': args.category_x, 'category_y': args.category_y,
            'card_x': args.card_x, 'card_y': args.card_y, 'count': args.count}
    flow = build(meta)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(flow, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'wrote {out} steps={len(flow["steps"])} item={args.item_name} count={args.count}')


if __name__ == '__main__':
    main()
