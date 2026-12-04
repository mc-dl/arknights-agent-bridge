"""Whitelisted read-only tools shared by CLI and the model agent."""
import json
from pathlib import Path
import time

from .daily import MODULES, preview_daily
from .craft import CATEGORY_XY, MAX_BATCHES, QUALITY_XY, craft_status, plan_craft
from .device import ControllerLease, Device
from .knowledge import Knowledge
from .maa import admission_report
from .maa_runner import MaaRunner, TASKS
from .runs import read_run
from . import tasks as tasklib


def _object(properties=None, required=()):
    return {'type': 'object', 'properties': properties or {},
            'required': list(required), 'additionalProperties': False}


TEXT = {'type': 'string', 'minLength': 1, 'maxLength': 8000}
COUNTS = {'type': 'object', 'additionalProperties': {'type': 'integer', 'minimum': 0}}
SPECS = {
    'get_run_report': ('按 run_id 读取加工站、固定流程、活动脚本、MaaCore 或组合任务的本地证据报告。',
        _object({'run_id': TEXT}, ['run_id'])),
    'plan_maa': ('预览 MaaCore 仓库、任务奖励或抄作业。抄作业须提供本地作业文件路径。',
        _object({'module': {'type': 'string', 'enum': list(TASKS)},
                 'filename': TEXT,
                 'timeout': {'type': 'integer', 'minimum': 1, 'maximum': 2400},
                 'use_sanity_potion': {'type': 'boolean'}}, ['module'])),
    'plan_craft': ('预览单个加工站配方。返回请求份数、模板与前置条件，库存及实际获得数量待核验。',
        _object({'card_template': TEXT,
                 'category': {'type': 'string', 'enum': list(CATEGORY_XY)},
                 'quality': {'type': 'string', 'enum': list(QUALITY_XY)},
                 'batches': {'type': 'integer', 'minimum': 1, 'maximum': MAX_BATCHES}},
                ['card_template', 'category', 'quality', 'batches'])),
    'craft_status': ('读取指定加工任务的本地运行记录和截图证据。',
        _object({'run_id': TEXT}, ['run_id'])),
    'search_knowledge': ('查询公开知识库，返回带来源与日期的短摘录；不代表当前账号状态。',
        _object({'query': TEXT, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 20}}, ['query'])),
    'lookup_game_data': ('按白名单游戏表和精确实体ID查数据。干员表character_table，物品表item_table。',
        _object({'table': TEXT, 'entity_id': TEXT}, ['table', 'entity_id'])),
    'plan_mastery': ('计算指定技能专精阶段成本与递归合成缺口。skill_index=3是第三技能；target_mastery=3是专三。库存须显式提供，结果是假设计划。',
        _object({'operator_id': TEXT, 'skill_index': {'type': 'integer', 'minimum': 1, 'maximum': 3},
                 'target_mastery': {'type': 'integer', 'minimum': 1, 'maximum': 3},
                 'current_mastery': {'type': 'integer', 'minimum': 0, 'maximum': 2},
                 'inventory': COUNTS, 'reserved': COUNTS},
                ['operator_id', 'skill_index', 'target_mastery', 'current_mastery', 'inventory'])),
    'observe_game': ('通过ADB获取新截图及时间/hash/尺寸。画面内容由多模态模型读取，不伪造OCR或页面识别。', _object()),
    'get_task_state': ('读取证据支持的任务状态；无记录表示未知，不能推断未执行或已完成。', _object({'task_id': TEXT})),
    'locate_ui': ('可选视觉端点定位截图目标，返回0..1000坐标及原图候选坐标；仅建议，不执行。',
        _object({'observation_id': TEXT, 'target': TEXT}, ['observation_id', 'target'])),
    'maa_status': ('检查MAA文件及接入前置条件，不启动MAA，不推断GUI是否正在执行。', _object()),
    'list_tasks': ('列出 Agent 任务层的能力与参数契约。',
        _object()),
    'describe_task': ('查看单个任务的参数、证据与风险等级。',
        _object({'task': TEXT}, ['task'])),
    'plan_task': ('预览任务并创建本地 run 目录；不执行任何游戏输入。',
        _object({'task': TEXT, 'params': {'type': 'object'}}, ['task'])),
    'search_ops': ('检索本桥接产出的操作知识库（已验证的点击坐标/输入编码规则/页面语义/干员状态/材料计划），快速决策用；不代表当前账号实时状态。',
        _object({'query': TEXT, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 20}}, ['query'])),
    'preview_daily': ('生成日常模块的只读dry-run预览：流程清单、前置条件与合法终态；并写入本地pending证据。不点击、不消耗、不断言完成。',
        _object({'module': {'type': 'string', 'enum': list(MODULES)},
                 'observation_id': TEXT,
                 'operator_id': TEXT,
                 'skill_index': {'type': 'integer', 'minimum': 1, 'maximum': 3},
                 'target_mastery': {'type': 'integer', 'minimum': 1, 'maximum': 3},
                 'current_mastery': {'type': 'integer', 'minimum': 0, 'maximum': 2},
                 'inventory': COUNTS, 'reserved': COUNTS},
                ['module'])),
}


def _validate(value, spec, path='arguments'):
    kind = spec.get('type')
    if kind == 'object':
        if not isinstance(value, dict):
            raise ValueError(f'{path} must be an object')
        properties = spec.get('properties', {})
        if set(spec.get('required', ())) - value.keys():
            raise ValueError(f'{path}: required fields missing')
        additional = spec.get('additionalProperties', True)
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError('Object keys must be strings')
            if key in properties:
                _validate(item, properties[key], path + '.' + key)
            elif additional is False:
                raise ValueError(f'{path}: unknown field {key}')
            elif isinstance(additional, dict):
                _validate(item, additional, path + '.' + key)
    elif kind == 'integer':
        if type(value) is not int or value < spec.get('minimum', value) or value > spec.get('maximum', value):
            raise ValueError(f'{path} is outside integer bounds')
    elif kind == 'boolean':
        if type(value) is not bool:
            raise ValueError(f'{path} must be a boolean')
    elif kind == 'string':
        if not isinstance(value, str) or not spec.get('minLength', 0) <= len(value) <= spec.get('maxLength', len(value)) or not value.strip():
            raise ValueError(f'{path} must be nonempty bounded text')
        allowed = spec.get('enum')
        if allowed is not None and value not in allowed:
            raise ValueError(f'{path} must be one of: {", ".join(allowed)}')


class Bridge:
    def __init__(self, config, *, knowledge=None, device=None, vision_client=None, ops_kb=None):
        self.config = config
        self.knowledge = knowledge or Knowledge(config.dataset_root)
        self.device = device or Device(config.adb_path, config.serial, config.output_dir / 'observations')
        self.vision_client = vision_client
        self.ops_kb = ops_kb
        self.timings = []

    def schemas(self):
        return [{'type': 'function', 'function': {'name': name, 'description': description,
                'parameters': schema}} for name, (description, schema) in SPECS.items()]

    def call(self, name, args):
        if name not in SPECS:
            raise ValueError('Unknown or non-read-only tool')
        _validate(args, SPECS[name][1])
        started = time.perf_counter()
        try:
            return self._call(name, args)
        finally:
            self.timings.append({'tool': name, 'elapsed_ms': round((time.perf_counter()-started)*1000, 2)})

    def _call(self, name, args):
        if name == 'get_run_report':
            return read_run(self.config, args['run_id'])
        if name == 'plan_maa':
            params = {key: args[key] for key in ('filename', 'use_sanity_potion') if key in args}
            return MaaRunner(self.config).run(args['module'], timeout=args.get('timeout', 120),
                                              params=params)
        if name == 'plan_craft':
            return plan_craft(self.config, **args)
        if name == 'craft_status':
            return craft_status(self.config, **args)
        if name == 'search_knowledge':
            return {'matches': self.knowledge.search(**args), 'account_state_verified': False}
        if name == 'lookup_game_data':
            return {'entity': self.knowledge.lookup(**args), 'source': 'local game-data snapshot', 'account_state_verified': False}
        if name == 'plan_mastery':
            return self.knowledge.plan_mastery(**args)
        if name == 'preview_daily':
            return preview_daily(self, args)
        if name == 'search_ops':
            from .ops_kb import OpsKB
            index = self.config.output_dir.parent / 'ops_index.sqlite'
            if self.ops_kb is None and not index.is_file():
                return {'matches': [], 'note': 'ops index missing; run: python -m arkbridge rebuild-ops'}
            kb = self.ops_kb or OpsKB(index)
            return {'matches': kb.search(**args), 'account_state_verified': False}
        if name == 'list_tasks':
            return {'tasks': tasklib.list_tasks()}
        if name == 'describe_task':
            return tasklib.describe(args['task'])
        if name == 'plan_task':
            return tasklib.plan(args['task'], args.get('params') or {})
        if name == 'maa_status':
            return admission_report(self.config)
        if name == 'observe_game':
            self.config.output_dir.mkdir(parents=True, exist_ok=True)
            with ControllerLease(self.config.output_dir):
                result = self.device.capture()
                result['observation_id'] = result['id']
                result['page_recognition'] = 'not_performed'
                result['executed'] = False
                directory = self.config.output_dir / 'observation_registry'
                directory.mkdir(parents=True, exist_ok=True)
                (directory / (result['id'] + '.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
            return result
        if name == 'get_task_state':
            return self._state(args.get('task_id'))
        if name == 'locate_ui':
            path = self.image_path(args['observation_id'])
            if self.vision_client is None:
                return {'error': 'vision_not_configured', 'found': False, 'executed': False}
            from .agent import propose_ui
            proposal = propose_ui(self.vision_client, path, args['target'])
            if proposal.get('found'):
                meta = self._observation(args['observation_id'])
                width, height = meta['width'], meta['height']
                if proposal.get('point'):
                    x, y = proposal['point']
                    proposal['guest_point'] = [round(x*(width-1)/1000), round(y*(height-1)/1000)]
                if proposal.get('bbox'):
                    x1, y1, x2, y2 = proposal['bbox']
                    proposal['guest_bbox'] = [round(x1*(width-1)/1000), round(y1*(height-1)/1000),
                                              round(x2*(width-1)/1000), round(y2*(height-1)/1000)]
                proposal.update(observation_id=args['observation_id'], coordinate_frame='android_guest_pixels',
                                guest_bbox_convention='inclusive_pixel_centers')
            return proposal
        raise ValueError('Unimplemented tool')

    def _observation(self, observation_id):
        if not isinstance(observation_id, str) or not observation_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in observation_id):
            raise KeyError('Unknown observation')
        path = self.config.output_dir / 'observation_registry' / (observation_id + '.json')
        if not path.is_file():
            raise KeyError('Unknown observation')
        return json.loads(path.read_text(encoding='utf-8'))

    def image_path(self, observation_id):
        path = Path(self._observation(observation_id)['image']).resolve()
        if not path.is_relative_to(self.config.output_dir.resolve()) or not path.is_file():
            raise KeyError('Registered image is missing or outside output directory')
        return path

    def observation_meta(self, observation_id):
        """Return the registered capture metadata for a known observation id."""
        return self._observation(observation_id)

    def _state(self, task_id=None):
        from .state import StateStore
        store = StateStore(self.config.output_dir / 'state.sqlite', timezone=self.config.timezone,
                           reset_hour=self.config.reset_hour)
        day = store.game_day()
        if task_id:
            row = store.get(self.config.server, day, task_id)
            records = [row] if row else []
        else:
            records = store.list_tasks(self.config.server, day)
        return {'server': self.config.server, 'game_day': day, 'tasks': records,
                'empty_means': 'unknown; not verified on this account'}
