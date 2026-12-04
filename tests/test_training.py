"""training-room task unit tests (no device)."""
from types import SimpleNamespace

import pytest

from arkbridge import device as device_mod
from arkbridge import tasks, training


def test_check_materials_ok():
    ok, missing = training.check_materials({'重相位对映体': 6, '技巧概要·卷3': 15, '双极纳米片': 1})
    assert ok is True and missing == []


def test_check_materials_missing():
    ok, missing = training.check_materials({'重相位对映体': 1})
    assert ok is False
    assert any('重相位对映体' in m for m in missing)


def test_check_materials_unknown():
    ok, missing = training.check_materials(None)
    assert ok is False and len(missing) == len(training.MASTERY1)


def test_pending_skills_have_no_fake_materials():
    assert training.SKILL_MATERIALS == {1: training.MASTERY1}
    for skill in (2, 3):
        with pytest.raises(ValueError):
            training.materials_for_skill(skill)


@pytest.mark.parametrize('bad_skill', [0, 4, True, '1'])
def test_check_materials_rejects_invalid_skill(bad_skill):
    with pytest.raises(ValueError):
        training.materials_for_skill(bad_skill)


def test_steps_exist_for_all_skills():
    for skill in (1, 2, 3):
        assert training.steps_for_skill(skill)
    assert training.STEPS == training.SKILL_STEPS[1]


def test_run_skill1_taps_and_verifies(tmp_path, monkeypatch):
    class FakeLease:
        def __init__(self, _output_dir):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    taps = []
    captures = {'n': 0}

    class FakeDevice:
        def __init__(self, _adb, _serial, _out):
            pass

        def capture(self):
            captures['n'] += 1
            return {'image': 'final' if captures['n'] > 1 else 'first'}

        def tap(self, x, y):
            taps.append((x, y))

    monkeypatch.setattr(device_mod, 'ControllerLease', FakeLease)
    monkeypatch.setattr(device_mod, 'Device', FakeDevice)
    monkeypatch.setattr(training.time, 'sleep', lambda _s: None)
    monkeypatch.setattr(training, '_valid_screen', lambda _p: True)
    monkeypatch.setattr(training, 'badge_score',
                        lambda p: 0.95 if 'final' in str(p) else 0.1)
    monkeypatch.setattr(training, 'skill_text_score', lambda _p: 0.9)
    monkeypatch.setattr(training, 'portrait_score', lambda _p: 0.95)

    cfg = SimpleNamespace(output_dir=tmp_path, adb_path='adb', serial='emulator-5554')
    ledger = SimpleNamespace(root=tmp_path / 'run')
    params = {'operator': '斩业星熊', 'skill': 1, 'materials': dict(training.MASTERY1)}

    planned = training.run(cfg, ledger, params, execute=False)
    assert planned['status'] == 'planned'
    assert planned['skill'] == 1
    assert len(planned['steps']) == len(training.SKILL_STEPS[1])

    executed = training.run(cfg, ledger, params, execute=True)
    assert executed['status'] == 'succeeded'
    assert executed['skill'] == 1
    assert len(executed['steps']) == len(training.SKILL_STEPS[1])
    assert len(taps) == len(training.SKILL_STEPS[1])


def test_run_pending_skill_blocks_without_taps(tmp_path, monkeypatch):
    class BoomDevice:
        def __init__(self, *a, **k):
            raise AssertionError('must not touch the device')

    monkeypatch.setattr(device_mod, 'Device', BoomDevice)
    cfg = SimpleNamespace(output_dir=tmp_path, adb_path='adb', serial='x')
    ledger = SimpleNamespace(root=tmp_path / 'run')

    for skill in (2, 3):
        result = training.run(cfg, ledger, {'operator': '斩业星熊', 'skill': skill,
                                            'materials': {}}, execute=True)
        assert result['status'] == 'blocked'
        assert result['reason'] == 'pending_calibration'
        assert result['skill'] == skill
        assert result['executed'] is False


def test_tasks_plan_training_room_pending_skill(tmp_path):
    result = tasks.plan('training-room', {'operator': '斩业星熊', 'skill': 2,
                                          'materials': {}}, tmp_path)
    assert result['state'] == 'planned'
    assert result['skill'] == 2
    assert result['materials_ok'] is False
    assert 'pending' in ' '.join(result['missing'])


def test_skill_text_and_mastery_helpers(tmp_path):
    import shutil
    from PIL import Image

    from arkbridge import training

    src = (training.BADGE_TEMPLATE.parents[2] / 'tests' / 'fixtures' / 'training_in_progress.png')
    assert src.is_file()
    score = training.skill_text_score(src)
    assert score > 0.9
    state = training.mastery_completed(src)
    assert state['completed'] is False
    assert state['badge_score'] > 0.9

    blank = tmp_path / 'blank.png'
    Image.new('L', (1920, 1080), 0).save(blank)
    state2 = training.mastery_completed(blank)
    assert state2['completed'] is False
    assert state2['unknown'] is True

    missing = tmp_path / 'missing.png'
    state3 = training.mastery_completed(missing)
    assert state3['completed'] is False
    assert state3['unknown'] is True


def test_mastery_cli_on_training_snapshot():
    from arkbridge import tasks_cli

    img = (training.BADGE_TEMPLATE.parents[2] / 'tests' / 'fixtures' / 'training_in_progress.png')
    payload, code = tasks_cli.main(['mastery', '--image', str(img)], None)
    assert code == 0
    assert payload['completed'] is False
    assert payload['badge_score'] > 0.9


def test_run_blocks_on_unexpected_page(tmp_path, monkeypatch):
    from PIL import Image
    from arkbridge import device as device_mod
    from arkbridge import training

    blank = tmp_path / 'blank.png'
    Image.new('L', (1920, 1080), 30).save(blank)

    class FakeLease:
        def __init__(self, _out):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    taps = []

    class FakeDevice:
        def __init__(self, *a):
            pass

        def capture(self):
            return {'image': str(blank)}

        def tap(self, x, y):
            taps.append((x, y))

    monkeypatch.setattr(device_mod, 'ControllerLease', FakeLease)
    monkeypatch.setattr(device_mod, 'Device', FakeDevice)
    cfg = SimpleNamespace(output_dir=tmp_path, adb_path='adb', serial='x')
    ledger = SimpleNamespace(root=tmp_path / 'run')
    res = training.run(cfg, ledger, {'operator': '斩业星熊', 'skill': 1,
                                     'materials': dict(training.MASTERY1)}, execute=True)
    assert res['status'] == 'blocked'
    assert res['reason'] == 'unexpected_page'
    assert taps == []


def test_training_status_in_progress(tmp_path, monkeypatch):
    from arkbridge import device as device_mod
    from arkbridge import training

    snaps = (training.BADGE_TEMPLATE.parents[2] / 'tests' / 'fixtures' / 'training_in_progress.png')

    class FakeLease:
        def __init__(self, _out):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class FakeDevice:
        def __init__(self, *a):
            pass

        def tap(self, x, y):
            pass

        def capture(self):
            return {'image': str(snaps)}

    monkeypatch.setattr(device_mod, 'ControllerLease', FakeLease)
    monkeypatch.setattr(device_mod, 'Device', FakeDevice)
    monkeypatch.setattr(training.time, 'sleep', lambda _s: None)
    cfg = SimpleNamespace(output_dir=tmp_path, adb_path='adb', serial='x')
    ledger = SimpleNamespace(root=tmp_path / 'run')
    res = training.status(cfg, ledger, {'operator': '斩业星熊'}, execute=True)
    assert res['status'] == 'in_progress'
    assert res['completed'] is False
    assert res['badge_score'] > 0.9


def test_training_status_rejects_unknown_operator(tmp_path):
    from arkbridge import training

    cfg = SimpleNamespace(output_dir=tmp_path, adb_path='adb', serial='x')
    ledger = SimpleNamespace(root=tmp_path / 'run')
    res = training.status(cfg, ledger, {'operator': '某人'}, execute=True)
    assert res['status'] == 'blocked'
    assert res['reason'] == 'uncalibrated_target'


def test_training_status_skips_nav_when_on_page(tmp_path, monkeypatch):
    from arkbridge import device as device_mod
    from arkbridge import training

    snaps = (training.BADGE_TEMPLATE.parents[2] / 'tests' / 'fixtures' / 'training_in_progress.png')
    taps = []

    class FakeLease:
        def __init__(self, _out):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class FakeDevice:
        def __init__(self, *a):
            pass

        def tap(self, x, y):
            taps.append((x, y))

        def capture(self):
            return {'image': str(snaps)}

    monkeypatch.setattr(device_mod, 'ControllerLease', FakeLease)
    monkeypatch.setattr(device_mod, 'Device', FakeDevice)
    monkeypatch.setattr(training.time, 'sleep', lambda _s: None)
    cfg = SimpleNamespace(output_dir=tmp_path, adb_path='adb', serial='x')
    ledger = SimpleNamespace(root=tmp_path / 'run')
    res = training.status(cfg, ledger, {'operator': '斩业星熊'}, execute=True)
    assert res['status'] == 'in_progress'
    assert taps == []


def test_training_status_task_state_mapping(tmp_path, monkeypatch):
    from arkbridge import tasks, training

    monkeypatch.setattr(training, 'status', lambda *a, **k: {'status': 'in_progress'})
    ok = tasks._run_training_status({'operator': 'x'}, None, None, tmp_path, True)
    assert ok['state'] == 'succeeded'

    monkeypatch.setattr(training, 'status', lambda *a, **k: {'status': 'unknown'})
    bad = tasks._run_training_status({'operator': 'x'}, None, None, tmp_path, True)
    assert bad['state'] == 'needs_review'


def test_mastery_completed_logic(monkeypatch):
    from arkbridge import training

    monkeypatch.setattr(training, 'badge_score', lambda _p: 0.2)
    monkeypatch.setattr(training, 'skill_text_score', lambda _p: 0.5)
    monkeypatch.setattr(training, 'portrait_score', lambda _p: 0.9)
    done = training.mastery_completed('x')
    assert done['completed'] is True
    assert done.get('unknown') is not True

    monkeypatch.setattr(training, 'badge_score', lambda _p: 0.9)
    still = training.mastery_completed('x')
    assert still['completed'] is False

    monkeypatch.setattr(training, 'portrait_score', lambda _p: 0.1)
    wrong_page = training.mastery_completed('x')
    assert wrong_page['completed'] is False
    assert wrong_page['unknown'] is True


def test_training_status_plan(tmp_path):
    from arkbridge import tasks

    res = tasks.plan('training-status', {'operator': '斩业星熊'}, tmp_path)
    assert res['state'] == 'planned'
