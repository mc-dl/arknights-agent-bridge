"""daily-safe macro tests: budget guard, dry run, fail-fast."""
import pytest

from arkbridge import macro


def test_guard_rejects_resource_steps(monkeypatch):
    monkeypatch.setattr(macro, 'SAFE_STEPS', ['maa-inventory', 'maa-fight'])
    with pytest.raises(ValueError, match='deny-list|resources'):
        macro.run_daily_safe(execute=False)


def test_dry_run_plans_only(tmp_path):
    result = macro.run_daily_safe(execute=False, runs_root=tmp_path)
    assert result['state'] == 'planned'
    assert [step['state'] for step in result['steps']] == ['planned', 'planned']
    assert result['budget']['sanity'] == 0


def test_execute_requires_confirm(tmp_path):
    with pytest.raises(ValueError):
        macro.run_daily_safe(execute=True, runs_root=tmp_path)


def test_fail_fast_on_first_step(tmp_path, monkeypatch):
    calls = []

    def fake_run(step, *args, **kwargs):
        calls.append(step)
        return {'task': step, 'state': 'failed', 'run_id': 'r-' + step, 'hint': 'boom'}

    monkeypatch.setattr(macro.tasklib, 'run', fake_run)
    result = macro.run_daily_safe(execute=True, runs_root=tmp_path, confirm=True)
    assert result['state'] == 'failed'
    assert len(calls) == 1
    assert result['steps'][0]['task'] == macro.SAFE_STEPS[0]


def test_daily_safe_rejects_any_params(tmp_path):
    from arkbridge import tasks
    with pytest.raises(ValueError):
        tasks.run('daily-safe', {'steps': ['maa-fight']}, tmp_path, execute=False)


def test_plan_daily_safe_is_dry_run(tmp_path):
    from arkbridge import tasks
    plan = tasks.plan('daily-safe', {}, tmp_path)
    assert plan['state'] == 'planned'
    assert plan['budget']['sanity'] == 0
    assert [step['task'] for step in plan['steps']] == ['maa-startup', 'maa-inventory']
