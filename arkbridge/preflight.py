"""Preflight checks for task planning (cheap, read-only, no game input).

An agent should learn *before* execution that the environment is blocked:
MAA GUI holding the controller, emulator/ADB not connected, MAA folder missing.

Everything here is best-effort: failures return ``None``/warnings instead of
raising, and never touch the game.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

GUI_PROCESS_NAMES = ('MAA.exe', 'MAA')


def _tasklist(image_name: str) -> bool | None:
    try:
        proc = subprocess.run(['tasklist', '/FI', f'IMAGENAME eq {image_name}', '/FO', 'CSV', '/NH'],
                              capture_output=True, text=True, encoding='utf-8',
                              errors='replace', timeout=8)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return image_name.casefold() in (proc.stdout or '').casefold()


def maa_gui_running() -> bool | None:
    """True/False, or None when the process table cannot be read."""
    results = [_tasklist(name) for name in GUI_PROCESS_NAMES]
    if any(result is None for result in results):
        return None  # unknown must stay unknown: callers treat it as blocking
    return any(results)


def adb_devices(adb_path: Path | str, timeout: float = 5) -> list[str] | None:
    try:
        proc = subprocess.run([str(adb_path), 'devices'], capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    devices = []
    for line in (proc.stdout or '').splitlines():
        line = line.strip()
        if not line or line.startswith('List of devices') or line.startswith('*'):
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[1] == 'device':
            devices.append(parts[0])
    return devices


def parse_wm_size(output: str | None) -> tuple[int, int] | None:
    """Parse ``Physical size: 1920x1080`` (and Override size) output."""
    for key in ('Override size:', 'Physical size:'):
        for line in (output or '').splitlines():
            line = line.strip()
            if line.startswith(key):
                value = line.split(':', 1)[1].strip()
                try:
                    width, height = value.lower().split('x')
                    return int(width), int(height)
                except (ValueError, IndexError):
                    return None
    return None


def screen_size(adb_path, serial: str, timeout: float = 5) -> tuple[int, int] | None:
    try:
        proc = subprocess.run([str(adb_path), '-s', serial, 'shell', 'wm', 'size'],
                              capture_output=True, text=True, encoding='utf-8',
                              errors='replace', timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_wm_size(proc.stdout)


def check(config, spec) -> dict:
    """Return ``{ok, warnings, details}`` for one task spec and a config."""
    warnings: list[str] = []
    details: dict = {}

    if spec.requires_device:
        devices = adb_devices(config.adb_path)
        serial = getattr(config, 'serial', None)
        if devices and serial in devices:
            size = screen_size(config.adb_path, serial)
            details['screen'] = list(size) if size else None
            if size and size != (1920, 1080):
                warnings.append(
                    f'screen is {size[0]}x{size[1]}, templates are calibrated for 1920x1080')
        details['adb_devices'] = devices
        if devices is None:
            warnings.append('无法执行 adb devices（路径错误或超时）')
        elif not devices:
            warnings.append('没有已连接的模拟器/设备：先启动模拟器并确认 adb devices')
        elif config.serial not in devices:
            warnings.append(f'串口 {config.serial} 不在已连接列表中：{devices}')

    if spec.starts_maa:
        gui = maa_gui_running()
        details['maa_gui_running'] = gui
        if gui:
            warnings.append('MAA GUI 正在运行：会占用 ADB/控制器，执行前请退出 MAA')

    if spec.starts_maa:
        gui_unknown = details.get('maa_gui_running') is None
        if gui_unknown:
            warnings.append('无法确认 MAA GUI 状态（fail-closed）：先手动确认 MAA 已退出')

        maa_dir = Path(getattr(config, 'maa_install_dir', ''))
        wrapper = maa_dir / 'Python' / 'asst' / 'asst.py'
        details['maa_core_exists'] = (maa_dir / 'MaaCore.dll').is_file()
        details['maa_wrapper_exists'] = wrapper.is_file()
        if not details['maa_core_exists']:
            warnings.append(f'MaaCore.dll 不存在：检查 maa_install_dir = {maa_dir}')
        if not details['maa_wrapper_exists']:
            warnings.append(f'MaaCore Python wrapper 不存在：{wrapper}')

        output_dir = Path(getattr(config, 'output_dir', '') or '')
        local_lock = output_dir / 'controller.lock' if output_dir else None
        import tempfile
        host_lock = Path(tempfile.gettempdir()).resolve() / 'arknights-agent-bridge' / 'controller.lock'
        details['controller_locks'] = {
            'host': str(host_lock), 'local': str(local_lock) if local_lock else None,
            'host_exists': host_lock.is_file(),
            'local_exists': bool(local_lock and local_lock.is_file()),
        }
        if details['controller_locks']['host_exists'] or details['controller_locks']['local_exists']:
            warnings.append('controller.lock 存在（host 或 output_dir）：可能仍有 worker 持有控制器；'
                            '先运行 tasks recover 复核，不能自动删除')

    return {'ok': not warnings, 'warnings': warnings, 'details': details}
