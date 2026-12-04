"""One Windows entry for the four local Arknights projects.

DEPRECATED (2026-11-30): this module overlaps with the task layer
(``arkbridge/tasks.py`` + ``python -m arkbridge mcp``). It is kept for
compatibility for one release; new integrations must use the task/MCP entry.
"""
import argparse
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

from .bridge import Bridge
from .config import Config
from .device import ControllerLease
from .doctor import doctor
from .maa_runner import MaaRunner


def run_process(argv, *, timeout=60, env=None, input=None):
    result = subprocess.run(list(map(str, argv)), capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=timeout,
                            env=env, input=input,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError(f'Child exited {result.returncode}: {result.stderr[-3000:]} {result.stdout[-1000:]}')
    return result.stdout


def scan(config, image):
    image = Path(image).resolve(strict=True)
    runtime = config.maa_project_root / 'skill/runtime'
    sys.path.insert(0, str(runtime))
    ocr = importlib.import_module('local_ocr_v6_small_v1')
    worker = ocr.Worker(runtime)
    try:
        result = worker.request('scan', path=str(image), use_det=True, use_cls=False)
        return dict(model=worker.config['model'], image=str(image), **result)
    finally:
        worker.close()


def mastery_info(config):
    env = dict(os.environ, AK_ADB=str(config.adb_path), AK_DEVICE=config.serial,
               AK_SHOTS=str(config.output_dir / 'mastery_shots'))
    text = run_process(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                        '-File', config.mastery_project_root / 'scripts/ak.ps1', 'info'], env=env)
    if '1920x1080' not in text or config.game_package not in text:
        raise RuntimeError('Mastery diagnostics did not confirm expected size/game focus: ' + text)
    return dict(script=str(config.mastery_project_root / 'scripts/ak.ps1'), diagnostics=text,
                game_input_executed=False)


def core_probe(config):
    runner = MaaRunner(config)
    if runner._gui_running():
        raise RuntimeError('MAA GUI exists; native probe refused')
    with ControllerLease(config.output_dir):
        output = config.output_dir / ('core_probe_' + uuid.uuid4().hex)
        packet = dict(install=str(config.maa_install_dir), output=str(output),
                      adb=str(config.adb_path), serial=config.serial,
                      runtime=str(config.maa_project_root / 'skill/runtime'))
        return json.loads(run_process([sys.executable, '-m', 'arkbridge.core_probe'],
                                      timeout=90, input=json.dumps(packet)))


def smoke(config, *, native=False, image=None):
    if image is not None:
        image = Path(image).resolve(strict=True)
    report = dict(started_at=time.time(), game_input_executed=False, steps={})
    bridge = Bridge(config)
    def step(name, operation):
        try:
            report['steps'][name] = dict(ok=True, result=operation())
        except Exception as exc:
            report['steps'][name] = dict(ok=False, error=type(exc).__name__, detail=str(exc))
    def environment():
        value = doctor(config)
        if not all(row['exists'] for row in value['paths'].values()) or value['rag'].get('error'):
            raise RuntimeError('Required project paths or RAG index missing')
        return value
    step('environment', environment)
    step('mastery', lambda: mastery_info(config))
    step('knowledge', lambda: bridge.call('search_knowledge', {'query': '技能专精 训练室', 'limit': 2}))
    def lookup():
        return {'name': bridge.knowledge.lookup('character_table', 'char_136_hsguma')['name'],
                'plan': bridge.knowledge.plan_mastery('char_136_hsguma', 3, 3, 0, {}, {})}
    step('exact_tables_and_mastery_plan', lookup)
    def observation():
        if image is None:
            return bridge.call('observe_game', {})
        from PIL import Image
        with Image.open(image) as source:
            width, height = source.size
            source.verify()
        return dict(image=str(image), width=width, height=height, fresh=False,
                    scope='saved image replay; not current account state')
    step('observation', observation)
    if report['steps']['observation']['ok']:
        observation = report['steps']['observation']['result']
        if (observation['width'], observation['height']) != (1920, 1080):
            report['steps']['ocr'] = dict(ok=False, error='unsupported_resolution')
        else:
            def recognize():
                value = scan(config, observation['image'])
                if not value['rows']:
                    raise RuntimeError('No text recognized in smoke image')
                return value
            step('ocr', recognize)
    else:
        report['steps']['ocr'] = dict(ok=False, error='capture_failed')
    step('maa_inventory_plan', lambda: MaaRunner(config).run('inventory'))
    if native:
        step('maacore_live_connection', lambda: core_probe(config))
    report['ok'] = all(value['ok'] for value in report['steps'].values())
    report['finished_at'] = time.time()
    report['limitations'] = [
        'Full legacy V146 daily lifecycle still requires a BlueStacks port and local contracts/resources.',
        'Mastery/crafting execution needs a specific operator, skill, target and current material verification.',
        'OCR text and historical knowledge are evidence candidates, not automatic business completion.',
    ]
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=Path(__file__).resolve().parents[1] / 'config.local.json')
    parser.add_argument('--output', type=Path)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('doctor')
    check = commands.add_parser('smoke', help='Run all four projects without game input')
    check.add_argument('--native', action='store_true', help='Also connect MaaCore and request a screenshot')
    check.add_argument('--image', type=Path, help='Replay a saved screenshot instead of acquiring the device lease')
    ocr = commands.add_parser('ocr')
    ocr.add_argument('--image', type=Path, required=True)
    commands.add_parser('core-probe')
    commands.add_parser('mastery-info')
    commands.add_parser('dataset-validate')
    inventory = commands.add_parser('inventory-export', help='Export recognized counts from a sealed successful MaaRunner run')
    inventory.add_argument('--run-dir', type=Path, required=True)
    maa = commands.add_parser('maa')
    maa.add_argument('module', choices=['inventory', 'awards'])
    maa.add_argument('--execute', action='store_true')
    maa.add_argument('--timeout', type=float, default=180)
    workflow = commands.add_parser('workflow', help='Compose four-project checks and bounded MAA tasks; preview by default')
    workflow.add_argument('--modules', nargs='+', choices=['inventory', 'awards'], default=['inventory', 'awards'])
    workflow.add_argument('--execute', action='store_true')
    workflow.add_argument('--timeout', type=float, default=180)
    bridge = commands.add_parser('bridge', help='Forward existing arkbridge commands')
    bridge.add_argument('arguments', nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    try:
        config = Config.load(args.config)
        if args.command == 'bridge':
            from .__main__ import main as bridge_main
            return bridge_main(['--config', str(args.config), *args.arguments])
        if args.command == 'doctor':
            result = doctor(config)
        elif args.command == 'smoke':
            result = smoke(config, native=args.native, image=args.image)
        elif args.command == 'ocr':
            result = scan(config, args.image)
        elif args.command == 'core-probe':
            result = core_probe(config)
        elif args.command == 'mastery-info':
            result = mastery_info(config)
        elif args.command == 'dataset-validate':
            result = dict(report=run_process([sys.executable, config.dataset_root / 'scripts/validate.py'], timeout=180))
        elif args.command == 'inventory-export':
            from .inventory import export_inventory
            result = export_inventory(args.run_dir)
        elif args.command == 'maa':
            result = MaaRunner(config).run(args.module, execute=args.execute, timeout=args.timeout)
        elif args.command == 'workflow':
            from .workflow import run_workflow
            result = run_workflow(config, modules=args.modules, execute=args.execute, timeout=args.timeout)
        code = 0
        if result.get('ok') is False or (args.command == 'maa' and args.execute and result['status'] != 'chain_completed'):
            code = 3
        if args.command == 'workflow' and result['status'] not in ('preview', 'chains_completed_needs_review'):
            code = 3
    except Exception as exc:
        result, code = dict(error=type(exc).__name__, detail=str(exc)), 2
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.command == 'workflow' and 'status' in result and args.execute:
        print(json.dumps({key: result.get(key) for key in ('run_id', 'status', 'executed', 'business_verified', 'report_path', 'error', 'detail')},
                         ensure_ascii=False, indent=2))
    elif args.command == 'smoke' and 'steps' in result:
        print(json.dumps(dict(ok=result.get('ok'), steps={name: value['ok'] for name, value in result.get('steps', {}).items()},
                              errors={name: value for name, value in result.get('steps', {}).items() if not value['ok']}),
                         ensure_ascii=False, indent=2))
    else:
        print(payload)
    target = args.output
    if args.command == 'smoke' and target is None and 'config' in locals():
        target = config.output_dir / 'integration-latest.json'
    if target:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(payload, encoding='utf-8')
    return code


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
