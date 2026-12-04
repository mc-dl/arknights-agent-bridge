"""Opt-in MaaCore adapter. Import and preview do not load a native DLL."""
from __future__ import annotations

from copy import deepcopy
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid

from .device import ControllerLease, Device
from .runs import write_report

TASKS = {
    'inventory': ('Depot', {'enable': True}),
    'awards': ('Award', {'enable': True, 'award': True, 'mail': False,
                        'recruit': False, 'orundum': False, 'mining': False,
                        'specialaccess': False, 'signinevent': False}),
    # Copilot（抄作业）：filename 必须由调用方覆盖为具体作业 JSON 路径
    'copilot': ('Copilot', {'filename': '', 'formation': True, 'add_trust': True,
                            'ignore_requirements': True, 'use_sanity_potion': True,
                            'may_borrow_oper': True}),
    'operbox': ('OperBox', {}),
    'startup': ('StartUp', {'client_type': 'Official', 'start_game_enabled': False}),
    'close': ('CloseDown', {'client_type': 'Official'}),
    'operbox': ('OperBox', {}),
    'recruit': ('Recruit', {'select': [4], 'confirm': [3, 4], 'times': 4,
                            'refresh': True, 'expedite': False}),
    'mall': ('Mall', {'shopping': True, 'buy_first': ['招聘许可', '龙门币'],
                      'blacklist': ['碳', '家具']}),
    'fight': ('Fight', {'stage': '', 'medicine': 0, 'stone': 0, 'times': 1,
                        'series': 0, 'expedite': False}),
}
# Copilot 的 params 由调用方动态覆盖，只允许这些键
COPILOT_KEYS = frozenset({'filename', 'formation', 'add_trust', 'ignore_requirements',
                          'use_sanity_potion', 'support_unit', 'may_borrow_oper'})
# Fight 关卡名：允许 1-7 / OS-8 / act46side_s01 这类代号，拒绝路径与空格
FIGHT_STAGE = __import__('re').compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}')
# 每个模块允许调用方覆盖的参数键（copilot 另有 COPILOT_KEYS）
MODULE_KEYS = {
    'inventory': frozenset(),
    'awards': frozenset(),
    'startup': frozenset(),
    'close': frozenset(),
    'operbox': frozenset(),
    'recruit': frozenset({'select', 'confirm', 'times', 'refresh', 'expedite'}),
    'mall': frozenset({'shopping', 'buy_first', 'blacklist'}),
    'fight': frozenset({'stage', 'medicine', 'stone', 'times', 'series', 'expedite'}),
}
MAX_EVENTS = 2000
MAX_DETAIL_BYTES = 4096
TASK_EFFECTS = {
    'inventory': 'Recognize warehouse contents.',
    'awards': 'Claim daily/weekly mission rewards only.',
    'copilot': 'Run the selected battle script with the reported formation and resource settings.',
    'startup': 'Launch the game and reach the main screen (StartUp).',
    'close': 'Close the game/emulator (CloseDown).',
    'recruit': 'Run public recruitment with the configured tags/times.',
    'mall': 'Buy the configured credit-store items.',
    'fight': 'Fight a named stage (repeat with sanity/medicine/stone limits).',
    'operbox': 'Scan the operator box (OperBox) without spending resources.',
}
WORKER_ENV_KEYS = frozenset({'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','USERPROFILE',
                           'LOCALAPPDATA','APPDATA','PROGRAMDATA','COMSPEC','PATHEXT',
                           'HOMEDRIVE','HOMEPATH','PROGRAMFILES','PROGRAMFILES(X86)',
                           'PROGRAMW6432','SYSTEMDRIVE','PROCESSOR_ARCHITECTURE',
                           'NUMBER_OF_PROCESSORS','OS'})


def _process_pid(image_name):
    """Return the PID of the first running process with this image name (Windows only)."""
    if os.name != 'nt':
        return None
    try:
        result = subprocess.run(['tasklist', '/FI', f'IMAGENAME eq {image_name}',
                                 '/FO', 'CSV', '/NH'],
                                capture_output=True, timeout=10, check=True,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    for row in csv.reader(io.StringIO(result.stdout.decode('utf-8', 'replace'))):
        if len(row) >= 2 and row[0].casefold() == image_name.casefold():
            try:
                return int(row[1].strip('"'))
            except ValueError:
                continue
    return None


class WorkerExitUnknown(RuntimeError):
    """The child may retain device control; caller must retain controller locks."""
    def __init__(self, worker_pid, run_dir):
        self.worker_pid, self.run_dir = worker_pid, run_dir
        super().__init__('worker_exit_unconfirmed')


def classify_callbacks(events, task_type):
    """Message numbers come from the installed official Python/asst/utils.py."""
    completed = any(msg == 10002 and detail.get('taskchain') == task_type for msg, detail in events)
    error = any(msg in (0, 1) or (msg == 10000 and detail.get('taskchain') == task_type)
                for msg, detail in events)
    stopped = any(msg == 10004 and detail.get('taskchain') == task_type for msg, detail in events)
    return {'chain_completed': completed and not error and not stopped,
            'chain_error': error, 'chain_stopped': stopped,
            'business_verified': False}


class MaaRunner:
    def __init__(self, config):
        self.config = config

    def _gui_running(self):
        if os.name != 'nt':
            raise RuntimeError('Windows GUI ownership check unavailable')
        result = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq MAA.exe', '/FO', 'CSV', '/NH'],
                                capture_output=True, timeout=10, check=True,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        # Process name is ASCII regardless of localized tasklist headings/messages.
        return any(row and row[0].casefold() == 'maa.exe'
                   for row in csv.reader(io.StringIO(result.stdout.decode('utf-8', 'replace'))))

    def _worker_command(self):
        return [sys.executable, '-m', 'arkbridge.maa_runner', '--worker']

    def run(self, module, execute=False, timeout=120, params=None) -> dict:
        if module not in TASKS:
            raise ValueError(f'unsupported module; allowed: {sorted(TASKS)}')
        if type(execute) is not bool:
            raise ValueError('execute must be explicitly True or False')
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 2400:
            raise ValueError('timeout must be positive and at most 2400 seconds')
        task_type, base_params = TASKS[module]
        effective = deepcopy(base_params)
        if params:
            allowed_keys = COPILOT_KEYS if module == 'copilot' else MODULE_KEYS.get(module, frozenset())
            unknown = set(params) - allowed_keys
            if unknown:
                raise ValueError(f'unsupported {module} params: {sorted(unknown)}')
            effective.update(params)
        if module == 'fight':
            stage = str(effective.get('stage') or '').strip()
            if execute and not stage:
                raise ValueError('fight requires a non-empty stage before execution')
            if stage and not FIGHT_STAGE.fullmatch(stage):
                raise ValueError('fight stage must look like OS-8, 1-7 or a short code (<=64 chars)')
            medicine = effective.get('medicine', 0)
            stone = effective.get('stone', 0)
            times = effective.get('times', 1)
            for label, value in (('medicine', medicine), ('stone', stone), ('times', times)):
                if type(value) is not int or value < 0:
                    raise ValueError(f'fight {label} must be a non-negative integer')
        if module == 'copilot':
            filename = effective.get('filename') or ''
            if not filename or not Path(filename).is_file():
                raise ValueError('copilot requires --file pointing at an existing job JSON')
        params = effective
        lease = ControllerLease(self.config.output_dir)
        connection_extras = None
        if getattr(self.config, 'ldplayer_path', ''):
            connection_extras = {'name': 'LDPlayer',
                                 'extras': {'path': str(self.config.ldplayer_path),
                                            'index': int(self.config.ldplayer_index)}}
            emulator_pid = _process_pid('dnplayer.exe')
            if emulator_pid:
                connection_extras['extras']['pid'] = emulator_pid
        plan = {'schema_version': 1, 'module': module, 'task_type': task_type, 'params': deepcopy(params),
                'maa_install_dir': str(self.config.maa_install_dir),
                'adb_path': str(self.config.adb_path), 'address': self.config.serial,
                'connection_config': 'LDPlayer', 'touch_type': 'minitouch',
                'connection_extras': connection_extras,
                'timeout_seconds': timeout, 'executed': False,
                'chain_completed': False, 'business_verified': False,
                'status': 'preview', 'requires_gui_exit': True,
                'controller_lock': str(lease.local_lock_path),
                'host_controller_lock': str(lease.host_lock_path),
                'effect': TASK_EFFECTS[module],
                'limitations': ['Chain completion is not verified warehouse accuracy or proof all rewards were claimed.',
                                'Validate current-run callbacks and screenshots; prior live validation does not verify this run.']}
        if not execute:
            return plan
        try:
            if self._gui_running():
                return dict(plan, status='blocked_gui_running')
        except (OSError, RuntimeError, subprocess.SubprocessError):
            return dict(plan, status='blocked_gui_check_failed')
        required = [self.config.adb_path, self.config.maa_install_dir/'MaaCore.dll',
                    self.config.maa_install_dir/'Python/asst/asst.py']
        if not all(p.is_file() for p in required):
            return dict(plan, status='blocked_install_missing')
        try:
            with lease:
                # Recheck after lock acquisition to narrow the GUI ownership race.
                try:
                    if self._gui_running():
                        return dict(plan, status='blocked_gui_running')
                except (OSError, RuntimeError, subprocess.SubprocessError):
                    return dict(plan, status='blocked_gui_check_failed')
                try:
                    return self._execute(plan, timeout)
                except WorkerExitUnknown as exc:
                    lease.retain()
                    result = dict(plan, status='blocked_worker_exit_unknown', executed=True,
                                  chain_completed=False, business_verified=False,
                                  worker_pid=exc.worker_pid, run_dir=str(exc.run_dir),
                                  error_category='worker_exit_unconfirmed', controller_locks_retained=True)
                    return _save_result(exc.run_dir, result)
        except FileExistsError:
            return dict(plan, status='blocked_controller_busy')

    def _execute(self, plan, timeout):
        run_dir = self.config.output_dir / ('maa_' + uuid.uuid4().hex)
        run_dir.mkdir(parents=True)
        packet = dict(plan, user_dir=str(run_dir/'user'), callback_path=str(run_dir/'callbacks.jsonl'),
                      stop_file=str(run_dir/'stop.request'))
        device = Device(self.config.adb_path, self.config.serial, run_dir/'observations')
        observations, observation_errors = {}, {}
        def capture(label):
            try:
                observations[label] = device.capture()
            except Exception as exc:
                observation_errors[label] = {'category':type(exc).__name__}
        capture('before')
        (run_dir/'plan.json').write_text(json.dumps(packet, ensure_ascii=False, indent=2), encoding='utf-8')
        _save_result(run_dir, dict(plan, status='worker_launch_pending',
                                   observations=observations, observation_errors=observation_errors))
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        # A private cwd prevents native libraries resolving against an arbitrary caller cwd.
        # Add the known package root explicitly for `-m` worker startup.
        env = {key:value for key,value in os.environ.items() if key.upper() in WORKER_ENV_KEYS}
        env['PYTHONPATH'] = str(Path(__file__).resolve().parents[1])
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        try:
            proc = subprocess.Popen(self._worker_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, cwd=run_dir, env=env, creationflags=flags,
                                    text=True, encoding='utf-8', errors='replace', shell=False)
        except OSError as exc:
            capture('after')
            result = dict(plan, status='worker_launch_failed', error_category=type(exc).__name__,
                          observations=observations, observation_errors=observation_errors,run_dir=str(run_dir))
            return _save_result(run_dir, result)
        timed_out = False
        def exit_confirmed():
            try:
                return type(proc.poll()) is int
            except BaseException:
                return False
        try:
            stdout, stderr = proc.communicate(json.dumps(packet), timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                Path(packet['stop_file']).touch()
                try:
                    stdout, stderr = proc.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        stdout, stderr = proc.communicate(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill(); stdout, stderr = proc.communicate(timeout=3)
            except BaseException:
                if not exit_confirmed():
                    raise WorkerExitUnknown(proc.pid,run_dir) from None
                raise
        except BaseException:
            try:
                Path(packet['stop_file']).touch()
                try:
                    proc.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill();proc.communicate(timeout=3)
            except BaseException:
                if not exit_confirmed():
                    raise WorkerExitUnknown(proc.pid,run_dir) from None
            raise
        if not exit_confirmed():
            raise WorkerExitUnknown(proc.pid,run_dir) from None
        try:
            reply = json.loads(stdout)
            if not isinstance(reply, dict):
                raise ValueError('worker reply is not an object')
        except (json.JSONDecodeError, ValueError):
            reply = {'status': 'worker_protocol_error', 'chain_completed': False}
        result = dict(plan, **{k: v for k, v in reply.items() if k in (
            'status', 'chain_completed', 'chain_error', 'chain_stopped', 'stop_called',
            'task_id', 'core_version', 'callbacks_saved', 'callbacks_dropped',
            'settlement_frames', 'drops')})
        if 'error' in reply or 'error_category' in reply:
            # Do not expose untrusted native exception strings to the model or result log.
            result['error_category'] = 'native_worker_error'
        result.update(executed=True, business_verified=False, run_dir=str(run_dir), worker_exit_code=proc.returncode)
        if timed_out:
            result.update(status='timed_out', chain_completed=False)
        elif proc.returncode != 0:
            result.update(status='worker_failed', chain_completed=False)
        # Bounded diagnostic output, without dumping environment/configuration secrets.
        result['stderr_present'] = bool(stderr)
        result['stderr_sha256'] = hashlib.sha256(stderr.encode('utf-8')).hexdigest() if stderr else None
        capture('after')
        result.update(observations=observations, observation_errors=observation_errors)
        return _save_result(run_dir, result)


def _save_result(run_dir, result):
    path = run_dir / 'result.json'
    result = dict(result, run_id=run_dir.name, run_dir=str(run_dir), record_path=str(path))
    write_report(path, result)
    return result


def extract_drops(details, drops: list[dict]) -> list[dict]:
    """Append MAA StageDrops entries to ``drops`` (bounded, validated)."""
    if not isinstance(details, dict) or not isinstance(details.get('drops'), list):
        return drops
    for drop in details['drops']:
        if len(drops) >= 200:
            break
        if not isinstance(drop, dict):
            continue
        name = drop.get('itemName'); qty = drop.get('quantity')
        if isinstance(name, str) and isinstance(qty, int):
            drops.append({'item': name, 'itemId': drop.get('itemId'),
                          'quantity': qty, 'type': drop.get('dropType')})
    return drops


def _worker_main(packet):
    """Native binding exists only in this child process; never called by preview."""
    module = packet.get('module')
    allowed = module in TASKS
    if allowed and module == 'copilot':
        allowed = (packet.get('task_type') == TASKS['copilot'][0]
                   and set(packet.get('params') or {}) <= COPILOT_KEYS)
    elif allowed:
        allowed = (packet.get('task_type') == TASKS[module][0]
                   and set(packet.get('params') or {}) <= set(TASKS[module][1]) | MODULE_KEYS.get(module, frozenset()))
    if not allowed:
        raise ValueError('worker task packet is not an exact allowlisted plan')
    install = Path(packet['maa_install_dir'])
    user = Path(packet['user_dir']); user.mkdir(parents=True, exist_ok=True)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(install/'Python'))
    from asst.asst import Asst
    from asst.utils import InstanceOptionType
    events = []; count = 0; dropped = 0; state_lock = threading.Lock()
    run_dir = Path(packet['callback_path']).parent
    drops: list[dict] = []
    settlement_frames: list[str] = []
    settlement_lock = threading.Lock()
    settlement_counter = {'battle': 0, 'last_at': 0.0}

    def _capture_settlement(battle_index: int):
        """Capture a few frames around EndOfAction from the lease holder process."""
        import subprocess as sp
        obs = run_dir / 'observations'
        obs.mkdir(parents=True, exist_ok=True)
        for index in range(3):
            try:
                done = sp.run([packet['adb_path'], '-s', packet['address'],
                               'exec-out', 'screencap', '-p'],
                              capture_output=True, timeout=15)
                if done.stdout:
                    frame = obs / f'settlement_b{battle_index}_{int(time.time() * 1000)}_{index}.png'
                    frame.write_bytes(done.stdout)
                    with settlement_lock:
                        settlement_frames.append(str(frame))
            except Exception:
                pass
            time.sleep(0.3)

    callback_file = Path(packet['callback_path']).open('x', encoding='utf-8')
    @Asst.CallBackType
    def callback(msg, details, _arg):
        nonlocal count, dropped
        try:
            decoded = json.loads(details.decode('utf-8')) if details else {}
            if not isinstance(decoded, dict):
                decoded = {}
            summary = {'taskchain': decoded.get('taskchain')}
            details = decoded.get('details') if isinstance(decoded.get('details'), dict) else {}
            extract_drops(details, drops)
            if module == 'fight':
                task_name = details.get('task') or decoded.get('task')
                if task_name and 'EndOfAction' in str(task_name):
                    now = time.time()
                    with settlement_lock:
                        # MAA emits several EndOfAction callbacks per battle; debounce.
                        if now - settlement_counter['last_at'] < 15:
                            battle_index = None
                        else:
                            settlement_counter['last_at'] = now
                            settlement_counter['battle'] += 1
                            battle_index = settlement_counter['battle']
                    if battle_index is not None:
                        threading.Thread(target=_capture_settlement,
                                         args=(battle_index,), daemon=True).start()
            with state_lock:
                # Completion state is bounded separately; log saturation must not
                # cause a false completion or discard a later error.
                if msg in (0, 1, 10000, 10002, 10004):
                    if len(events) < 100:
                        events.append((msg, summary))
                    else:
                        events.append((0, {})); events[:] = events[-2:]
                if count >= MAX_EVENTS:
                    dropped += 1; return
                raw = json.dumps(decoded, ensure_ascii=False)
                details = decoded.get('details') if isinstance(decoded.get('details'), dict) else {}
                record = {'at': time.time(), 'message': int(msg), 'taskchain': decoded.get('taskchain'),
                          'task': details.get('task') or decoded.get('task'),
                          'subtask': details.get('subtask') or decoded.get('subtask'),
                          'details_json_excerpt': raw[:MAX_DETAIL_BYTES],
                          'details_truncated': len(raw)>MAX_DETAIL_BYTES}
                callback_file.write(json.dumps(record, ensure_ascii=False)+'\n');callback_file.flush();count += 1
        except Exception:
            # C callbacks must not raise across the ctypes boundary.
            with state_lock:
                events.append((0, {}))
    asst = None; stop_called = False
    result = {'status': 'worker_failed', 'chain_completed': False, 'business_verified': False}
    try:
        if not Asst.load(install, user_dir=user):
            raise RuntimeError('MaaCore resource load failed')
        extras = packet.get('connection_extras')
        if extras:
            Asst.set_connection_extras(extras['name'], extras['extras'])
        asst = Asst(callback=callback)
        result['core_version'] = asst.get_version()
        if not asst.set_instance_option(InstanceOptionType.touch_type, packet['touch_type']):
            raise RuntimeError('MaaCore touch option rejected')
        # Match MAA GUI default (DeployWithPause=false): pausing during deployment
        # can leave the battle frozen if an action does not complete.
        asst.set_instance_option(InstanceOptionType.deployment_with_pause, '0')
        if Path(packet['stop_file']).exists():
            return dict(result, status='stopped_before_connect')
        if not asst.connect(packet['adb_path'], packet['address'], packet['connection_config']):
            raise RuntimeError('MaaCore connection failed')
        if Path(packet['stop_file']).exists():
            return dict(result, status='stopped_before_task')
        result['task_id'] = asst.append_task(packet['task_type'], packet['params'])
        if result['task_id'] <= 0 or not asst.start():
            raise RuntimeError('MaaCore task append/start rejected')
        deadline = time.monotonic() + packet['timeout_seconds']
        while asst.running():
            if Path(packet['stop_file']).exists() or time.monotonic() >= deadline:
                asst.stop(); stop_called = True
                result['status'] = 'stopped'
                break
            time.sleep(.1)
        with state_lock:
            result.update(classify_callbacks(events, packet['task_type']))
        if not stop_called:
            result['status'] = 'chain_completed' if result['chain_completed'] else 'unverified_or_failed'
    except Exception as exc:
        result.update(error_category=type(exc).__name__,chain_completed=False)
    finally:
        if asst is not None:
            try:
                asst.stop();stop_called = True
            except Exception:
                pass
            # Official wrapper __del__ destroys the native instance. Child process
            # exit also isolates/unloads the DLL and any native resource state.
            del asst
        callback_file.close()
    result.update(stop_called=stop_called, callbacks_saved=count, callbacks_dropped=dropped,
                  settlement_frames=settlement_frames, drops=drops)
    return result


if __name__ == '__main__':
    if sys.argv[1:] != ['--worker']:
        raise SystemExit('Use MaaRunner.run(); worker entrypoint is internal')
    try:
        reply = _worker_main(json.load(sys.stdin))
    except Exception as exc:
        reply = {'status':'worker_failed','chain_completed':False,'business_verified':False,
                 'error_category':type(exc).__name__}
    print(json.dumps(reply, ensure_ascii=False), flush=True)
