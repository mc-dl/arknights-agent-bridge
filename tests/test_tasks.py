"""Task layer tests: registry, param contracts, dry-run ledger."""
import json
from pathlib import Path

import pytest

from arkbridge import tasks


def test_registry_has_core_tasks():
    names = {item['name'] for item in tasks.list_tasks()}
    assert {'doctor', 'observe', 'copilot-run', 'maa-inventory'} <= names


def test_describe_copilot_run_contract():
    spec = tasks.describe('copilot-run')
    assert spec['params']['file']['required'] is True
    assert spec['params']['timeout']['default'] == 300
    assert spec['requires_device'] is True
    assert spec['danger'] == 'maa'


def test_plan_creates_run_and_does_not_execute(tmp_path):
    plan = tasks.plan('doctor', {}, tmp_path)
    assert plan['dry_run'] is True
    assert plan['run_id']
    run_dir = tmp_path / plan['run_id']
    assert (run_dir / 'meta.json').is_file()
    assert plan['argv'][-1] == 'doctor'


def test_plan_rejects_missing_required(tmp_path):
    with pytest.raises(ValueError):
        tasks.plan('copilot-run', {}, tmp_path)


def test_plan_rejects_unknown_param(tmp_path):
    with pytest.raises(ValueError):
        tasks.plan('doctor', {'nope': 1}, tmp_path)


def test_run_without_execute_is_dry(tmp_path):
    result = tasks.run('doctor', {}, tmp_path, execute=False)
    assert result['dry_run'] is True
    assert result['state'] == 'planned'
    summary = json.loads((tmp_path / result['run_id'] / 'summary.json').read_text(encoding='utf-8'))
    assert summary['not_done'] == ['未执行（dry_run）']


def test_run_resume_finish_roundtrip(tmp_path):
    result = tasks.run('doctor', {}, tmp_path, execute=False)
    run_dir = tmp_path / result['run_id']
    checked = tasks.resume(run_dir, check_only=True)
    assert checked['run_id'] == result['run_id']
    finished = tasks.finish(run_dir, note='dry only', done=[], not_done=['execution'])
    assert finished['state'] == 'failed'


def test_resume_replays_planned_run_only(tmp_path):
    result = tasks.run('doctor', {}, tmp_path, execute=False)
    run_dir = tmp_path / result['run_id']
    checked = tasks.resume(run_dir, check_only=True)
    assert checked['executed'] is False and checked['continue_remaining'] is True
    replayed = tasks.resume(run_dir, check_only=False)
    assert replayed['executed'] is True
    assert replayed['state'] == 'succeeded'
    again = tasks.resume(run_dir, check_only=False)
    assert again['executed'] is False and again['terminal'] is True


def test_new_maa_modules_registered():
    from arkbridge.maa_runner import TASKS
    assert TASKS['startup'][0] == 'StartUp'
    assert TASKS['close'][0] == 'CloseDown'
    assert TASKS['recruit'][0] == 'Recruit'
    assert TASKS['mall'][0] == 'Mall'


@pytest.mark.parametrize('task,module', [
    ('maa-startup', 'startup'), ('maa-close', 'close'),
    ('maa-recruit', 'recruit'), ('maa-mall', 'mall'),
])
def test_maa_task_argv(tmp_path, task, module):
    plan = tasks.plan(task, {}, tmp_path)
    assert plan['requires_device'] is True
    argv = plan['argv']
    assert 'maa-run' in argv and module in argv and '--execute' in argv


def test_maa_fight_argv_and_required_stage(tmp_path):
    plan = tasks.plan('maa-fight', {'stage': 'OS-8', 'times': 2}, tmp_path)
    argv = plan['argv']
    assert 'fight' in argv
    payload = json.loads(argv[argv.index('--params') + 1])
    assert payload['stage'] == 'OS-8' and payload['times'] == 2
    with pytest.raises(ValueError):
        tasks.plan('maa-fight', {}, tmp_path)


def test_copilot_params_exposed(tmp_path):
    plan = tasks.plan('copilot-run', {'file': 'C:/x.json', 'formation': False,
                                      'use_sanity_potion': False}, tmp_path)
    payload = json.loads(plan['argv'][plan['argv'].index('--params') + 1])
    assert payload['formation'] is False
    assert payload['use_sanity_potion'] is False


def test_maa_task_fails_when_evidence_not_verified(tmp_path, monkeypatch):
    maa_run = tmp_path / 'maa_fake'
    maa_run.mkdir()
    (maa_run / 'result.json').write_text(json.dumps({
        'status': 'worker_completed', 'chain_completed': False, 'chain_error': 'stop',
    }), encoding='utf-8')

    monkeypatch.setattr(tasks, '_run_process',
                        lambda *args, **kwargs: (0, json.dumps({'run_dir': str(maa_run)}), False))
    result = tasks.run('maa-inventory', {}, tmp_path / 'runs', execute=True)
    assert result['state'] == 'failed'
    assert (Path(result['run_dir']) / 'artifacts' / 'evidence.json').is_file()


def test_show_run_details(tmp_path):
    result = tasks.run('doctor', {}, tmp_path, execute=False)
    run_dir = tmp_path / result['run_id']
    detail = tasks.show(run_dir, events=5)
    assert detail['meta']['run_id'] == result['run_id']
    assert detail['plan']['task'] == 'doctor'
    assert detail['summary'] is not None
    assert isinstance(detail['events'], list)


def test_plan_impact_read_only_vs_device(tmp_path):
    doctor = tasks.plan('doctor', {}, tmp_path)
    assert doctor['impact'] == {'touches_device': False, 'starts_maa': False,
                                'consumes_sanity': False, 'requires_authorization': False}
    fight = tasks.plan('maa-fight', {'stage': 'OS-8'}, tmp_path)
    assert fight['impact']['starts_maa'] is True
    assert fight['impact']['consumes_sanity'] is True
    assert fight['impact']['requires_authorization'] is True
    copilot = tasks.plan('copilot-run', {'file': 'C:/x.json'}, tmp_path)
    assert copilot['impact']['consumes_sanity'] == 'unknown'


def test_cli_missing_params_file_is_clean_error(tmp_path):
    from arkbridge import tasks_cli
    payload, code = tasks_cli.main(['plan', 'doctor', '--params', '@' + str(tmp_path / 'nope.json')])
    assert code == 2
    assert payload['error'] == 'FileNotFoundError'


def test_sanity_guard_blocks_execution(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError('must not spawn before sanity confirmation')

    monkeypatch.setattr(tasks, '_run_process', boom)
    with pytest.raises(ValueError):
        tasks.run('maa-fight', {'stage': 'OS-8'}, tmp_path, execute=True)
    with pytest.raises(ValueError):
        tasks.run('maa-fight', {'stage': 'OS-8'}, tmp_path, execute=True, confirm_sanity=False)


def test_sanity_guard_allows_readonly_and_confirmed(tmp_path, monkeypatch):
    monkeypatch.setattr(tasks, '_run_process', lambda *a, **k: (0, '{}', False))
    assert tasks.run('doctor', {}, tmp_path, execute=True)['state'] == 'succeeded'
    result = tasks.run('maa-fight', {'stage': 'OS-8'}, tmp_path, execute=True, confirm_sanity=True)
    assert result['dry_run'] is False


def test_blocker_hint_for_gui_running(tmp_path, monkeypatch):
    monkeypatch.setattr(tasks, '_run_process',
                        lambda *a, **k: (3, '{"status": "blocked_gui_running"}', False))
    result = tasks.run('maa-inventory', {}, tmp_path, execute=True)
    assert result['state'] == 'failed'
    assert 'MAA GUI' in result['hint']
    summary = json.loads((Path(result['run_dir']) / 'summary.json').read_text(encoding='utf-8'))
    assert 'hint:' in summary['note']


def test_resume_requires_sanity_confirmation(tmp_path):
    plan = tasks.plan('maa-fight', {'stage': '1-7'}, tmp_path)
    with pytest.raises(ValueError):
        tasks.resume(tmp_path / plan['run_id'], check_only=False)


def test_resume_confirmed_sanity_replays_with_evidence(tmp_path, monkeypatch):
    maa_run = tmp_path / 'maa_resume'
    maa_run.mkdir()
    (maa_run / 'result.json').write_text(json.dumps({
        'status': 'worker_completed', 'chain_completed': True, 'chain_error': False,
        'chain_stopped': False, 'task_type': 'Fight',
        'observations': {'before': {}, 'after': {}}, 'callbacks_dropped': 0,
    }), encoding='utf-8')
    rows = [
        {'at': 1.0, 'message': 10001, 'taskchain': 'Fight'},
        {'at': 2.0, 'message': 10002, 'taskchain': 'Fight'},
    ]
    (maa_run / 'callbacks.jsonl').write_text(
        '\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')

    monkeypatch.setattr(tasks, '_run_process',
                        lambda *a, **k: (0, json.dumps({'run_dir': str(maa_run)}), False))
    plan = tasks.plan('maa-fight', {'stage': '1-7'}, tmp_path)
    run_dir = tmp_path / plan['run_id']
    assert (run_dir / 'target.json').is_file()
    resumed = tasks.resume(run_dir, check_only=False, confirm_sanity=True)
    assert resumed['executed'] is True
    assert resumed['state'] == 'succeeded'
    assert resumed['evidence']['chain_verified'] is True


def test_run_timeout_becomes_needs_review(tmp_path, monkeypatch):
    monkeypatch.setattr(tasks, '_run_process', lambda *a, **k: (None, '', True))
    result = tasks.run('doctor', {}, tmp_path, execute=True)
    assert result['state'] == 'needs_review'
    summary = json.loads((Path(result['run_dir']) / 'summary.json').read_text(encoding='utf-8'))
    assert 'timeout' in summary['note']


def test_recover_needs_review_without_evidence(tmp_path):
    from arkbridge import ledger as runlib
    run = runlib.new_run('maa-fight', {'stage': '1-7'}, tmp_path, dry_run=False)
    run.set_state('needs_review')
    run.write_summary(done=[], not_done=['x'], note='timeout')
    out = tasks.recover(run.root)
    assert out['read_only'] is True
    assert out['dispatched'] is True
    assert any('no evidence.json' in item for item in out['unknowns'])
    assert out['suggested_actions']


def test_recover_reports_chain_started(tmp_path):
    from arkbridge import ledger as runlib
    run = runlib.new_run('maa-fight', {'stage': '1-7'}, tmp_path, dry_run=False)
    run.set_state('needs_review')
    (run.artifacts_dir).mkdir(parents=True, exist_ok=True)
    (run.artifacts_dir / 'evidence.json').write_text(json.dumps({
        'target_chain': 'Fight', 'chain_started': 1, 'chain_finished': 0,
        'chain_verified': False, 'chain_verified_reasons': ['expected chain not completed: Fight'],
        'business_verified': False,
        'evidence_checks': {'callbacks': 12, 'callbacks_dropped': 0, 'broken_lines': 0,
                            'has_before_after': True},
    }), encoding='utf-8')
    out = tasks.recover(run.root)
    assert any('Fight' in fact for fact in out['facts'])
    assert any('not verified' in item for item in out['inferences'])


def test_recover_terminal_run_is_read_only(tmp_path):
    run = tasks.run('doctor', {}, tmp_path, execute=False)
    out = tasks.recover(Path(run['run_dir']))
    assert out['state'] == 'planned'
    assert out['dry_run'] is True
    assert out['dispatched'] is False


def test_craft_vol3_is_device_danger():
    spec = tasks.TASKS['craft-vol3']
    assert spec.danger == 'device'
    plan = tasks.plan('craft-vol3', {'count': 1})
    assert plan['impact']['requires_authorization'] is True
    with pytest.raises(ValueError):
        tasks.plan('craft-vol3', {'count': 0})


def test_recover_milestones_are_honest(tmp_path):
    from arkbridge import ledger as runlib
    run = runlib.new_run('maa-fight', {'stage': '1-7'}, tmp_path, dry_run=False)
    run.set_state('needs_review')
    out = tasks.recover(run.root)
    assert out['milestones']['command_dispatched'] is None
    assert out['milestones']['worker_started'] is None
    assert any('no step event' in item for item in out['unknowns'])


def test_recover_aborted_preflight_not_dispatched(tmp_path):
    from arkbridge import ledger as runlib
    run = runlib.new_run('maa-fight', {'stage': '1-7'}, tmp_path, dry_run=False)
    (run.root / 'preflight.json').write_text(json.dumps({'ok': False, 'warnings': ['x']}),
                                             encoding='utf-8')
    run.set_state('aborted')
    out = tasks.recover(run.root)
    assert out['milestones']['command_dispatched'] is False


def test_recover_reads_dispatch_event(tmp_path):
    from arkbridge import ledger as runlib
    run = runlib.new_run('maa-inventory', {}, tmp_path, dry_run=False)
    run.set_state('needs_review')
    run.event('dispatch', pid=4321, timeout=6)
    out = tasks.recover(run.root)
    assert out['milestones']['command_dispatched'] is True
    assert any('dispatch' in fact for fact in out['facts'])


def test_recover_lock_diagnosis_reports_locks(tmp_path, monkeypatch):
    from arkbridge import ledger as runlib
    run = runlib.new_run('maa-inventory', {}, tmp_path, dry_run=False)
    run.set_state('needs_review')
    fake = tmp_path / 'locks'
    fake.mkdir()
    host = fake / 'host.lock'
    local = fake / 'local.lock'
    host.write_text('{"pid": 999999, "token": "t"}', encoding='utf-8')
    local.write_text('{"pid": 999999, "token": "t"}', encoding='utf-8')
    monkeypatch.setattr(tasks, '_lock_paths', lambda: {'host': host, 'local': local})
    diag = tasks._lock_diagnosis({})
    assert diag['status'] in ('unknown_keep_locked', 'active')


def test_terminal_run_writes_state_store(tmp_path, monkeypatch):
    monkeypatch.setattr(tasks, '_run_process', lambda *a, **k: (0, '{}', False))
    result = tasks.run('doctor', {}, tmp_path, execute=True)
    from arkbridge.state import StateStore
    store = StateStore(tasks.REPO_ROOT / 'data' / 'state.db')
    row = store.get('CN', store.game_day(), 'doctor')
    assert row is not None
    assert row['evidence']['run_id'] == result['run_id']


def test_briefing_shape(tmp_path):
    from arkbridge.briefing import briefing
    data = briefing()
    assert data['schema_version'] == 2
    assert data['status'] in ('ok', 'partial')
    assert 'chain_done' in data['today']
    if data['latest_inventory'] is not None:
        assert 'usable' in data['latest_inventory']
    assert 'locks' in data['environment']


def test_drops_summary_reads_artifacts(tmp_path):
    run = tmp_path / 'run_drops'
    (run / 'artifacts').mkdir(parents=True)
    import json
    (run / 'artifacts' / 'drops.json').write_text(json.dumps([
        {'item': '龙门币', 'quantity': 10},
        {'item': '龙门币', 'quantity': 5},
        {'item': '探测器', 'quantity': 2},
    ], ensure_ascii=False), encoding='utf-8')
    result = tasks.drops_summary(run)
    assert result['totals'] == {'龙门币': 15, '探测器': 2}
    assert len(result['items']) == 3


def test_drops_summary_missing(tmp_path):
    run = tmp_path / 'run_empty'
    run.mkdir()
    result = tasks.drops_summary(run)
    assert result['items'] == []
    assert result['note'] == 'no drops.json'


def test_cli_drops_today(tmp_path):
    from arkbridge import tasks_cli
    runs = tmp_path / 'data' / 'runs' / 'run_x'
    (runs / 'artifacts').mkdir(parents=True)
    import json
    (runs / 'artifacts' / 'drops.json').write_text(
        json.dumps([{'item': '龙门币', 'quantity': 7}], ensure_ascii=False), encoding='utf-8')
    cfg = tmp_path / 'config.local.json'
    payload, code = tasks_cli.main(['drops', '--today'], cfg)
    assert code == 0
    assert payload['runs'] == 1
    assert payload['totals']['龙门币'] == 7


def test_cli_drops_requires_run_or_today(tmp_path):
    from arkbridge import tasks_cli
    payload, code = tasks_cli.main(['drops'], tmp_path / 'c.json')
    assert code == 2
    assert payload['error'] == 'missing_argument'


def test_cli_drops_stage_filter(monkeypatch):
    from arkbridge import briefing, tasks_cli

    monkeypatch.setattr(briefing, '_aggregate_drops_detail',
                        lambda root, day: {'totals': {'A': 1, 'B': 2}, 'runs': 3,
                                           'by_stage': {'OS-7': {'A': 1}, 'OS-8': {'B': 2}},
                                           'stage_runs': {'OS-7': 2, 'OS-8': 1}})
    payload, code = tasks_cli.main(['drops', '--today', '--stage', 'OS-7'], None)
    assert code == 0
    assert payload['stage'] == 'OS-7'
    assert payload['runs'] == 2
    assert payload['totals'] == {'A': 1}
    assert payload['by_stage'] == {'OS-7': {'A': 1}}


def test_cli_inventory_items_named(monkeypatch):
    from arkbridge import memory, tasks_cli

    monkeypatch.setattr(memory, 'inventory_snapshot',
                        lambda: {'fresh': True, 'payload_ok': True,
                                 'items': {'30145': 2, '3303': 30, '999999': 5}})
    payload, code = tasks_cli.main(['inventory', '--items'], None)
    assert code == 0
    named = payload['items_named']
    assert named['重相位对映体'] == 2
    assert named['技巧概要·卷3'] == 30
    assert named['999999'] == 5
