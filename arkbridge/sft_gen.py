"""Deterministic SFT sample generation from game tables — zero hallucination by construction.

Generates three families of text samples (no tool calls; pure knowledge):
- mastery: per-operator skill mastery material requirements parsed from
  character_table/building_data (sampled).
- craft: every workshop formula as a QA pair.
- ops: page-coordinate/encoding facts with paraphrased question variants.
All rows carry review_status='generated_auto' (verifiable by construction from
local tables) and a source table list. The server trainer only ingests rows
whose review_status is 'approved' or 'generated_auto'.
"""
from __future__ import annotations

import json
from pathlib import Path
import random
import uuid

from .knowledge import Knowledge

_MASTERIES = {'m0m3': (0, 3)}
_RNG = random.Random(20261108)


def _mastery_samples(knowledge: Knowledge, operator_ids: list, per_operator_skills=(3,)) -> list:
    rows = []
    item = knowledge._table('item_table').get('items', {})
    for oid in operator_ids:
        try:
            operator = knowledge.lookup('character_table', oid)
        except (KeyError, ValueError):
            continue
        name = operator.get('name')
        if not name:
            continue
        for skill_index in per_operator_skills:
            try:
                plan = knowledge.plan_mastery(operator_id=oid, skill_index=skill_index,
                                              target_mastery=3, current_mastery=0, inventory={})
            except ValueError:
                continue
            req = plan['required']
            readable = {}
            for item_id, count in req.items():
                readable[item.get(item_id, {}).get('name', item_id)] = count
            skills = operator.get('skills') or []
            question = _RNG.choice([
                f'{name}的{skill_index}技能从专精0到专精3需要哪些材料？',
                f'我想把{name}的第{skill_index}技能练到专三，请列出全部材料需求。',
                f'{name} 技能{skill_index} 专精0→3 的材料清单是什么？'])
            stages = '；'.join(
                f"M{s['from_mastery']}→M{s['target_mastery']}：" +
                '、'.join(f"{item.get(c['id'], {}).get('name', c['id'])}×{c['count']}"
                          for c in s['costs'])
                for s in plan['stages'])
            answer = (f"{name} 第{skill_index}技能（{plan['skill_id']}）专精 0→3 共三阶段：{stages}。"
                      f"合计需求：{'、'.join(f'{k}×{v}' for k, v in readable.items())}；"
                      f"基础训练时长 {plan['base_training_seconds']} 秒（不含加成）。"
                      f"注意：以上为游戏表数据，实际开工前需确认精二与技能等级7。")
            rows.append({'schema': 'arkbridge.sft.gen.v1', 'kind': 'sft_sample',
                         'id': 'gen_' + uuid.uuid4().hex[:12],
                         'review_status': 'generated_auto', 'training_ready': True,
                         'family': 'mastery', 'task': question,
                         'messages': [{'role': 'user', 'content': question},
                                      {'role': 'assistant', 'content': answer}],
                         'source': ['character_table', 'building_data', 'item_table']})
    return rows


def _craft_samples(knowledge: Knowledge) -> list:
    rows = []
    building = knowledge._table('building_data')
    item = knowledge._table('item_table').get('items', {})
    for key, formula in building.get('workshopFormulas', {}).items():
        output_id = formula.get('itemId')
        if not output_id:
            continue
        out_name = item.get(output_id, {}).get('name', output_id)
        count = formula.get('count', 1)
        costs = {}
        for cost in formula.get('costs', []):
            costs[item.get(cost['id'], {}).get('name', cost['id'])] = cost['count']
        gold = formula.get('goldCost', 0)
        question = _RNG.choice([f'怎么在加工站合成{out_name}？',
                                f'{out_name} 的合成配方是什么？',
                                f'加工站里{out_name}需要什么材料？'])
        cost_text = '、'.join(f'{k}×{v}' for k, v in costs.items())
        answer = (f"加工站配方（{key}）：产出 {out_name}×{count}；"
                  f"消耗 {cost_text}" + (f"，龙门币×{gold}" if gold else "") +
                  f"；需要设施 {json.dumps(formula.get('requireRooms', []), ensure_ascii=False)}。"
                  "加工会消耗进驻干员心情，并有副产品产出概率。")
        rows.append({'schema': 'arkbridge.sft.gen.v1', 'kind': 'sft_sample',
                     'id': 'gen_' + uuid.uuid4().hex[:12],
                     'review_status': 'generated_auto', 'training_ready': True,
                     'family': 'craft', 'task': question,
                     'messages': [{'role': 'user', 'content': question},
                                  {'role': 'assistant', 'content': answer}],
                     'source': ['building_data', 'item_table']})
    return rows


def _ops_samples(facts_path: Path) -> list:
    rows = []
    data = json.loads(facts_path.read_text(encoding='utf-8-sig'))
    variants = {'page_home_anchors': ['主页的任务按钮在哪里？', '回仓库应该点哪个位置？', '主页各入口的坐标？'],
                'page_tasks_semantics': ['任务奖励怎么领取？', '任务列表的领取按钮在什么位置？', '为什么领取按钮点不动？'],
                'input_encoding_rules': ['ADB 怎么给游戏发点击？', '为什么 input tap 没有反应？', '模拟器点击用什么编码？'],
                'page_roster_semantics': ['怎么在干员列表快速找到某个干员？', '名册翻页为什么滚不动？'],
                'page_depot_semantics': ['怎么查看仓库材料库存？', 'MAA 仓库识别怎么用？'],
                'claim_day_semantics': ['每天的签到和免费单抽什么时候刷新？', '免费单抽前要检查什么？'],
                'home_particle_noise': ['为什么主页的自动点击总被拦截？', '粒子特效影响识别怎么办？']}
    for fact in data.get('facts', []):
        for question in variants.get(fact.get('id'), [f"关于{fact.get('title', '操作')}的知识？"]):
            rows.append({'schema': 'arkbridge.sft.gen.v1', 'kind': 'sft_sample',
                         'id': 'gen_' + uuid.uuid4().hex[:12],
                         'review_status': 'generated_auto', 'training_ready': True,
                         'family': 'ops', 'task': question,
                         'messages': [{'role': 'user', 'content': question},
                                      {'role': 'assistant', 'content': fact['text']}],
                         'source': ['ops_facts.json']})
    return rows


def generate(config, out_path: Path | None = None, max_operators: int = 999) -> dict:
    knowledge = Knowledge(config.dataset_root)
    character = knowledge._table('character_table')
    ids = [k for k, v in character.items()
           if isinstance(v, dict) and v.get('name') and not v.get('hideInRepository')]
    _RNG.shuffle(ids)
    rows = (_mastery_samples(knowledge, ids[:max_operators], per_operator_skills=(2, 3))
            + _craft_samples(knowledge))
    for facts in (Path(config.mastery_project_root) / 'data/kb/ops_facts.json',
                  Path(__file__).resolve().parent.parent / 'data/kb/ops_facts.json'):
        if facts.is_file():
            rows += _ops_samples(facts)
    out = out_path or (config.output_dir.parent / 'dataset' / 'sft_generated.jsonl')
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n',
                   encoding='utf-8')
    families = {}
    for r in rows:
        families[r['family']] = families.get(r['family'], 0) + 1
    return {'generated': len(rows), 'families': families, 'path': str(out)}
