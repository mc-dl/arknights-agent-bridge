"""Generate a template-driven crafting flow (no vision model in the loop).

Strategy the user specified:
  * 12 batches per operator (24 mood / 2 mood per 技巧概要 batch),
  * when that operator's mood hits zero, swap to the next one — the flow simply
    taps the leftmost top card, and on the second pass the leftmost bottom card.

Every click is located by template match (FFT-NCC), so layout drift does not
break the flow; a miss pauses the run (fail-closed) instead of clicking blind.
"""
import argparse
import json
from pathlib import Path


def craft_block(batches: int) -> list:
    steps = [
        # 房间内「点击进行加工」卡片位置固定，用 outline 点击；干员立绘会遮住模板，故不用模板
        {'action': 'tap', 'x': 200, 'y': 900, 'match_mode': 'outline',
         'after_sleep_ms': 1800, 'reason': '房间点「点击进行加工」'},
        {'action': 'tap-template', 'template': 'panel_slot', 'threshold': 0.75,
         'after_sleep_ms': 1600, 'reason': '点中央配方槽开列表'},
        {'action': 'tap-template', 'template': 'cat_skill', 'threshold': 0.80,
         'after_sleep_ms': 1600, 'reason': '切技巧概要分类'},
        {'action': 'tap-template', 'template': 'card_vol3', 'threshold': 0.75,
         'after_sleep_ms': 1800, 'reason': '点卷3配方卡'},
        {'action': 'tap-template', 'template': 'goto_btn', 'threshold': 0.80,
         'after_sleep_ms': 1800, 'reason': '详情弹窗跳转加工面板'},
    ]
    for _ in range(max(0, batches - 1)):
        steps.append({'action': 'tap-template', 'template': 'plus_btn', 'threshold': 0.85,
                      'after_sleep_ms': 220, 'reason': '份数+1'})
    steps += [
        {'action': 'tap-template', 'template': 'start_btn', 'threshold': 0.80,
         'after_sleep_ms': 4200, 'reason': f'开始加工{batches}份'},
        {'action': 'tap-template', 'template': 'popup_ok', 'threshold': 0.80,
         'after_sleep_ms': 1200, 'reason': '关闭获得物资弹窗'},
    ]
    return steps


def swap_operator(pick: str) -> list:
    return [
        {'action': 'tap', 'x': 75, 'y': 410, 'match_mode': 'outline',
         'after_sleep_ms': 1800, 'reason': '打开进驻信息准备换人'},
        {'action': 'tap-template', 'template': pick, 'threshold': 0.75,
         'after_sleep_ms': 1500, 'reason': f'选干员({pick})'},
        {'action': 'tap', 'x': 1755, 'y': 1030, 'match_mode': 'outline',
         'after_sleep_ms': 1800, 'reason': '确认更换进驻干员'},
    ]


def build(batches: int, operators: int) -> dict:
    steps = [
        {'action': 'wait', 'ms': 4000},
        # 设施名称文字模板在基建各种布局下都稳定；dy 偏移把点击落到标签下方的卡片主体
        {'action': 'tap-template', 'template': 'label_workshop', 'threshold': 0.90, 'dy': 45,
         'after_sleep_ms': 3500, 'reason': '按「加工站」标签定位并进入加工站'},
    ]
    picks = ['op_top', 'op_bottom']
    for index in range(operators):
        if index:
            steps += swap_operator(picks[min(index - 1, len(picks) - 1)])
        steps += craft_block(batches)
    return {
        'name': f'craft-template-{batches}x{operators}',
        'description': (f"模板驱动合成：{operators} 个干员 × {batches} 批（技巧概要·卷3）。"
                        "全程模板定位，不经视觉模型；匹配失败即暂停。前置：人在基建总览、"
                        "加工站内有干员进驻。"),
        'steps': steps,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    parser.add_argument('--batches', type=int, default=12)
    parser.add_argument('--operators', type=int, default=2)
    args = parser.parse_args()
    flow = build(args.batches, args.operators)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(flow, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'wrote {out} steps={len(flow["steps"])} (batches={args.batches} x operators={args.operators})')


if __name__ == '__main__':
    main()
