"""farm-verified loop tests (no device)."""
import pytest

from arkbridge import farm


@pytest.mark.parametrize('bad', [0, 21, True, '3', 2.5])
def test_validate_count_rejects(bad):
    with pytest.raises(ValueError):
        farm.validate_count(bad)


def test_validate_count_ok():
    for value in (1, 5, 20):
        assert farm.validate_count(value) == value


def test_run_farm_dry_run():
    result = farm.run_farm('OS-7', 3, execute=False)
    assert result['planned'] is True
    assert result['runs'] == []
    assert result['count'] == 3


def test_run_farm_requires_confirmation():
    with pytest.raises(ValueError):
        farm.run_farm('OS-7', 1, execute=True, confirm_sanity=False)


def test_run_farm_all_ok():
    calls = []

    def runner(task, params, **kwargs):
        calls.append((task, params, kwargs))
        return {'state': 'succeeded', 'business_verified': True, 'run_id': f'r{len(calls)}'}

    result = farm.run_farm('OS-7', 3, execute=True, confirm_sanity=True, runner=runner)
    assert result['executed'] == 3
    assert result['succeeded'] == 3
    assert result['stopped_reason'] is None
    assert len(calls) == 3
    assert all('times' in call[1] and call[1]['times'] == 1 for call in calls)
    assert calls[0][1]['stage'] == 'OS-7'


def test_run_farm_stops_on_state_failure():
    def runner(task, params, **kwargs):
        if params.get('_n') is None:
            pass
        index = runner.count
        runner.count += 1
        state = 'succeeded' if index == 0 else 'failed'
        return {'state': state, 'business_verified': state == 'succeeded', 'run_id': f'r{index}'}
    runner.count = 0

    result = farm.run_farm('OS-7', 5, execute=True, confirm_sanity=True, runner=runner)
    assert result['executed'] == 2
    assert result['stopped_reason'] == 'run 2 state=failed'
    assert result['succeeded'] == 1


def test_run_farm_stops_on_unverified():
    def runner(task, params, **kwargs):
        return {'state': 'succeeded', 'business_verified': False, 'run_id': 'r1'}

    result = farm.run_farm('OS-7', 3, execute=True, confirm_sanity=True, runner=runner)
    assert result['executed'] == 1
    assert result['stopped_reason'] == 'run 1 business_verified=False'


def test_business_verified_only_top_level():
    assert farm._business_verified({'business_verified': True}) is True
    assert farm._business_verified({'business_verified': False}) is False
    assert farm._business_verified({'evidence': {'business_verified': True}}) is None
    assert farm._business_verified({'settlement': {'business_verified': True}}) is None
    assert farm._business_verified({}) is None


def test_run_farm_stops_on_evidence_only_result():
    """Nested evidence alone is not an explicit conclusion (Codex P1)."""
    def runner(task, params, **kwargs):
        return {'state': 'succeeded', 'run_id': 'r1',
                'evidence': {'settlement': {'business_verified': True}}}

    result = farm.run_farm('OS-7', 2, execute=True, confirm_sanity=True, runner=runner)
    assert result['executed'] == 1
    assert result['succeeded'] == 0
    assert result['stopped_reason'] == 'run 1 business_verified=None'


def test_run_farm_passes_config_path(tmp_path):
    seen = []
    cfg = tmp_path / 'config.local.json'

    def runner(task, params, **kwargs):
        seen.append(kwargs.get('config_path'))
        return {'state': 'succeeded', 'business_verified': True, 'run_id': 'r1'}

    farm.run_farm('OS-7', 1, execute=True, confirm_sanity=True,
                  config_path=cfg, runner=runner)
    assert seen == [cfg]


def test_tasks_plan_farm_verified(tmp_path):
    from arkbridge import tasks

    result = tasks.plan('farm-verified', {'stage': 'OS-7', 'count': 2}, tmp_path)
    assert result['state'] == 'planned'
    assert result['params']['stage'] == 'OS-7'
    assert result['dry_run'] is True


def test_run_farm_sums_drops(tmp_path):
    run1 = tmp_path / 'r1'
    (run1 / 'artifacts').mkdir(parents=True)
    (run1 / 'artifacts' / 'drops.json').write_text(
        '[{"item": "\\ufffd\\ufffd", "itemId": "4001", "quantity": 252},'
        ' {"item": "糖组", "itemId": "30023", "quantity": 1}]', encoding='utf-8')

    def runner(task, params, **kwargs):
        return {'state': 'succeeded', 'business_verified': True, 'run_id': 'r1',
                'run_dir': str(run1)}

    result = farm.run_farm('OS-7', 2, execute=True, confirm_sanity=True, runner=runner)
    assert result['drops_total'] == {'龙门币': 504, '糖组': 2}
    assert all(row['drops'] for row in result['runs'])


def test_plan_uses_profile_stage_when_omitted(tmp_path):
    from arkbridge import tasks

    result = tasks.plan('farm-verified', {'count': 1}, tmp_path)
    assert result['state'] == 'planned'
    assert result['params']['stage'] == 'OS-7'


def test_run_farm_task_summary_includes_drops(tmp_path, monkeypatch):
    import pathlib as _pathlib

    from arkbridge import farm as farm_mod
    from arkbridge import tasks

    monkeypatch.setattr(farm_mod, 'run_farm', lambda *a, **k: {
        'stage': 'OS-7', 'count': 1, 'executed': 1, 'succeeded': 1,
        'runs': [{'index': 1, 'run_id': 'r1', 'state': 'succeeded',
                  'business_verified': True, 'elapsed': 1.0, 'drops': {'龙门币': 252}}],
        'drops_total': {'龙门币': 252}, 'stopped_reason': None})
    res = tasks._run_farm({'stage': 'OS-7', 'count': 1}, None, tmp_path, True, True)
    assert res['state'] == 'succeeded'
    summary = (_pathlib.Path(tmp_path) / str(res['run_id']) / 'summary.json').read_text(encoding='utf-8')
    assert 'drops=' in summary and '252' in summary
