"""Preflight tests: environment blockers surface as warnings, never raise."""
from types import SimpleNamespace

from arkbridge import preflight, tasks


def _config(tmp_path):
    return SimpleNamespace(adb_path=tmp_path / 'adb.exe', serial='emulator-5554',
                           maa_install_dir=tmp_path / 'maa',
                           output_dir=tmp_path / 'runs')


def _ready_maa(tmp_path):
    maa = tmp_path / 'maa'
    (maa / 'Python' / 'asst').mkdir(parents=True, exist_ok=True)
    (maa / 'MaaCore.dll').touch()
    (maa / 'Python' / 'asst' / 'asst.py').touch()
    (tmp_path / 'runs').mkdir(exist_ok=True)
    return maa


def test_ok_when_everything_ready(tmp_path, monkeypatch):
    _ready_maa(tmp_path)
    config = _config(tmp_path)
    monkeypatch.setattr(preflight, 'adb_devices', lambda *_a, **_k: ['emulator-5554'])
    monkeypatch.setattr(preflight, 'maa_gui_running', lambda: False)
    result = preflight.check(config, tasks.TASKS['maa-fight'])
    assert result['ok'] is True
    assert result['warnings'] == []


def test_maa_gui_running_warns(tmp_path, monkeypatch):
    _ready_maa(tmp_path)
    monkeypatch.setattr(preflight, 'adb_devices', lambda *_a, **_k: ['emulator-5554'])
    monkeypatch.setattr(preflight, 'maa_gui_running', lambda: True)
    result = preflight.check(_config(tmp_path), tasks.TASKS['maa-fight'])
    assert result['ok'] is False
    assert any('MAA GUI' in w for w in result['warnings'])


def test_missing_device_info_warns(tmp_path, monkeypatch):
    monkeypatch.setattr(preflight, 'adb_devices', lambda *_a, **_k: [])
    monkeypatch.setattr(preflight, 'maa_gui_running', lambda: False)
    result = preflight.check(_config(tmp_path), tasks.TASKS['maa-inventory'])
    assert result['ok'] is False
    assert any('adb devices' in w for w in result['warnings'])


def test_plan_with_preflight_attaches_block(tmp_path, monkeypatch):
    from arkbridge import preflight as pf
    monkeypatch.setattr(pf, 'adb_devices', lambda *_a, **_k: ['emulator-5554'])
    monkeypatch.setattr(pf, 'maa_gui_running', lambda: True)
    result = tasks.plan('maa-inventory', {}, tmp_path, preflight=True)
    assert 'preflight' in result
    assert result['preflight']['ok'] is False


def test_plan_without_preflight_has_no_block(tmp_path):
    result = tasks.plan('doctor', {}, tmp_path)
    assert 'preflight' not in result


def test_run_aborts_when_preflight_blocked(tmp_path, monkeypatch):
    from arkbridge import preflight as pf
    monkeypatch.setattr(pf, 'check', lambda cfg, spec: {'ok': False,
                                                        'warnings': ['MAA GUI 正在运行'],
                                                        'details': {}})
    result = tasks.run('maa-inventory', {}, tmp_path, execute=True, preflight=True)
    assert result['state'] == 'aborted'
    assert result['preflight']['ok'] is False
    run_dir = tmp_path / result['run_id']
    assert (run_dir / 'preflight.json').is_file()


def test_run_proceeds_when_preflight_ok(tmp_path, monkeypatch):
    from arkbridge import preflight as pf

    monkeypatch.setattr(pf, 'check', lambda cfg, spec: {'ok': True, 'warnings': [], 'details': {}})
    monkeypatch.setattr(tasks, '_run_process', lambda *a, **k: (0, '{}', False))
    result = tasks.run('maa-inventory', {}, tmp_path, execute=True, preflight=True)
    # exit 0 without evidence is no longer success: it needs manual review
    assert result['state'] == 'needs_review'
    assert 'evidence' in result['hint']
    assert result['preflight']['ok'] is True


def test_resume_preflight_blocks_replay(tmp_path, monkeypatch):
    from arkbridge import preflight as pf
    result = tasks.run('doctor', {}, tmp_path, execute=False)
    run_dir = tmp_path / result['run_id']
    monkeypatch.setattr(pf, 'check', lambda cfg, spec: {'ok': False,
                                                        'warnings': ['控制器被占用'],
                                                        'details': {}})
    resumed = tasks.resume(run_dir, check_only=False, preflight=True)
    assert resumed['state'] == 'aborted'
    assert resumed['preflight']['ok'] is False
    assert resumed['executed'] is False


def test_unknown_gui_blocks_when_starting_maa(tmp_path, monkeypatch):
    _ready_maa(tmp_path)
    monkeypatch.setattr(preflight, 'adb_devices', lambda *_a, **_k: ['emulator-5554'])
    monkeypatch.setattr(preflight, 'maa_gui_running', lambda: None)
    result = preflight.check(_config(tmp_path), tasks.TASKS['maa-inventory'])
    assert result['ok'] is False
    assert any('无法确认' in w for w in result['warnings'])


def test_missing_wrapper_blocks(tmp_path, monkeypatch):
    maa = tmp_path / 'maa'
    maa.mkdir()
    (maa / 'MaaCore.dll').touch()
    monkeypatch.setattr(preflight, 'adb_devices', lambda *_a, **_k: ['emulator-5554'])
    monkeypatch.setattr(preflight, 'maa_gui_running', lambda: False)
    result = preflight.check(_config(tmp_path), tasks.TASKS['maa-inventory'])
    assert result['ok'] is False
    assert any('wrapper' in w for w in result['warnings'])


def test_controller_lock_blocks(tmp_path, monkeypatch):
    _ready_maa(tmp_path)
    (tmp_path / 'runs' / 'controller.lock').write_text('{}', encoding='utf-8')
    monkeypatch.setattr(preflight, 'adb_devices', lambda *_a, **_k: ['emulator-5554'])
    monkeypatch.setattr(preflight, 'maa_gui_running', lambda: False)
    result = preflight.check(_config(tmp_path), tasks.TASKS['maa-inventory'])
    assert result['ok'] is False
    assert any('controller.lock' in w for w in result['warnings'])


def test_host_lock_blocks(tmp_path, monkeypatch):
    _ready_maa(tmp_path)
    host = tmp_path / 'arknights-agent-bridge'
    host.mkdir()
    (host / 'controller.lock').write_text('{}', encoding='utf-8')
    monkeypatch.setattr(preflight, 'adb_devices', lambda *_a, **_k: ['emulator-5554'])
    monkeypatch.setattr(preflight, 'maa_gui_running', lambda: False)
    import tempfile
    monkeypatch.setattr(tempfile, 'gettempdir', lambda: str(tmp_path))
    result = preflight.check(_config(tmp_path), tasks.TASKS['maa-inventory'])
    assert result['ok'] is False
    assert any('controller.lock' in w for w in result['warnings'])


def test_parse_wm_size():
    from arkbridge.preflight import parse_wm_size

    assert parse_wm_size('Physical size: 1920x1080') == (1920, 1080)
    assert parse_wm_size('Override size: 1280x720\nPhysical size: 1920x1080') == (1280, 720)
    assert parse_wm_size('') is None
    assert parse_wm_size(None) is None


def test_check_warns_on_nonstandard_screen(monkeypatch):
    from arkbridge import preflight

    class Cfg:
        adb_path = 'adb'
        serial = 's'

    class Spec:
        requires_device = True
        starts_maa = False

    monkeypatch.setattr(preflight, 'adb_devices', lambda *a, **k: ['s'])
    monkeypatch.setattr(preflight, 'screen_size', lambda *a, **k: (1280, 720))
    monkeypatch.setattr(preflight, 'maa_gui_running', lambda: False)
    res = preflight.check(Cfg, Spec)
    assert any('1280x720' in w for w in res['warnings'])
    assert res['details']['screen'] == [1280, 720]
