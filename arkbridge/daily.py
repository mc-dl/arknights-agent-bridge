"""Bounded dry-run previews for daily modules: activity check-in, free pull, mastery start.

Every preview is read-only: it produces checklists, preconditions and legal terminal
states, records a local `pending` evidence row, and never claims a game-side fact.
Page identity must come from a fresh observation plus visual verification; nothing in
this module performs OCR, clicks, pulls, claims or crafting.
"""
from __future__ import annotations

from .state import StateStore

MODULES = ('activity-checkin', 'free-pull', 'mastery-start')

# Paying currencies are listed by display name only; item IDs are intentionally not
# asserted here because the payment gate is verified on screen, not from a table.
FORBIDDEN_FREE_PULL_PAYMENTS = ('合成玉', '源石', '寻访凭证')

CHECKIN_STEPS = (
    {'step': 1, 'action': 'observe', 'detail': '回到主页后获取新截图，确认左上角活动入口当天存在。'},
    {'step': 2, 'action': 'identify_event', 'detail': '按当前画面识别活动身份与有效期；不沿用历史活动名或历史坐标。'},
    {'step': 3, 'action': 'claim', 'detail': '执行签到领奖并等待结果反馈。'},
    {'step': 4, 'action': 'verify', 'detail': '验证领取标记或奖励入账，保存前后两张带时间戳的截图证据。'},
)

FREE_PULL_STEPS = (
    {'step': 1, 'action': 'observe', 'detail': '获取新截图并定位当前卡池入口。'},
    {'step': 2, 'action': 'confirm_free', 'detail': '读取免费字样与剩余次数；“单抽按钮存在”不等于免费机会存在。'},
    {'step': 3, 'action': 'call_dialog', 'detail': '只执行单抽并检查确认弹窗是否要求赠送机会。'},
    {'step': 4, 'action': 'verify', 'detail': '抽查免费次数已扣减与抽卡结算记录，保存前后截图证据。'},
)

MASTERY_PRECONDITIONS = (
    {'key': 'skill_level_7', 'detail': '第三技能等级须先达到7级才能专精。', 'verify': 'in_game_observation'},
    {'key': 'elite2_rank7', 'detail': '达到精二且目标所需基建Rank。', 'verify': 'in_game_observation'},
    {'key': 'training_room_level', 'detail': '训练室已升级到专精目标所需等级。', 'verify': 'in_game_observation'},
    {'key': 'training_slot_free', 'detail': '训练位当前空闲，未被其他干员占用。', 'verify': 'in_game_observation'},
    {'key': 'materials_funded', 'detail': '材料与龙门币按 plan_mastery 缺口到位；库存由调用方提供，可能是假设值。', 'verify': 'caller_inventory_then_observation'},
    {'key': 'hours_horizon', 'detail': '每阶段训练以小时计，跨游戏日持久化预计完成时间，之后重新读取实际训练状态再断言完成。', 'verify': 'cross_day_recheck'},
)


def _observation_summary(meta: dict) -> dict:
    return {'observation_id': meta['id'], 'width': meta['width'], 'height': meta['height'],
            'captured_at': meta.get('captured_at'), 'sha256': meta['sha256'],
            'page_identity': 'candidate_pending_visual_verification'}


def _record_pending(bridge, task_id: str, module: str, observation_id) -> dict:
    store = StateStore(bridge.config.output_dir / 'state.sqlite',
                       timezone=bridge.config.timezone, reset_hour=bridge.config.reset_hour)
    game_day = store.game_day()
    evidence = {'mode': 'dry_run', 'module': module, 'observation_id': observation_id,
                'recorded_by': 'preview_daily', 'account_state_verified': False}
    try:
        row = store.update(bridge.config.server, game_day, task_id, 'pending', evidence)
        return {'recorded': True, 'server': bridge.config.server, 'game_day': game_day, 'row': row}
    except ValueError as exc:
        return {'recorded': False, 'game_day': game_day, 'reason': str(exc),
                'note': 'Existing evidence was left untouched'}


def preview_daily(bridge, args: dict) -> dict:
    """Return the module preview and record a local pending evidence row."""
    module = args['module']
    observation_id = args.get('observation_id')
    observation, page_identity = None, 'none_captured_pending_observation'
    if observation_id:
        observation = _observation_summary(bridge.observation_meta(observation_id))
        page_identity = 'candidate_pending_visual_verification'
    result = {'module': module, 'mode': 'dry_run', 'executed': False,
              'account_state_verified': False, 'observation': observation,
              'page_identity': page_identity, 'warnings': [
                  'This preview describes required checks; it is not an execution result.',
                  'Game-page facts must be re-verified with a fresh observation at execution time.']}

    if module == 'activity-checkin':
        task_id = 'daily/activity-checkin'
        steps, terminals = CHECKIN_STEPS, ('claimed', 'already_claimed', 'no_active_event', 'event_unknown')
        result['entry_rule'] = '主页左上角活动入口按当天画面识别；无活动时终点为 no_active_event，不是失败。'
    elif module == 'free-pull':
        task_id = 'daily/free-pull'
        steps, terminals = FREE_PULL_STEPS, ('free_pull_used', 'no_free_chance', 'pool_or_event_unknown')
        result['qualifies'] = 'unknown'
        result['forbidden_payments'] = {'names': FORBIDDEN_FREE_PULL_PAYMENTS,
                                        'rule': '确认弹窗要求赠送机会才继续；要求支付列表内任一货币则拒绝执行并停止。'}
        result['anti_repeat_rule'] = '免费次数用尽即结束；不网络重试重复抽，不回退消耗付费资源。'
    elif module == 'mastery-start':
        operator_id = args.get('operator_id')
        if not operator_id:
            raise ValueError('mastery-start requires operator_id')
        task_id = f'daily/mastery-start/{operator_id}'
        steps, terminals = MASTERY_PRECONDITIONS, ('training_started', 'precondition_missing', 'materials_short')
        result['plan'] = bridge.knowledge.plan_mastery(
            operator_id=operator_id, skill_index=args.get('skill_index', 3),
            target_mastery=args.get('target_mastery', 3), current_mastery=args.get('current_mastery', 0),
            inventory=args.get('inventory') or {}, reserved=args.get('reserved') or {})
        result['plan_note'] = 'Plan is hypothetical until materials are re-read from the depot with a verified inventory.'
    else:  # pragma: no cover - schema enum should prevent this
        raise ValueError(f'unsupported module: {module}')

    result.update(task_id=task_id, steps=steps, legal_terminal_states=list(terminals))
    result['state_record'] = _record_pending(bridge, task_id, module, observation_id)
    return result
