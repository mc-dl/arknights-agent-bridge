"""Run with python -m arkbridge. All model-visible tools are read-only."""
import argparse
import json
import os
from pathlib import Path
import sys
import time

from .agent import Agent
from .bridge import Bridge
from .config import Config
from .craft import CATEGORY_XY, QUALITY_XY
from .doctor import doctor
from .model import ModelClient, ModelConfig, ModelError
from .trace import save_trace


def _json_arg(text):
    if text.startswith('@'):
        return json.loads(Path(text[1:]).read_text(encoding='utf-8-sig'))
    return json.loads(text)


def _parser():
    parser = argparse.ArgumentParser(description='明日方舟 DeepSeek + RAG + BlueStacks 桥接')
    parser.add_argument('--config', type=Path, help='Non-secret JSON config; relative paths resolve beside it')
    parser.add_argument('--output', type=Path, help='Also save command result as JSON')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('doctor', 'tools', 'observe', 'demo'):
        commands.add_parser(name)
    tasks = commands.add_parser('tasks', help='Agent task layer: list/describe/plan/run/resume/finish/runs')
    tasks.add_argument('rest', nargs=argparse.REMAINDER, help='subcommand and arguments')
    commands.add_parser('mcp', help='Run the MCP stdio server exposing tasks as tools')
    ev = commands.add_parser('evidence', help='Summarize a MaaCore run directory as structured evidence')
    ev.add_argument('run_dir')
    tool_call = commands.add_parser('tool-call', help='Invoke a registered read-only tool with JSON')
    tool_call.add_argument('name')
    tool_call.add_argument('--args', default='{}', help='JSON object or @path.json')
    search = commands.add_parser('search')
    search.add_argument('query')
    search.add_argument('--limit', type=int, default=3)
    lookup = commands.add_parser('lookup')
    lookup.add_argument('table')
    lookup.add_argument('entity_id')
    plan = commands.add_parser('plan-mastery')
    plan.add_argument('operator_id')
    plan.add_argument('--skill-index', type=int, default=3)
    plan.add_argument('--current', type=int, default=0)
    plan.add_argument('--target', type=int, default=3)
    plan.add_argument('--inventory', default='{}', help='JSON counts or @path.json; default empty hypothetical inventory')
    plan.add_argument('--reserved', default='{}', help='JSON counts or @path.json')
    state = commands.add_parser('state')
    state.add_argument('--task-id')
    daily = commands.add_parser('daily', help='只读 dry-run 日常预览；写入本地pending证据，不执行游戏输入')
    daily.add_argument('module', choices=['activity-checkin', 'free-pull', 'mastery-start'])
    daily.add_argument('--observation-id', help='已有观察ID；用于回忆一次候选截图，替代当天新抓画面')
    daily.add_argument('--operator-id', help='mastery-start 必填')
    daily.add_argument('--skill-index', type=int, default=3)
    daily.add_argument('--current', type=int, default=0)
    daily.add_argument('--target', type=int, default=3)
    daily.add_argument('--inventory', default='{}', help='JSON counts or @path.json; 默认为空表示假设库存')
    daily.add_argument('--reserved', default='{}', help='JSON counts or @path.json')
    maa = commands.add_parser('maa-run', help='Preview finite MaaCore task; execution is separate from the model tool registry')
    from .maa_runner import TASKS as _MAA_TASKS
    maa.add_argument('module', choices=list(_MAA_TASKS))
    maa.add_argument('--execute', action='store_true', help='Run live after GUI/lease checks; changes game state')
    maa.add_argument('--timeout', type=float, default=120)
    maa.add_argument('--file', default='', help='copilot: 作业 JSON 路径')
    maa.add_argument('--no-formation', action='store_true', help='copilot: 关闭自动编队')
    maa.add_argument('--no-ignore-requirements', action='store_true', help='copilot: 不忽略干员属性要求')
    maa.add_argument('--no-add-trust', action='store_true', help='copilot: 不补充低信赖干员')
    maa.add_argument('--no-sanity-potion', action='store_true', help='copilot: 不使用理智药剂')
    maa.add_argument('--params', default='{}', help='JSON object or @file: module-specific overrides')
    tap = commands.add_parser('tap-verified', help='单步验证点击：默认dry-run；--execute 在截图hash一致且持有控制租约时单击一次并存前后证据')
    tap.add_argument('--observation-id', required=True, help='参照观察的ID；执行前会重新截图比对其hash')
    tap.add_argument('--x', type=int, required=True)
    tap.add_argument('--y', type=int, required=True)
    tap.add_argument('--reason', required=True, help='点击原因（至少5字符），写入本地证据记录')
    tap.add_argument('--anchor', help="动态背景页面用：静态锚点区 x1,y1,x2,y2（如任务tile文案区），必须逐像素稳定")
    tap.add_argument('--anchor-tolerance', type=float, default=None,
                     help='锚点容差（变化像素比例上限），默认 0.005；飘雪粒子等轻微动画可放宽到 0.03')
    tap.add_argument('--target-tolerance', type=float, default=None,
                     help='目标区容差，默认 0.10；奖励弹窗/粒子密集目标可放宽到 0.3')
    tap.add_argument('--match-mode', choices=['pixel', 'outline'], default='pixel',
                     help='outline=按钮轮廓边缘覆盖率判定（粒子噪声免疫），需 Pillow')
    tap.add_argument('--input-kind', choices=['tap', 'touchscreen', 'swipe'], default='touchscreen',
                     help='ADB tap 编码；默认 touchscreen（源为触屏的指针事件，普通 tap 对游戏可能被忽略）')
    tap.add_argument('--execute', action='store_true', help='真机执行；不加则仅做预演检查')
    ds = commands.add_parser('export-dataset', help='把操作证据导出为数据集（RAG块 + 受审核门约束的SFT样本）')
    ds.add_argument('--all', action='store_true', help='附带导出 unreviewed 轨迹为候选样本（review_status=unreviewed）')
    ds.add_argument('--no-sft', action='store_true')
    ds.add_argument('--no-rag', action='store_true')
    ds.add_argument('--output', help='输出目录，默认 data/dataset（配置同级）')
    commands.add_parser('rebuild-ops', help='重建操作知识库索引（数据集RAG块+事实档案+干员状态）')
    ops_search = commands.add_parser('search-ops', help='查询操作知识库')
    ops_search.add_argument('query')
    ops_search.add_argument('--limit', type=int, default=3)
    review = commands.add_parser('review', help='SFT样本人工审核：写入 review.json，导出时生效')
    review.add_argument('sample_id', help='样本ID（sft_...）或轨迹文件名')
    group = review.add_mutually_exclusive_group(required=True)
    group.add_argument('--approve', action='store_true')
    group.add_argument('--reject', action='store_true')
    review.add_argument('--note', default='', help='审核备注（如：回答已核对/末尾有无用查询）')
    batch = commands.add_parser('batch-verified', help='固定流程批量点击：首目标轮廓校验+连续执行+单次末帧验证')
    batch.add_argument('--observation-id', required=True)
    batch.add_argument('--steps', required=True,
                       help='JSON 数组，如 [{"x":958,"y":960,"sleep":1200},{"x":75,"y":62}]')
    batch.add_argument('--reason', required=True)
    batch.add_argument('--dry-run', action='store_true')
    flow = commands.add_parser('run-flow', help='预览或执行固定流程，逐步保存证据')
    flow.add_argument('flow_file', help='流程 JSON 路径')
    flow_mode = flow.add_mutually_exclusive_group()
    flow_mode.add_argument('--dry-run', action='store_true', help='按当前画面预览（默认）')
    flow_mode.add_argument('--execute', action='store_true', help='执行流程内的游戏输入')
    commands.add_parser('gen-sft', help='从游戏表确定性生成 SFT 训练样本（零幻觉构造）')
    grab = commands.add_parser('grab-template', help='从已验证截图裁出界面模板（供 tap-template 使用）')
    grab.add_argument('--name', required=True)
    grab.add_argument('--box', required=True, help='x1,y1,x2,y2')
    grab.add_argument('--observation-id')
    grab.add_argument('--note', default='')
    locate = commands.add_parser('locate-template', help='在最新画面中定位模板（不点击）')
    locate.add_argument('--name', required=True)
    locate.add_argument('--threshold', type=float, default=0.85)
    commands.add_parser('list-templates', help='列出全部已采集模板')
    gwp = commands.add_parser('goto-workshop-panel', help='状态机导航到加工站配方面板')
    gwp.add_argument('--dry-run', action='store_true')
    commands.add_parser('identify-screen', help='识别当前页面（页面模板打分）')
    craft = commands.add_parser('craft-batches', help='在已载入的加工面板连续合成N批')
    craft.add_argument('--batches', type=int, required=True)
    craft.add_argument('--dry-run', action='store_true')
    cv3 = commands.add_parser('craft-vol3', help='一条命令：导航到加工站→选卷3→合成N批')
    cv3.add_argument('--count', type=int, required=True)
    cv3.add_argument('--dry-run', action='store_true')
    ci = commands.add_parser('craft-item', help='预览或执行加工站配方（默认预览）')
    ci.add_argument('--card', required=True, help='卡片模板名，如 card_chiral')
    ci.add_argument('--category', default='elite', choices=CATEGORY_XY)
    ci.add_argument('--quality', default='epic', choices=QUALITY_XY)
    ci.add_argument('--batches', type=int, required=True)
    mode = ci.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true', help='只生成计划（默认）')
    mode.add_argument('--execute', action='store_true', help='在空加工面板上执行一次')
    drag = commands.add_parser('drag-verified', help='单步验证拖拽/翻页：与 tap-verified 相同的证据管道')
    drag.add_argument('--observation-id', required=True)
    drag.add_argument('--from', dest='start', required=True, help='x1,y1 起点')
    drag.add_argument('--to', dest='end', required=True, help='x2,y2 终点')
    drag.add_argument('--duration', type=int, default=400, help='毫秒，50..2000')
    drag.add_argument('--anchor', help='可选静态锚点区 x1,y1,x2,y2')
    drag.add_argument('--reason', required=True)
    drag.add_argument('--execute', action='store_true')
    ask = commands.add_parser('ask')
    ask.add_argument('task')
    ask.add_argument('--allow-api', action='store_true', help='Allow billed model calls and sending requested screenshots to the endpoint')
    ask.add_argument('--screenshot', action='store_true', help='Attach a fresh BlueStacks image to the first request')
    ask.add_argument('--provider', choices=('cloud', 'local'), default=os.environ.get('ARK_MODEL_PROVIDER', 'cloud'))
    ask.add_argument('--base-url')
    ask.add_argument('--api-key-env', help='Credential environment variable name (empty for no Authorization)')
    ask.add_argument('--model')
    ask.add_argument('--model-tools', action=argparse.BooleanOptionalAction,
                     help='Send function tool definitions (default: cloud only)')
    ask.add_argument('--max-rounds', type=int, default=6)
    ask.add_argument('--max-tool-calls', type=int, default=24)
    return parser


def _demo(bridge):
    class OfflineClient:
        def __init__(self):
            self.rounds = 0
        def complete(self, messages, tools=None):
            self.rounds += 1
            if self.rounds == 1:
                return {'role': 'assistant', 'content': None, 'tool_calls': [
                    {'id': 'demo_search', 'type': 'function', 'function': {'name': 'search_knowledge', 'arguments': json.dumps({'query': '技能专精 训练室', 'limit': 2})}},
                    {'id': 'demo_plan', 'type': 'function', 'function': {'name': 'plan_mastery', 'arguments': json.dumps({'operator_id': 'char_136_hsguma', 'skill_index': 3, 'current_mastery': 0, 'target_mastery': 3, 'inventory': {}})}}]}
            return {'role': 'assistant', 'content': '离线协议演示完成：已调用真实知识检索与星熊S3材料规划；库存为空的假设输入，不代表账号实际材料；未执行游戏动作。'}
    result = Agent(OfflineClient(), bridge).run('演示检索与专精规划')
    result['api_called'] = False
    result['offline_protocol_demo'] = True
    path = save_trace(bridge.config.output_dir, result, bridge.timings)
    return {key: value for key, value in result.items() if key != 'messages'} | {'trace': str(path), 'timings': bridge.timings}


def main(argv=None):
    args = _parser().parse_args(argv)
    started = time.perf_counter()
    if args.command == 'tasks':
        from .tasks_cli import main as tasks_main
        try:
            payload, code = tasks_main(list(args.rest), args.config)
        except SystemExit as exc:  # argparse errors inside the subcommand
            return int(exc.code or 0)
        text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
        print(text)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text, encoding='utf-8')
        return code
    if args.command == 'mcp':
        from .mcp_server import serve
        serve(sys.stdin, sys.stdout)
        return 0
    try:
        if args.command == 'ask' and not args.allow_api:
            result, code = {'error': 'api_opt_in_required', 'detail': 'Use --allow-api after configuring the model endpoint and environment credential.'}, 2
        else:
            if args.config:
                cfg = Config.load(args.config)
            else:
                _default = Path(__file__).resolve().parents[1] / 'config.local.json'
                cfg = Config.load(_default) if _default.is_file() else Config()
            bridge = Bridge(cfg)
            code = 0
            if args.command == 'doctor':
                result = doctor(cfg)
            elif args.command == 'tools':
                result = bridge.schemas()
            elif args.command == 'tool-call':
                result = bridge.call(args.name, _json_arg(args.args))
            elif args.command == 'search':
                result = bridge.call('search_knowledge', {'query': args.query, 'limit': args.limit})
            elif args.command == 'lookup':
                result = bridge.call('lookup_game_data', {'table': args.table, 'entity_id': args.entity_id})
            elif args.command == 'plan-mastery':
                result = bridge.call('plan_mastery', {'operator_id': args.operator_id, 'skill_index': args.skill_index,
                    'current_mastery': args.current, 'target_mastery': args.target,
                    'inventory': _json_arg(args.inventory), 'reserved': _json_arg(args.reserved)})
            elif args.command == 'observe':
                result = bridge.call('observe_game', {})
            elif args.command == 'state':
                result = bridge.call('get_task_state', {'task_id': args.task_id} if args.task_id else {})
            elif args.command == 'daily':
                payload = {'module': args.module}
                if args.observation_id:
                    payload['observation_id'] = args.observation_id
                if args.module == 'mastery-start':
                    payload.update({'operator_id': args.operator_id, 'skill_index': args.skill_index,
                                    'current_mastery': args.current, 'target_mastery': args.target,
                                    'inventory': _json_arg(args.inventory), 'reserved': _json_arg(args.reserved)})
                result = bridge.call('preview_daily', payload)
            elif args.command == 'demo':
                result = _demo(bridge)
            elif args.command == 'maa-run':
                from .maa_runner import MaaRunner
                extra = _json_arg(getattr(args, 'params', '{}') or '{}')
                overrides = extra or None
                if args.module == 'copilot':
                    overrides = {'filename': args.file,
                                 'formation': not args.no_formation,
                                 'ignore_requirements': not args.no_ignore_requirements,
                                 'add_trust': not args.no_add_trust,
                                 'use_sanity_potion': not args.no_sanity_potion}
                    overrides.update(extra)
                result = MaaRunner(cfg).run(args.module, execute=args.execute,
                                            timeout=args.timeout, params=overrides)
                code = 0 if result['status'] in ('preview', 'chain_completed') else 3
            elif args.command == 'tap-verified':
                from .actions import run_tap_verified
                anchor = None
                if args.anchor:
                    values = [int(v) for v in args.anchor.split(',')]
                    if len(values) != 4:
                        raise ValueError('--anchor expects x1,y1,x2,y2')
                    anchor = tuple(values)
                result = run_tap_verified(cfg, args.observation_id, args.x, args.y, args.reason,
                                          execute=args.execute, anchor=anchor, input_kind=args.input_kind,
                                          anchor_tolerance=args.anchor_tolerance,
                                          target_tolerance=args.target_tolerance,
                                          match_mode=args.match_mode)
                code = 0 if result['status'] in ('preview', 'tapped') else 3
            elif args.command == 'export-dataset':
                from .dataset_export import export_dataset
                result = export_dataset(cfg, sft=not args.no_sft, rag=not args.no_rag,
                                        include_unreviewed=args.all,
                                        output_dir=args.output)
            elif args.command == 'rebuild-ops':
                from .ops_kb import OpsKB
                from .dataset_export import export_dataset
                export_dataset(cfg, include_unreviewed=True)
                sources = [cfg.output_dir.parent / 'dataset' / 'rag_chunks.jsonl',
                           cfg.output_dir / 'talulah_status_20261106.json',
                           cfg.output_dir.parent / 'kb' / 'ops_facts.json',
                           cfg.output_dir.parent / 'kb' / 'page_map_facts.json',
                           cfg.output_dir.parent.parent / 'docs' / 'plan-talulah-s2-real.json',
                           cfg.output_dir.parent.parent / 'docs' / 'plan-talulah-s3-real.json']
                result = OpsKB(cfg.output_dir.parent / 'ops_index.sqlite').rebuild(sources)
            elif args.command == 'search-ops':
                from .ops_kb import OpsKB
                result = {'matches': OpsKB(cfg.output_dir.parent / 'ops_index.sqlite').search(
                    args.query, limit=args.limit)}
            elif args.command == 'review':
                review_path = cfg.output_dir.parent / 'dataset' / 'review.json'
                review_path.parent.mkdir(parents=True, exist_ok=True)
                ledger = {}
                if review_path.is_file():
                    ledger = json.loads(review_path.read_text(encoding='utf-8'))
                key = args.sample_id
                entry = {'verdict': 'approved' if args.approve else 'rejected',
                         'note': args.note, 'reviewed_at': time.time(), 'reviewer': 'user'}
                ledger[key] = entry
                review_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding='utf-8')
                result = {'reviewed': key, **entry}
            elif args.command == 'batch-verified':
                from .actions import run_batch_verified
                result = run_batch_verified(cfg, args.observation_id, _json_arg(args.steps),
                                            args.reason, execute=not args.dry_run)
            elif args.command == 'run-flow':
                from .flow import load_flow, run_flow
                result = run_flow(cfg, load_flow(args.flow_file), execute=args.execute)
                code = 0 if result['status'] in ('preview', 'completed') else 3
            elif args.command == 'gen-sft':
                from .sft_gen import generate
                result = generate(cfg)
            elif args.command == 'grab-template':
                from .templates import capture_template
                box = tuple(int(v) for v in args.box.split(','))
                result = capture_template(cfg, args.name, box, args.observation_id, args.note)
            elif args.command == 'locate-template':
                from .templates import locate
                result = locate(cfg, args.name, threshold=args.threshold)
            elif args.command == 'list-templates':
                from .templates import list_templates
                result = list_templates(cfg)
            elif args.command == 'goto-workshop-panel':
                from .navigate import goto_workshop_panel
                result = goto_workshop_panel(cfg, execute=not args.dry_run)
            elif args.command == 'identify-screen':
                from .navigate import identify
                result = identify(cfg)
            elif args.command == 'craft-batches':
                from .navigate import craft_batches
                result = craft_batches(cfg, args.batches, execute=not args.dry_run)
            elif args.command == 'craft-vol3':
                from .navigate import craft_vol3
                result = craft_vol3(cfg, args.count, execute=not args.dry_run)
            elif args.command == 'craft-item':
                from .craft import craft_item
                result = craft_item(cfg, args.card, args.category, args.quality,
                                    args.batches, execute=args.execute)
                code = 0 if result['status'] in ('preview', 'reward_popup_observed') else 3
            elif args.command == 'drag-verified':
                from .actions import run_drag_verified
                def _pair(text):
                    values = [int(v) for v in text.split(',')]
                    if len(values) != 2:
                        raise ValueError('expected x,y')
                    return tuple(values)
                anchor = _pair(args.anchor) if args.anchor else None
                x1, y1 = _pair(args.start)
                x2, y2 = _pair(args.end)
                result = run_drag_verified(cfg, args.observation_id, x1, y1, x2, y2,
                                           args.duration, args.reason, execute=args.execute, anchor=anchor)
                code = 0 if result['status'] in ('preview', 'tapped') else 3
            elif args.command == 'evidence':
                from .evidence import summarize_run
                result = summarize_run(Path(args.run_dir))
            elif args.command == 'ask':
                model_config = ModelConfig.from_provider(
                    cfg, args.provider, base_url=args.base_url, model_id=args.model,
                    api_key_env=args.api_key_env, send_tools=args.model_tools,
                )
                client = ModelClient(model_config, allow_api=True)
                if args.provider == 'local':
                    bridge.vision_client = client
                elif cfg.vision_base_url and cfg.vision_model:
                    bridge.vision_client = ModelClient(ModelConfig(base_url=cfg.vision_base_url,
                        model_id=cfg.vision_model, api_key_env=cfg.vision_api_key_env), allow_api=True)
                run = Agent(client, bridge, max_rounds=args.max_rounds, max_tool_calls=args.max_tool_calls).run(args.task, attach_observation=args.screenshot)
                trace = save_trace(cfg.output_dir, run, bridge.timings)
                result = {key: value for key, value in run.items() if key != 'messages'}
                result.update(trace=str(trace), elapsed_ms=round((time.perf_counter()-started)*1000, 2), tool_timings=bridge.timings)
                code = 0 if result['status'] == 'completed' else 3
            else:
                raise ValueError('Unsupported command')
    except ModelError as exc:
        result, code = {'error': 'model_error', 'detail': str(exc)}, 2
    except (ValueError, KeyError, FileNotFoundError, PermissionError) as exc:
        result, code = {'error': type(exc).__name__, 'detail': str(exc)}, 2
    except Exception as exc:
        result, code = {'error': type(exc).__name__, 'detail': 'Operation failed; inspect local configuration, device connection or controller lease.'}, 2
    payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
    print(payload)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding='utf-8')
    return code


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
