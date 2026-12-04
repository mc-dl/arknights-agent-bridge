"""Task layer for agents: stable goals on top of the low-level CLI.

Each task is a named capability with:

* a *contract* (typed params, whether it touches the device, what evidence it
  leaves behind),
* a *plan* (the exact command argv, shown before execution),
* a *run* (durable directory under ``data/runs/<id>`` via :mod:`arkbridge.runs`).

Agents call ``plan`` first, then ``run`` with the same params. Nothing is
executed unless ``execute=True``; the default is a dry-run plan, mirroring the
rest of the toolchain.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import ledger as runlib

REPO_ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable


@dataclass(frozen=True)
class Param:
    name: str
    kind: str = 'str'          # str | int | bool
    required: bool = False
    default: object = None
    enum: tuple = ()
    help: str = ''

    def coerce(self, raw):
        if self.kind == 'json':
            value = json.loads(raw) if isinstance(raw, str) else raw
            if not isinstance(value, dict):
                raise ValueError(f'{self.name} must be a JSON object')
        elif self.kind == 'int':
            value = int(raw)
        elif self.kind == 'bool':
            value = raw if isinstance(raw, bool) else str(raw).lower() in ('1', 'true', 'yes', 'on')
        else:
            value = str(raw)
        if self.enum and value not in self.enum:
            raise ValueError(f'{self.name} must be one of {list(self.enum)}')
        return value

    def as_dict(self) -> dict:
        data = {'type': self.kind, 'required': self.required, 'help': self.help}
        if self.default is not None:
            data['default'] = self.default
        if self.enum:
            data['enum'] = list(self.enum)
        return data


@dataclass(frozen=True)
class TaskSpec:
    name: str
    title: str
    description: str
    params: tuple = ()
    requires_device: bool = False
    evidence: tuple = ()
    danger: str = 'read-only'   # read-only | device | maa
    starts_maa: bool = False
    consumes_sanity: object = False   # True | False | 'unknown'
    build: object = None

    def as_dict(self) -> dict:
        return {
            'name': self.name,
            'title': self.title,
            'description': self.description,
            'params': {p.name: p.as_dict() for p in self.params},
            'requires_device': self.requires_device,
            'evidence': list(self.evidence),
            'danger': self.danger,
            'starts_maa': self.starts_maa,
            'consumes_sanity': self.consumes_sanity,
        }


# --------------------------------------------------------------------------
# command builders (pure functions, easy to unit-test without a device)
# --------------------------------------------------------------------------

def _baseline(_params: dict) -> list[str]:
    return [PY, '-m', 'arkbridge']


def _effective_config(config_path: Path | None):
    """Resolve the config to use for planning/execution (explicit or repo default)."""
    from .config import Config
    default = REPO_ROOT / 'config.local.json'
    path = Path(config_path) if config_path else (default if default.is_file() else None)
    cfg = Config.load(path) if path else Config()
    return cfg, path


def _target_fingerprint(cfg) -> dict:
    return {
        'adb_path': str(cfg.adb_path),
        'serial': cfg.serial,
        'ldplayer_path': getattr(cfg, 'ldplayer_path', ''),
        'ldplayer_index': getattr(cfg, 'ldplayer_index', -1),
        'server': getattr(cfg, 'server', ''),
        'game_package': getattr(cfg, 'game_package', ''),
        'maa_install_dir': str(getattr(cfg, 'maa_install_dir', '')),
        'output_dir': str(getattr(cfg, 'output_dir', '')),
    }


def _with_config(argv: list[str], config_path: Path | None) -> list[str]:
    """Insert ``--config <path>`` before the arkbridge subcommand."""
    if not config_path:
        return argv
    return argv[:3] + ['--config', str(config_path)] + argv[3:]


def _terminate_tree(pid: int) -> None:
    """Best-effort kill of the spawned tree (Windows); never raises."""
    if os.name == 'nt':
        try:
            subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'],
                           capture_output=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            pass


def _run_process(argv: list[str], timeout: float, ledger) -> tuple[int | None, str, bool]:
    """Run the child with a deadline; on timeout stop the whole tree.

    Returns ``(returncode|None, log, timed_out)``. The controller lock is *not*
    deleted here: an unknown worker state stays fail-closed for manual review.
    """
    flags = 0x00000200 if os.name == 'nt' else 0  # CREATE_NEW_PROCESS_GROUP
    proc = subprocess.Popen(argv, cwd=str(REPO_ROOT), stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding='utf-8',
                            errors='replace', creationflags=flags)
    ledger.event('dispatch', pid=proc.pid, timeout=timeout)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _terminate_tree(proc.pid)
        try:
            out, err = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = proc.communicate()
        ledger.event('stop', pid=proc.pid, exit=proc.returncode, forced=True)
        log = (out or '') + (('\n[stderr]\n' + err) if err else '')
        return None, log, True
    log = (out or '') + (('\n[stderr]\n' + err) if err else '')
    ledger.event('exit', pid=proc.pid, exit=proc.returncode)
    return proc.returncode, log, False


def _pid_alive(pid: int) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == 'nt':
        try:
            out = subprocess.run(['tasklist', '/FI', f'PID eq {pid}', '/FO', 'CSV', '/NH'],
                                 capture_output=True, text=True, encoding='utf-8',
                                 errors='replace', timeout=8)
        except (OSError, subprocess.SubprocessError):
            return True  # unknown -> treat as alive (fail-closed)
        return str(pid) in (out.stdout or '')
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _lock_paths() -> dict:
    from .config import Config
    from .device import ControllerLease
    try:
        cfg = (Config.load(REPO_ROOT / 'config.local.json')
               if (REPO_ROOT / 'config.local.json').is_file() else Config())
    except Exception:  # noqa: BLE001
        cfg = None
    output_dir = getattr(cfg, 'output_dir', '') if cfg is not None else ''
    lease = ControllerLease(output_dir or REPO_ROOT / 'data' / 'runs')
    return {'host': lease.host_lock_path, 'local': lease.local_lock_path}


def _lock_diagnosis(meta: dict) -> dict:
    """Read-only local+host controller-lock diagnosis (never removes locks)."""
    paths = _lock_paths()
    records = {}
    for name, path in paths.items():
        if not path.is_file():
            records[name] = None
            continue
        try:
            records[name] = json.loads(path.read_text(encoding='utf-8-sig'))
        except (OSError, json.JSONDecodeError):
            records[name] = {'corrupt': True}
    if not any(records.values()):
        return {'status': 'none', 'paths': {k: str(v) for k, v in paths.items()}, 'reasons': []}

    reasons = []
    alive = False
    for name, record in records.items():
        if record is None:
            reasons.append(f'{name} lock missing while the other exists')
        elif record.get('corrupt'):
            reasons.append(f'{name} lock is corrupt')
        elif _pid_alive(record.get('pid', 0)):
            alive = True
            reasons.append(f'{name} lock owner pid {record.get("pid")} alive')
        else:
            reasons.append(f'{name} lock owner pid {record.get("pid")} not alive')
    if alive:
        status = 'active'
    elif any(record is None for record in records.values()):
        status = 'unknown_keep_locked'  # unpaired locks cannot be proven stale
    else:
        status = 'unknown_keep_locked'  # old schema lacks creation time -> conservative
    return {'status': status, 'paths': {k: str(v) for k, v in paths.items()}, 'reasons': reasons}


def _record_state(ledger, name: str, state: str, elapsed: float,
                  evidence: dict | None, note: str = '') -> None:
    """Best-effort write of the terminal result into the daily StateStore (0 LLM tokens)."""
    try:
        from .state import StateStore
        store = StateStore(REPO_ROOT / 'data' / 'state.db')
        status = 'complete' if state == 'succeeded' else 'blocked'
        payload = {
            'run_id': ledger.run_id,
            'state': state,
            'elapsed': elapsed,
            'chain_verified': (evidence or {}).get('chain_verified'),
            'completion_scope': ('business' if (evidence or {}).get('business_verified')
                                 else 'chain' if state == 'succeeded' else 'none'),
            'verification_scope': ((evidence or {}).get('settlement') or {}).get('scope', 'unknown'),
            'params': ledger.params,
        }
        try:
            store.update('CN', store.game_day(), name, status, payload, reset=True)
        except ValueError:
            # A completed task cannot be overwritten without an explicit reset.
            pass
        from . import memory
        scope = {}
        target = ledger.root / 'target.json'
        if target.is_file():
            try:
                fingerprint = json.loads(target.read_text(encoding='utf-8-sig')).get('fingerprint') or {}
                scope = {'serial': fingerprint.get('serial'), 'server': fingerprint.get('server')}
            except (OSError, json.JSONDecodeError):
                scope = {}
        memory.record_outcome(run_id=ledger.run_id, task=name, state=state,
                              elapsed=elapsed, params=ledger.params,
                              evidence=evidence, note=note, scope=scope)
        if name == 'maa-inventory' and state == 'succeeded':
            memory.record_inventory(run_id=ledger.run_id, evidence=evidence)
    except Exception:  # noqa: BLE001 - memory must never break execution
        pass


MAA_TASKS = ('maa-inventory', 'maa-awards', 'copilot-run', 'maa-fight',
             'maa-startup', 'maa-close', 'maa-recruit', 'maa-mall')


def _judge_execution(ledger, name: str, log: str, returncode: int):
    """Reduce process + MaaCore evidence to (run_state, evidence|None, note)."""
    note = f'exit={returncode}'
    if returncode != 0:
        hint = _blocker_hint(log)
        if hint:
            note += f'; hint: {hint}'
        return 'failed', None, note
    if name in MAA_TASKS:
        from .evidence import evidence_for_output
        evidence = evidence_for_output(log)
        if evidence is None:
            return 'needs_review', None, note + '; MaaCore evidence missing'
        note += f"; chain_verified={evidence.get('chain_verified')}"
        if name == 'maa-fight' and evidence.get('chain_verified'):
            from .verify import settle_from_run
            settle = settle_from_run(evidence.get('run_dir') or '')
            evidence['settlement'] = settle
            evidence['evidence_checks'] = evidence.get('evidence_checks') or {}
            evidence['evidence_checks']['settlement'] = settle
            battles = settle.get('settlements') or []
            times = (settle.get('battle') or {}).get('times')
            stage = (settle.get('battle') or {}).get('stage')
            bound = (stage == ledger.params.get('stage') and isinstance(times, int)
                     and times >= 1 and len(battles) == times
                     and not settle.get('failed_battles'))
            if settle.get('scope') == 'settlement_page' and settle.get('business_verified') and bound:
                evidence['business_verified'] = True
                note += f"; business_verified=true stars={settle.get('stars')} (settlement page)"
            else:
                # Stage page shows the historical best clear, not this run's result.
                evidence['stage_clear'] = settle
                if settle.get('scope') == 'settlement_page':
                    evidence['settlement'] = settle
                note += f"; settlement status={settle.get('status')}"
        ev_path = ledger.root / 'artifacts' / 'evidence.json'
        ev_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding='utf-8')
        ledger.add_output(ev_path, 'MaaCore evidence summary')
        drops = None
        if isinstance(log, dict):
            drops = log.get('drops')
        elif isinstance(log, str):
            try:
                drops = (json.loads(log) or {}).get('drops')
            except (ValueError, TypeError):
                drops = None
        if isinstance(drops, list) and drops:
            drops_path = ledger.root / 'artifacts' / 'drops.json'
            drops_path.write_text(json.dumps(drops, ensure_ascii=False, indent=1), encoding='utf-8')
            ledger.add_output(drops_path, 'per-run drops')
        if not evidence.get('chain_verified'):
            note += f"; reasons: {evidence.get('chain_verified_reasons')}"
            return 'failed', evidence, note
        return 'succeeded', evidence, note
    return 'succeeded', None, note


TASKS: dict[str, TaskSpec] = {}


def register(spec: TaskSpec) -> None:
    TASKS[spec.name] = spec


register(TaskSpec(
    name='doctor',
    title='环境自检',
    description='检查 ADB / 模拟器 / MAA / 模板素材是否就绪，不操作游戏。',
    evidence=('json 报告',),
    build=lambda p: _baseline(p) + ['doctor'],
))

register(TaskSpec(
    name='observe',
    title='抓取一次画面',
    description='截图 + 生成 observation（只读），供后续 tap-verified 引用。',
    requires_device=True,
    evidence=('observation_id', 'screenshot'),
    build=lambda p: _baseline(p) + ['observe'],
))

register(TaskSpec(
    name='identify-screen',
    title='识别当前页面',
    description='用模板给当前页面打分，返回页面名与置信度。',
    requires_device=True,
    evidence=('页面模板打分',),
    build=lambda p: _baseline(p) + ['identify-screen'],
))

register(TaskSpec(
    name='training-room',
    title='技能专精（训练室）',
    description='在训练室为指定干员开启技能专精：先校验材料，再执行固定 1920x1080 步骤，最后以“训练中”徽标核验。',
    params=(
        Param('operator', required=True, help='目标干员名（用于证据记录）'),
        Param('skill', kind='int', default=1, enum=(1, 2, 3),
              help='技能编号（1/2/3；1 已校准，2/3 坐标与材料表待真机校准）'),
        Param('materials', kind='json', default={}, help='当前材料库存（用于预检）'),
    ),
    requires_device=True, starts_maa=False, consumes_sanity=False, danger='device',
    evidence=('step screenshots', 'badge_score', 'materials'),
    build=lambda p: _baseline(p) + ['training-room'],
))

register(TaskSpec(
    name='farm-verified',
    title='单局循环刷取（逐局核验）',
    description='按 times=1 循环刷同一关，每局要求 business_verified，失败立即停止，避免多倍刷取无法逐局核验。',
    params=(
        Param('stage', required=False, default=None,
              help='关卡代号（如 OS-7）；省略时用 memory 的 preferred_event_stage'),
        Param('count', kind='int', default=1, help='循环局数 1..20'),
        Param('timeout', kind='int', default=600, help='单局 MAA 超时秒数'),
    ),
    requires_device=True, starts_maa=True, consumes_sanity=True, danger='maa',
    evidence=('逐局 run_id', '每局 business_verified', 'stopped_reason'),
    build=lambda p: _baseline(p) + ['farm-verified'],
))

register(TaskSpec(
    name='training-status',
    title='专精完成核验（只读）',
    description='导航到干员技能页并截图，用徽标+技能文本+干员头像三证据判断专精是否完成；不改变账号状态。',
    params=(Param('operator', required=True, help='目标干员名'),),
    requires_device=True, starts_maa=False, consumes_sanity=False, danger='device',
    evidence=('技能页截图', 'badge_score', 'skill_text_score', 'portrait_score'),
    build=lambda p: _baseline(p) + ['training-status'],
))

register(TaskSpec(
    name='maa-inventory',
    title='MAA 仓库识别',
    description='调用 MaaCore 识别仓库（会启动 MAA 任务，需 MAA 未占用）。',
    requires_device=True, danger='maa', starts_maa=True,
    evidence=('maa callbacks', 'json'),
    build=lambda p: _baseline(p) + ['maa-run', 'inventory', '--execute'],
))

register(TaskSpec(
    name='maa-awards',
    title='MAA 领取奖励',
    description='调用 MaaCore 领取任务奖励。',
    requires_device=True, danger='maa', starts_maa=True,
    evidence=('maa callbacks', 'json'),
    build=lambda p: _baseline(p) + ['maa-run', 'awards', '--execute'],
))

register(TaskSpec(
    name='daily-safe',
    title='零资源日常组合（daily-safe）',
    description='按顺序执行仅零资源子任务（startup → inventory），budget=0，失败即停；耗资源任务永不进入。',
    params=(),
    requires_device=True, starts_maa=True, consumes_sanity=False, danger='device',
    evidence=('macro 子 run 状态', '各子任务证据'),
    build=lambda p: _baseline(p) + ['macro', 'daily-safe'],
))

register(TaskSpec(
    name='maa-operbox',
    title='干员档案扫描（OperBox）',
    description='通过 MaaCore OperBox 读取当前账号干员列表，供 Copilot 配队参考；不消耗任何资源。',
    params=(),
    requires_device=True, starts_maa=True, consumes_sanity=False,
    evidence=('MaaCore OperBox 回调', '干员列表 JSON'),
    build=lambda p: _baseline(p) + ['maa-run', 'operbox', '--execute', '--timeout', '300'],
))

register(TaskSpec(
    name='maa-startup',
    title='MAA 启动游戏',
    description='调用 MaaCore StartUp 启动游戏并进入主界面。',
    requires_device=True, danger='maa', starts_maa=True,
    evidence=('maa callbacks', '启动截图'),
    build=lambda p: _baseline(p) + ['maa-run', 'startup', '--execute'],
))

register(TaskSpec(
    name='maa-close',
    title='MAA 关闭游戏',
    description='调用 MaaCore CloseDown 关闭游戏/模拟器。',
    requires_device=True, danger='maa', starts_maa=True,
    evidence=('maa callbacks',),
    build=lambda p: _baseline(p) + ['maa-run', 'close', '--execute'],
))

register(TaskSpec(
    name='maa-recruit',
    title='MAA 公开招募',
    description='按默认标签/次数执行公招（select=[4], confirm=[3,4], times=4）。',
    requires_device=True, danger='maa', starts_maa=True,
    evidence=('maa callbacks', '招募结果'),
    params=(Param('params', kind='json', default={}, help='覆盖 select/confirm/times/refresh/expedite'),),
    build=lambda p: _baseline(p) + ['maa-run', 'recruit', '--execute',
                                    '--params', json.dumps(p.get('params') or {})],
))

register(TaskSpec(
    name='maa-mall',
    title='MAA 信用商店',
    description='按默认白名单购买信用商店物品（招聘许可/龙门币）。',
    requires_device=True, danger='maa', starts_maa=True,
    evidence=('maa callbacks', '购买结果'),
    params=(Param('params', kind='json', default={}, help='覆盖 shopping/buy_first/blacklist'),),
    build=lambda p: _baseline(p) + ['maa-run', 'mall', '--execute',
                                    '--params', json.dumps(p.get('params') or {})],
))

register(TaskSpec(
    name='maa-fight',
    title='MAA 理智作战',
    description='按关卡名执行理智作战；medicine/stone/times 限制消耗，stage 必填。',
    params=(
        Param('stage', required=True, help='关卡代号或中文关名（MAA Fight stage）'),
        Param('medicine', kind='int', default=0, help='最多使用的理智药剂数量'),
        Param('stone', kind='int', default=0, help='最多使用的源石数量'),
        Param('times', kind='int', default=1, help='作战次数'),
        Param('timeout', kind='int', default=600, help='MAA 超时秒数'),
    ),
    requires_device=True, danger='maa', starts_maa=True, consumes_sanity=True,
    evidence=('maa callbacks', '结算截图'),
    build=lambda p: _baseline(p) + ['maa-run', 'fight', '--execute', '--params', json.dumps({
        'stage': p['stage'], 'medicine': p.get('medicine', 0),
        'stone': p.get('stone', 0), 'times': p.get('times', 1)}),
        '--timeout', str(p.get('timeout', 600))],
))

register(TaskSpec(
    name='copilot-run',
    title='运行 Copilot 作业',
    description='把 prts 作业 JSON 交给 MaaCore 自动战斗；游戏需停在关卡详情页。',
    params=(
        Param('file', required=True, help='作业 JSON 的绝对路径'),
        Param('timeout', kind='int', default=300, help='超时秒数'),
        Param('formation', kind='bool', default=True, help='是否自动编队'),
        Param('use_sanity_potion', kind='bool', default=True, help='是否允许使用理智药剂'),
        Param('support_unit', default='', help='指定助战干员名（可空）'),
        Param('may_borrow_oper', kind='bool', default=True, help='是否允许借用干员'),
    ),
    requires_device=True, danger='maa', starts_maa=True, consumes_sanity='unknown',
    evidence=('maa callbacks', '结算截图'),
    build=lambda p: _baseline(p) + ['maa-run', 'copilot', '--file', p['file'],
                                    '--execute', '--timeout', str(p.get('timeout', 300)),
                                    '--params', json.dumps({
                                        'formation': p.get('formation', True),
                                        'use_sanity_potion': p.get('use_sanity_potion', True),
                                        'support_unit': p.get('support_unit', ''),
                                        'may_borrow_oper': p.get('may_borrow_oper', True)})],
))

register(TaskSpec(
    name='craft-vol3',
    title='合成技巧概要·卷3',
    description='导航到加工站并连续合成 N 批卷3。',
    params=(Param('count', kind='int', default=1, help='批次数（1-99）'),),
    requires_device=True, starts_maa=False, danger='device',
    evidence=('加工前后截图', '材料差额与产物'),
    build=lambda p: _baseline(p) + ['craft-vol3', '--count', str(p.get('count', 1))],
))

register(TaskSpec(
    name='maa-evidence',
    title='MaaCore 运行证据',
    description='读取 MaaCore run 目录，输出结构化的 chain_completed / 错误 / 时间线证据。',
    params=(Param('run_dir', required=True, help='MaaCore run 目录（含 result.json）'),),
    evidence=('chain_completed', 'callback 错误', 'observations'),
    build=lambda p: _baseline(p) + ['evidence', p['run_dir']],
))

register(TaskSpec(
    name='daily-preview',
    title='日常 dry-run 预览',
    description='只读预览某个日常模块（活动签到 / 免费单抽 / 专精启动），不执行游戏输入。',
    params=(Param('module', required=True, enum=('activity-checkin', 'free-pull', 'mastery-start'),
                  help='日常模块'),),
    evidence=('pending 证据 json',),
    build=lambda p: _baseline(p) + ['daily', p['module']],
))


# --------------------------------------------------------------------------
# public API
# --------------------------------------------------------------------------

def list_tasks() -> list[dict]:
    return [spec.as_dict() for spec in TASKS.values()]


def describe(name: str) -> dict:
    if name not in TASKS:
        raise KeyError(f'unknown task: {name}')
    return TASKS[name].as_dict()


def normalize_params(spec: TaskSpec, raw: dict | None) -> dict:
    raw = dict(raw or {})
    unknown = set(raw) - {p.name for p in spec.params}
    if unknown:
        raise ValueError(f'unknown params for {spec.name}: {sorted(unknown)}')
    out = {}
    for param in spec.params:
        if param.name in raw:
            out[param.name] = param.coerce(raw[param.name])
        elif param.required:
            raise ValueError(f'missing required param: {param.name}')
        elif param.default is not None:
            out[param.name] = param.default
    return out


def plan(name: str, params: dict | None = None, runs_root: Path | None = None,
         *, dry_run: bool = True, create: bool = True,
         config_path: Path | None = None, preflight: bool = False) -> dict:
    spec = TASKS.get(name)
    if spec is None:
        raise KeyError(f'unknown task: {name}')
    if name == 'daily-safe':
        if params:
            raise ValueError('daily-safe accepts no params: the step list is a server-side allow-list')
        from . import macro
        return macro.run_daily_safe(execute=False,
                                    runs_root=Path(runs_root or REPO_ROOT / 'data' / 'runs'),
                                    config_path=config_path)
    clean = normalize_params(spec, params)
    if name == 'craft-vol3':
        count = clean.get('count', 1)
        if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= 99:
            raise ValueError('craft-vol3 count must be an integer in 1..99')
    cfg, cfg_path = _effective_config(config_path)
    if name == 'training-room':
        return _run_training(clean, cfg, cfg_path, runs_root, execute=False,
                             confirm=False)
    if name == 'farm-verified':
        return _run_farm(clean, cfg_path, runs_root, False, False)
    if name == 'training-status':
        return _run_training_status(clean, cfg, cfg_path, runs_root, False)
    argv = _with_config(spec.build(clean), cfg_path)
    steps = [f'python -m arkbridge ...  =>  {" ".join(argv)}']
    result = {
        'task': name,
        'params': clean,
        'requires_device': spec.requires_device,
        'danger': spec.danger,
        'dry_run': dry_run,
        'argv': argv,
        'steps': steps,
        'config_path': str(cfg_path) if cfg_path else None,
        'target': _target_fingerprint(cfg),
        'evidence': list(spec.evidence),
        'impact': {
            'touches_device': spec.requires_device,
            'starts_maa': spec.starts_maa,
            'consumes_sanity': spec.consumes_sanity,
            'requires_authorization': spec.danger != 'read-only',
        },
        'note': '先在游戏里把页面准备好；本命令不会在 dry_run 下执行任何输入。',
    }
    try:
        from . import memory as memory_mod
        split = memory_mod.recall_split(name, limit=3, scope=clean)
        if any(split.values()):
            result['memory'] = split
    except Exception:  # noqa: BLE001
        pass
    if preflight:
        from . import preflight as preflight_mod
        result['preflight'] = preflight_mod.check(cfg, spec)
    if runs_root is not None and create:
        run = runlib.new_run(name, clean, runs_root, dry_run=dry_run, steps=steps)
        (run.root / 'plan.json').write_text(json.dumps({
            'task': name, 'params': clean, 'argv': argv, 'steps': steps,
            'dry_run': dry_run, 'config_path': str(cfg_path) if cfg_path else None,
        }, ensure_ascii=False, indent=2), encoding='utf-8')
        if spec.requires_device:
            (run.root / 'target.json').write_text(json.dumps({
                'config_path': str(cfg_path) if cfg_path else None,
                'source': 'explicit' if cfg_path else 'default',
                'fingerprint': _target_fingerprint(cfg),
            }, ensure_ascii=False, indent=2), encoding='utf-8')
        run.set_state('planned')
        result['run_id'] = run.run_id
        result['run_dir'] = str(run.root)
    return result


def _run_training(clean: dict, cfg, cfg_path, runs_root, execute: bool,
                  confirm: bool) -> dict:
    """Drive training-room with material precheck and evidence."""
    from . import training
    materials = clean.get('materials') if isinstance(clean.get('materials'), dict) else {}
    if not materials:
        try:
            from .training import materials_from_inventory
            materials = materials_from_inventory() or {}
        except Exception:  # noqa: BLE001
            materials = {}
    runs_root = Path(runs_root or REPO_ROOT / 'data' / 'runs')
    ledger = runlib.new_run('training-room', clean, runs_root, dry_run=not execute,
                            steps=['training-room: precheck materials, drive UI, verify badge'])
    if not ledger.acquire():
        return {'task': 'training-room', 'dry_run': not execute,
                'run_id': ledger.run_id, 'run_dir': str(ledger.root),
                'state': 'needs_review', 'hint': 'run lock is held by another process'}
    skill = clean.get('skill', 1)
    pending = skill != 1
    if pending:
        # No calibrated material table for skill 2/3: never fake materials or tap.
        ledger.set_state('needs_review' if execute else 'planned')
        note = (f'skill {skill} pending real-device calibration; nothing was tapped'
                if execute else f'plan only; skill {skill} pending real-device calibration')
        ledger.write_summary(done=[], not_done=['calibration'] if execute else ['未执行（dry_run）'],
                             note=note)
        return {'task': 'training-room', 'dry_run': not execute, 'run_id': ledger.run_id,
                'run_dir': str(ledger.root), 'state': ledger.state, 'skill': skill,
                'materials': {}, 'materials_ok': False,
                'missing': ['material table pending real-device calibration'],
                'note': note}
    required = training.materials_for_skill(skill)
    ok, missing = training.check_materials(materials, skill=skill)
    if not execute:
        ledger.set_state('planned')
        ledger.write_summary(done=[], not_done=['未执行（dry_run）'], note='plan only')
        return {'task': 'training-room', 'dry_run': True, 'run_id': ledger.run_id,
                'run_dir': str(ledger.root), 'state': 'planned', 'skill': skill,
                'materials': required, 'materials_ok': ok, 'missing': missing,
                'steps': [s[0] for s in training.steps_for_skill(skill)],
                'note': 'dry_run：不执行任何输入'}
    if not confirm:
        raise ValueError('training-room drives the game; pass confirm_training=True '
                         '(CLI: --confirm-training) after user authorization')
    if not ok:
        ledger.set_state('needs_review')
        ledger.write_summary(done=[], not_done=['materials'], note='; '.join(missing))
        return {'task': 'training-room', 'dry_run': False, 'run_id': ledger.run_id,
                'run_dir': str(ledger.root), 'state': 'needs_review', 'skill': skill,
                'materials': required, 'materials_ok': False, 'missing': missing,
                'hint': 'materials insufficient; nothing was tapped'}
    ledger.set_state('running')
    started = time.time()
    try:
        result = training.run(cfg, ledger, clean, execute=True)
    except Exception as exc:  # noqa: BLE001
        ledger.set_state('needs_review')
        ledger.write_summary(done=[], not_done=['training-room'],
                             note=f'execution error: {type(exc).__name__}')
        return {'task': 'training-room', 'dry_run': False, 'run_id': ledger.run_id,
                'run_dir': str(ledger.root), 'state': 'needs_review',
                'hint': f'execution error: {type(exc).__name__}'}
    elapsed = round(time.time() - started, 2)
    state = 'succeeded' if result.get('status') == 'succeeded' else 'needs_review'
    ledger.write_summary(done=['training-room'] if state == 'succeeded' else [],
                         not_done=[] if state == 'succeeded' else ['training-room'],
                         note=f"badge_score={result.get('badge_score')} elapsed={elapsed}s")
    ledger.set_state(state)
    _record_state(ledger, 'training-room', state, elapsed,
                  {'chain_verified': state == 'succeeded'}, f"badge_score={result.get('badge_score')}")
    return {'task': 'training-room', 'dry_run': False, 'run_id': ledger.run_id,
            'run_dir': str(ledger.root), 'state': state, 'elapsed': elapsed,
            'materials': required, 'materials_ok': True, **result}


def _run_farm(clean: dict, config_path, runs_root, execute: bool,
              confirm_sanity: bool) -> dict:
    """Sequential times=1 farm with per-run verification."""
    from . import farm
    runs_root = Path(runs_root or REPO_ROOT / 'data' / 'runs')
    stage = clean.get('stage')
    if not stage:
        from . import memory
        stage = memory.load_profile().get('preferred_event_stage') or 'OS-7'
        clean = {**clean, 'stage': stage}
    count = clean.get('count', 1)
    ledger = runlib.new_run('farm-verified', clean, runs_root, dry_run=not execute,
                            steps=[f'farm-verified: {stage} x{count} (times=1 each)'])
    if not ledger.acquire():
        return {'task': 'farm-verified', 'state': 'needs_review', 'run_id': ledger.run_id,
                'hint': 'run lock is held by another process'}
    if not execute:
        ledger.set_state('planned')
        ledger.write_summary(done=[], not_done=['未执行（dry_run）'], note='plan only')
        return {'task': 'farm-verified', 'dry_run': True, 'state': 'planned',
                'run_id': ledger.run_id, 'params': clean,
                'note': 'dry_run：不执行任何输入'}
    if not confirm_sanity:
        raise ValueError('farm-verified may consume sanity; pass confirm_sanity=True '
                         '(CLI: --confirm-sanity) after user authorization')
    ledger.set_state('running')
    started = time.time()
    try:
        result = farm.run_farm(stage, count, execute=True, runs_root=runs_root,
                               confirm_sanity=True, timeout=clean.get('timeout', 600),
                               config_path=config_path)
    except Exception as exc:  # noqa: BLE001
        ledger.set_state('needs_review')
        ledger.write_summary(done=[], not_done=['farm-verified'],
                             note=f'execution error: {type(exc).__name__}')
        return {'task': 'farm-verified', 'state': 'needs_review', 'run_id': ledger.run_id,
                'hint': f'execution error: {type(exc).__name__}'}
    elapsed = round(time.time() - started, 2)
    ok = result['executed'] == result['count'] and not result['stopped_reason']
    state = 'succeeded' if ok else 'failed'
    ledger.set_state(state)
    ledger.write_summary(done=[f"run {row['index']}" for row in result['runs']],
                         not_done=[] if ok else [result['stopped_reason'] or 'incomplete'],
                         note=(f"{result['succeeded']}/{result['count']} verified; "
                               f"drops={json.dumps(result.get('drops_total') or {}, ensure_ascii=False)}"))
    _record_state(ledger, 'farm-verified', state, elapsed,
                  {'chain_verified': ok}, f"{result['succeeded']}/{result['count']} verified")
    return {'task': 'farm-verified', 'state': state, 'run_id': ledger.run_id,
            'elapsed': elapsed, **result}


def _run_training_status(clean: dict, cfg, cfg_path, runs_root, execute: bool) -> dict:
    """Read-only mastery completion check."""
    from . import training
    runs_root = Path(runs_root or REPO_ROOT / 'data' / 'runs')
    ledger = runlib.new_run('training-status', clean, runs_root, dry_run=not execute,
                            steps=['training-status: navigate + capture + judge'])
    if not ledger.acquire():
        return {'task': 'training-status', 'state': 'needs_review', 'run_id': ledger.run_id,
                'hint': 'run lock is held by another process'}
    try:
        result = training.status(cfg, ledger, clean, execute=execute)
        status = result.get('status')
        state = ('planned' if status == 'planned' else
                 'succeeded' if status in ('completed', 'in_progress') else 'needs_review')
        ledger.set_state(state)
        ledger.write_summary(done=['training-status'] if state == 'succeeded' else [],
                             not_done=[] if state == 'succeeded' else ['training-status'],
                             note=f"status={result.get('status')} "
                                  f"badge={result.get('badge_score')} text={result.get('skill_text_score')}")
        _record_state(ledger, 'training-status', state, 0.0,
                      {'chain_verified': state == 'succeeded'}, result.get('status', ''))
        return {'task': 'training-status', 'state': state, 'run_id': ledger.run_id, **result}
    finally:
        ledger.release()


def run(name: str, params: dict | None = None, runs_root: Path | None = None,
        *, execute: bool = False, timeout: float = 900,
        confirm_sanity: bool = False, preflight: bool = False,
        confirm_training: bool = False,
        config_path: Path | None = None) -> dict:
    spec = TASKS.get(name)
    if spec is None:
        raise KeyError(f'unknown task: {name}')
    if name == 'daily-safe':
        if params:
            raise ValueError('daily-safe accepts no params: the step list is a server-side allow-list')
        from . import macro
        return macro.run_daily_safe(execute=execute, timeout=timeout,
                                    runs_root=Path(runs_root or REPO_ROOT / 'data' / 'runs'),
                                    config_path=config_path, confirm=execute)
    clean = normalize_params(spec, params)
    if name == 'craft-vol3':
        count = clean.get('count', 1)
        if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= 99:
            raise ValueError('craft-vol3 count must be an integer in 1..99')
    cfg, cfg_path = _effective_config(config_path)
    if name == 'training-room':
        return _run_training(clean, cfg, cfg_path, runs_root, execute, confirm_training)
    if name == 'farm-verified':
        return _run_farm(clean, cfg_path, runs_root, execute, confirm_sanity)
    if name == 'training-status':
        return _run_training_status(clean, cfg, cfg_path, runs_root, execute)
    argv = _with_config(spec.build(clean), cfg_path)
    if execute and spec.consumes_sanity in (True, 'unknown') and not confirm_sanity:
        raise ValueError(
            f'{name} may consume sanity ({spec.consumes_sanity}); '
            'pass confirm_sanity=True (CLI: --confirm-sanity) after user authorization')
    runs_root = Path(runs_root or REPO_ROOT / 'data' / 'runs')
    steps = [f'run: {" ".join(argv)}']
    ledger = runlib.new_run(name, clean, runs_root, dry_run=not execute, steps=steps)
    if spec.requires_device:
        (ledger.root / 'target.json').write_text(json.dumps({
            'config_path': str(cfg_path) if cfg_path else None,
            'source': 'explicit' if cfg_path else 'default',
            'fingerprint': _target_fingerprint(cfg),
        }, ensure_ascii=False, indent=2), encoding='utf-8')

    if not ledger.acquire():
        ledger.set_state('needs_review')
        ledger.write_summary(done=[], not_done=['lock'],
                             note='another process holds this run lock')
        return {'task': name, 'params': clean, 'dry_run': not execute, 'argv': argv,
                'run_id': ledger.run_id, 'run_dir': str(ledger.root),
                'state': 'needs_review', 'hint': 'run lock is held by another process'}

    try:
        preflight_result = None
        if preflight:
            from . import preflight as preflight_mod
            preflight_result = preflight_mod.check(cfg, spec)
            pf_path = ledger.root / 'preflight.json'
            pf_path.write_text(json.dumps(preflight_result, ensure_ascii=False, indent=2), encoding='utf-8')
            ledger.add_output(pf_path, 'preflight result')
            ledger.event('preflight', ok=preflight_result['ok'], warnings=preflight_result['warnings'])
            if execute and not preflight_result['ok']:
                ledger.set_state('aborted')
                ledger.write_summary(done=[], not_done=['preflight'],
                                     note='; '.join(preflight_result['warnings']) or 'preflight blocked')
                return {'task': name, 'params': clean, 'dry_run': False, 'argv': argv,
                        'run_id': ledger.run_id, 'run_dir': str(ledger.root),
                        'state': 'aborted', 'preflight': preflight_result,
                        'hint': '; '.join(preflight_result['warnings'])}

        if not execute:
            ledger.set_state('planned')
            ledger.write_summary(done=[], not_done=['未执行（dry_run）'], note='plan only')
            return {'task': name, 'params': clean, 'dry_run': True, 'argv': argv,
                    'run_id': ledger.run_id, 'run_dir': str(ledger.root),
                    'state': 'planned', 'note': 'dry_run：不执行任何输入'}

        if spec.requires_device:
            try:
                from . import overlays
                if name == 'maa-fight':
                    readiness = overlays.ensure_ready(cfg, ledger.root)
                    if readiness.get('settlement_screens_dismissed'):
                        ledger.event('ready', **readiness)
                dismissed = overlays.dismiss(cfg, ledger.root)
                if dismissed.get('detected'):
                    ledger.event('overlay', **dismissed)
            except Exception:  # noqa: BLE001 - overlay handling must not block the task
                pass

        ledger.set_state('running')
        started = time.time()
        try:
            returncode, log, timed_out = _run_process(argv, timeout, ledger)
        except Exception as exc:  # noqa: BLE001
            ledger.set_state('needs_review')
            ledger.write_summary(done=[], not_done=[steps[0]],
                                 note=f'execution error: {type(exc).__name__}')
            return {'task': name, 'params': clean, 'dry_run': False, 'argv': argv,
                    'run_id': ledger.run_id, 'run_dir': str(ledger.root),
                    'state': 'needs_review', 'hint': f'execution error: {type(exc).__name__}'}
        if timed_out:
            timeout_log = ledger.root / 'artifacts' / 'stdout-timeout.log'
            timeout_log.parent.mkdir(parents=True, exist_ok=True)
            timeout_log.write_text(log, encoding='utf-8')
            ledger.add_output(timeout_log, 'timeout output')
            ledger.set_state('needs_review')
            _record_state(ledger, name, 'needs_review', 0.0, None, 'timeout')
            ledger.write_summary(done=[], not_done=[steps[0]],
                                 note=f'timeout after {timeout}s; child tree stopped; controller lock kept for review')
            out = {'task': name, 'params': clean, 'dry_run': False, 'argv': argv,
                   'run_id': ledger.run_id, 'run_dir': str(ledger.root),
                   'state': 'needs_review',
                   'hint': 'timed out; child tree stopped, verify controller lock and evidence manually'}
            if preflight_result is not None:
                out['preflight'] = preflight_result
            return out

        elapsed = round(time.time() - started, 2)
        log_path = ledger.root / 'artifacts' / 'stdout.log'
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(log, encoding='utf-8')
        ledger.add_output(log_path, 'combined stdout/stderr')
        state, evidence, note = _judge_execution(ledger, name, log, returncode)
        ledger.event('step', step=steps[0], ok=state == 'succeeded', exit=returncode,
                     elapsed=elapsed, state=state)
        ledger.set_state(state)
        ledger.write_summary(done=[steps[0]] if state == 'succeeded' else [],
                             not_done=[] if state == 'succeeded' else [steps[0]],
                             note=f'{note} elapsed={elapsed}s')
        _record_state(ledger, name, state, elapsed, evidence, note)
        out = {'task': name, 'params': clean, 'dry_run': False, 'argv': argv,
               'run_id': ledger.run_id, 'run_dir': str(ledger.root),
               'state': state, 'exit': returncode, 'elapsed': elapsed,
               'output_tail': log[-2000:]}
        hint = _blocker_hint(log) if state == 'failed' else (
            'outcome unknown; verify evidence before retrying' if state == 'needs_review' else None)
        if hint:
            out['hint'] = hint
        if preflight_result is not None:
            out['preflight'] = preflight_result
        if evidence is not None:
            out['evidence'] = evidence
            if isinstance(evidence, dict):
                out['business_verified'] = evidence.get('business_verified')
        return out
    finally:
        ledger.release()


BLOCKER_HINTS = {
    'blocked_gui_running': 'MAA GUI 正在运行：先退出 MAA 再重试（它会占用 ADB/控制器）。',
    'blocked_maa_gui': '检测到 MAA GUI 占用：关闭 MAA 后重试。',
    'blocked_controller_busy': '控制器锁被占用：等待或结束占用进程后重试。',
    'blocked_controller_lock': '控制器锁被占用：检查 data/runs/controller.lock。',
    'blocked_gui_check_failed': '无法确认 GUI 状态（fail-closed）：检查进程权限后重试。',
    'timed_out': '任务超时：查看 artifacts/stdout.log 与 callbacks.jsonl。',
    'worker_failed': 'MaaCore worker 失败：检查 MAA 安装路径与 MaaCore.dll。',
}


def _blocker_hint(text: str) -> str | None:
    for key, hint in BLOCKER_HINTS.items():
        if key in text:
            return hint
    return None


def show(run_dir: Path, events: int = 20) -> dict:
    """Full view of one run: meta, plan, summary, evidence and the event tail."""
    ledger = runlib.load_run(run_dir)
    meta = json.loads(ledger.meta_path.read_text(encoding='utf-8'))
    summary = json.loads(ledger.summary_path.read_text(encoding='utf-8')) if ledger.summary_path.is_file() else None
    plan = json.loads(ledger.plan_path.read_text(encoding='utf-8')) if ledger.plan_path.is_file() else None
    ev_path = ledger.root / 'artifacts' / 'evidence.json'
    evidence = json.loads(ev_path.read_text(encoding='utf-8')) if ev_path.is_file() else None
    try:
        drops = drops_summary(ledger.root).get('totals') or {}
    except Exception:  # noqa: BLE001
        drops = {}
    return {
        'meta': meta,
        'plan': plan,
        'summary': summary,
        'evidence': evidence,
        'drops': drops,
        'events': runlib.read_events(ledger, limit=events),
        'artifacts': sorted(p.name for p in ledger.artifacts_dir.glob('*')) if ledger.artifacts_dir.is_dir() else [],
    }


def resume(run_dir: Path, *, check_only: bool = True, timeout: float = 900,
           preflight: bool = False, config_path: Path | None = None,
           confirm_sanity: bool = False) -> dict:
    """Inspect a run; when ``check_only`` is False and it may continue, re-run it.

    Authorization, target binding and result judgement are identical to first
    execution. Terminal runs (including ``needs_review``) are never replayed.
    """
    ledger = runlib.load_run(run_dir)
    plan = runlib.resume_plan(ledger)
    if check_only or not plan['continue_remaining']:
        return plan | {'check_only': check_only, 'executed': False}

    spec = TASKS.get(ledger.task)
    if spec is None:
        raise KeyError(f'unknown task in run: {ledger.task}')
    if spec.consumes_sanity in (True, 'unknown') and not confirm_sanity:
        raise ValueError(
            f'{ledger.task} may consume sanity ({spec.consumes_sanity}); '
            'pass confirm_sanity=True (CLI: --confirm-sanity) after user authorization')

    cfg, cfg_path = _effective_config(config_path)
    argv = _with_config(spec.build(normalize_params(spec, ledger.params)), cfg_path)

    if not ledger.acquire():
        return plan | {'check_only': False, 'executed': False, 'state': ledger.state,
                       'hint': 'run lock is held by another process'}

    try:
        fresh = runlib.load_run(ledger.root)
        if fresh.state in runlib.TERMINAL:
            return plan | {'check_only': False, 'executed': False, 'state': fresh.state,
                           'hint': f'run became {fresh.state} before resume; not replayed'}

        target_path = ledger.root / 'target.json'
        if target_path.is_file():
            saved = json.loads(target_path.read_text(encoding='utf-8'))
            if saved.get('fingerprint') != _target_fingerprint(cfg):
                ledger.set_state('aborted')
                ledger.write_summary(done=[], not_done=['target-changed'],
                                     note='target device/config changed since planning; re-plan before resuming')
                return plan | {'check_only': False, 'executed': False, 'state': 'aborted',
                               'hint': 'target device/config changed; create a new plan'}
        elif spec.requires_device:
            ledger.set_state('aborted')
            ledger.write_summary(done=[], not_done=['target-missing'],
                                 note='device task has no target snapshot; re-plan before resuming')
            return plan | {'check_only': False, 'executed': False, 'state': 'aborted',
                           'hint': 'target.json missing for a device task; re-plan'}

        if preflight:
            from . import preflight as preflight_mod
            check = preflight_mod.check(cfg, spec)
            pf_path = ledger.root / 'preflight.json'
            pf_path.write_text(json.dumps(check, ensure_ascii=False, indent=2), encoding='utf-8')
            ledger.add_output(pf_path, 'preflight result')
            ledger.event('preflight', ok=check['ok'], warnings=check['warnings'])
            if not check['ok']:
                ledger.set_state('aborted')
                ledger.write_summary(done=[], not_done=['preflight'],
                                     note='; '.join(check['warnings']) or 'preflight blocked')
                return plan | {'check_only': False, 'executed': False, 'preflight': check,
                               'state': 'aborted', 'hint': '; '.join(check['warnings'])}

        ledger.dry_run = False
        if spec.requires_device:
            try:
                from . import overlays
                if name == 'maa-fight':
                    readiness = overlays.ensure_ready(cfg, ledger.root)
                    if readiness.get('settlement_screens_dismissed'):
                        ledger.event('ready', **readiness)
                dismissed = overlays.dismiss(cfg, ledger.root)
                if dismissed.get('detected'):
                    ledger.event('overlay', **dismissed)
            except Exception:  # noqa: BLE001 - overlay handling must not block the task
                pass

        ledger.set_state('running')
        started = time.time()
        try:
            returncode, log, timed_out = _run_process(argv, timeout, ledger)
        except Exception as exc:  # noqa: BLE001
            ledger.set_state('needs_review')
            ledger.write_summary(done=[], not_done=['resume'],
                                 note=f'resume execution error: {type(exc).__name__}')
            return plan | {'check_only': False, 'executed': False, 'state': 'needs_review',
                           'hint': f'resume execution error: {type(exc).__name__}'}
        if timed_out:
            timeout_log = ledger.root / 'artifacts' / 'resume-timeout.log'
            timeout_log.parent.mkdir(parents=True, exist_ok=True)
            timeout_log.write_text(log, encoding='utf-8')
            ledger.add_output(timeout_log, 'resume timeout output')
            ledger.set_state('needs_review')
            ledger.write_summary(done=[], not_done=['resume'],
                                 note='resume timed out; child tree stopped; verify lock and evidence')
            return plan | {'check_only': False, 'executed': False, 'state': 'needs_review',
                           'hint': 'resume timed out; verify controller lock and evidence'}

        elapsed = round(time.time() - started, 2)
        log_path = ledger.root / 'artifacts' / f'resume-{int(started)}.log'
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(log, encoding='utf-8')
        ledger.add_output(log_path, 'resume output')
        step = f'resume: {" ".join(argv)}'
        state, evidence, note = _judge_execution(ledger, ledger.task, log, returncode)
        ledger.event('step', step=step, ok=state == 'succeeded', exit=returncode,
                     elapsed=elapsed, state=state)
        ledger.set_state(state)
        ledger.write_summary(done=[step] if state == 'succeeded' else [],
                             not_done=[] if state == 'succeeded' else [step], note=note)
        _record_state(ledger, ledger.task, state, elapsed, evidence, note)
        out = plan | {'check_only': False, 'executed': True, 'state': state,
                      'exit': returncode, 'elapsed': elapsed,
                      'run_dir': str(ledger.root)}
        if evidence is not None:
            out['evidence'] = evidence
            if isinstance(evidence, dict):
                out['business_verified'] = evidence.get('business_verified')
        return out
    finally:
        ledger.release()


def finish(run_dir: Path, *, note: str = '', done: list | None = None,
           not_done: list | None = None) -> dict:
    ledger = runlib.load_run(run_dir)
    summary = runlib.finish(ledger, done=done or [], not_done=not_done or [], note=note)
    return summary


def drops_summary(run_dir: Path) -> dict:
    """Read-only per-run drops summary from artifacts/drops.json."""
    run = Path(run_dir)
    if not run.is_dir():
        raise FileNotFoundError(run)
    path = run / 'artifacts' / 'drops.json'
    if not path.is_file():
        return {'run_id': run.name, 'items': [], 'totals': {}, 'note': 'no drops.json'}
    try:
        items = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, json.JSONDecodeError):
        return {'run_id': run.name, 'items': [], 'totals': {}, 'note': 'unreadable drops.json'}
    totals: dict[str, int] = {}
    if isinstance(items, list):
        for item in items:
            name, qty = item.get('item'), item.get('quantity')
            if isinstance(name, str) and isinstance(qty, int):
                totals[name] = totals.get(name, 0) + qty
    return {'run_id': run.name, 'items': items if isinstance(items, list) else [],
            'totals': dict(sorted(totals.items(), key=lambda kv: -kv[1]))}


def verify_run(run_dir: Path) -> dict:
    """Business-check a finished run: locate the MaaCore run and count clear stars."""
    from .verify import settle_from_run
    ledger = runlib.load_run(run_dir)
    log_path = ledger.root / 'artifacts' / 'stdout.log'
    maa_dir = None
    if log_path.is_file():
        try:
            data = json.loads(log_path.read_text(encoding='utf-8-sig'))
            maa_dir = data.get('run_dir')
        except (OSError, json.JSONDecodeError):
            maa_dir = None
    if not maa_dir:
        return {'run_id': ledger.run_id, 'verifiable': False, 'reason': 'no MaaCore run reference'}
    settle = settle_from_run(maa_dir)
    return {'run_id': ledger.run_id, 'maa_run_dir': maa_dir,
            'observation_readable': settle.get('stars') is not None,
            'verification_scope': 'stage_best',
            'business_verified': False, **settle}


def recover(run_dir: Path) -> dict:
    """Read-only review aid for ``needs_review``/unknown runs.

    Separates facts (from ledger/evidence files), inferences (explicitly marked)
    and unknowns. Never executes, never modifies state, never clears locks.
    """
    ledger = runlib.load_run(run_dir)
    meta = json.loads(ledger.meta_path.read_text(encoding='utf-8-sig'))
    summary = (json.loads(ledger.summary_path.read_text(encoding='utf-8-sig'))
               if ledger.summary_path.is_file() else None)
    plan = (json.loads(ledger.plan_path.read_text(encoding='utf-8-sig'))
            if ledger.plan_path.is_file() else None)
    ev_path = ledger.root / 'artifacts' / 'evidence.json'
    evidence = (json.loads(ev_path.read_text(encoding='utf-8-sig'))
                if ev_path.is_file() else None)
    events = runlib.read_events(ledger, limit=50)

    state = meta.get('state')
    dry_run = bool(meta.get('dry_run'))
    dispatched = (not dry_run) and state in ('running', 'needs_review',
                                             'succeeded', 'failed', 'aborted')

    facts: list[str] = []
    inferences: list[str] = []
    unknowns: list[str] = []
    actions: list[str] = []

    facts.append(f'run state: {state}; dry_run={dry_run}; task={meta.get("task")}')
    if plan is not None:
        facts.append(f'plan argv recorded: {bool(plan.get("argv"))}')

    step_events = [event for event in events if event.get('kind') == 'step']
    dispatch_events = [event for event in events
                       if event.get('kind') == 'dispatch' and event.get('pid')]
    preflight_note = ledger.root / 'preflight.json'
    preflight_failed = False
    if preflight_note.is_file():
        try:
            preflight_failed = not bool(json.loads(preflight_note.read_text(encoding='utf-8-sig')).get('ok'))
        except (OSError, json.JSONDecodeError):
            preflight_failed = False

    if dry_run:
        command_dispatched: bool | None = False
        facts.append('dry_run ledger: no device input was dispatched')
    elif state == 'planned':
        command_dispatched = False
        facts.append('planned ledger: no execution event recorded')
    elif state == 'aborted' and preflight_failed:
        command_dispatched = False
        facts.append('aborted by preflight: the command was never dispatched')
    elif dispatch_events:
        command_dispatched = True
        facts.append(f'dispatch confirmed by event pid={dispatch_events[0].get("pid")}')
    elif step_events:
        command_dispatched = True
        facts.append(f'dispatch confirmed by {len(step_events)} step event(s)')
    else:
        command_dispatched = None
        unknowns.append('no step event: whether the command was dispatched is unknown')

    milestones = {
        'command_dispatched': command_dispatched,
        'worker_started': None,
        'chain_started': None,
    }

    if evidence:
        checks = evidence.get('evidence_checks') or {}
        facts.append(f'MaaCore callbacks: {checks.get("callbacks", 0)}'
                     f' (dropped={checks.get("callbacks_dropped", 0)},'
                     f' broken={checks.get("broken_lines", 0)})')
        chain = evidence.get('target_chain')
        if evidence.get('chain_started'):
            milestones['chain_started'] = True
            facts.append(f'target chain started: {chain}')
        if evidence.get('chain_verified'):
            facts.append('chain_verified=true (MaaCore chain completed; business result NOT asserted)')
        else:
            reasons = evidence.get('chain_verified_reasons') or []
            inferences.append('chain not verified: ' + ('; '.join(reasons) or 'unknown reason'))
        if checks.get('has_before_after'):
            facts.append('before/after screenshots are present')
        else:
            unknowns.append('before/after screenshots missing or unreadable')
    elif dispatched:
        unknowns.append('no evidence.json: whether MaaCore chain started is unknown')
        unknowns.append('worker_started: no worker PID/handshake recorded')

    if state == 'needs_review':
        actions.append('check the game screen / before-after screenshots before any retry')
        actions.append('check MaaCore worker and controller state; keep locks until confirmed')
        actions.append('record the outcome with `tasks finish --run <dir> --note ... --done/--not-done ...`')
    elif state == 'running':
        unknowns.append('run is still marked running; outcome unknown')
        actions.append('confirm the worker actually exited before resuming')
    elif state in ('planned',):
        actions.append('safe to resume with `tasks resume --run <dir> --execute` after target check')
    elif state in ('succeeded', 'failed'):
        actions.append('terminal state: do not replay; inspect evidence if a retry is needed')
    elif state == 'aborted':
        actions.append('preflight/target blocked: fix the blocker and create a new plan')

    return {
        'run_id': ledger.run_id,
        'task': meta.get('task'),
        'state': state,
        'dry_run': dry_run,
        'dispatched': dispatched,
        'milestones': milestones,
        'summary': summary,
        'evidence': evidence,
        'lock_diagnosis': _lock_diagnosis(meta),
        'evidence_refs': [str(path) for path in (
            ledger.summary_path,
            ledger.root / 'events.jsonl',
            ledger.root / 'plan.json',
            ledger.root / 'preflight.json',
            ledger.root / 'target.json',
            ledger.root / 'artifacts' / 'evidence.json',
        ) if path.is_file()],
        'event_count': len(events),
        'facts': facts,
        'inferences': inferences,
        'unknowns': unknowns,
        'suggested_actions': actions,
        'read_only': True,
        'note': 'read-only review; this command never executes, mutates state, or clears locks',
    }


def list_runs(runs_root: Path, limit: int = 20, *, task: str | None = None,
              state: str | None = None) -> list[dict]:
    return runlib.list_runs(runs_root, limit=limit, task=task, state=state)


if __name__ == '__main__':  # tiny smoke surface for `python -m arkbridge.tasks`
    print(json.dumps({'tasks': list_tasks()}, ensure_ascii=False, indent=2))

