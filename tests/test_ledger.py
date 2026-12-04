"""Run ledger tests: states, resume plan, finish summary."""
import json

import pytest

from arkbridge import ledger


def test_new_run_creates_layout(tmp_path):
    run = ledger.new_run('doctor', {'x': 1}, tmp_path, dry_run=True, steps=['step-a', 'step-b'])
    assert run.state == 'planned'
    assert run.root.is_dir()
    meta = json.loads((run.root / 'meta.json').read_text(encoding='utf-8'))
    assert meta['task'] == 'doctor' and meta['state'] == 'planned'
    plan = json.loads((run.root / 'plan.json').read_text(encoding='utf-8'))
    assert plan['steps'] == ['step-a', 'step-b']
    assert run.events_path.is_file()


def test_state_machine_and_terminal(tmp_path):
    run = ledger.new_run('doctor', {}, tmp_path, dry_run=False)
    run.set_state('running')
    run.event('step', step='s1', ok=True)
    run.set_state('failed')
    with pytest.raises(ValueError):
        run.set_state('running')
    resumed = ledger.load_run(run.root)
    assert resumed.state == 'failed'


def test_resume_plan_lists_progress(tmp_path):
    run = ledger.new_run('doctor', {}, tmp_path, steps=['a', 'b', 'c'])
    run.event('step', step='a', ok=True)
    plan = ledger.resume_plan(ledger.load_run(run.root))
    assert plan['done_steps'] == ['a']
    assert plan['remaining_steps'] == ['b', 'c']
    assert plan['continue_remaining'] is True
    ledger.finish(run, done=['a'], not_done=['b', 'c'], note='partial')
    plan = ledger.resume_plan(ledger.load_run(run.root))
    assert plan['terminal'] is True


def test_finish_writes_summary(tmp_path):
    run = ledger.new_run('doctor', {}, tmp_path)
    summary = ledger.finish(run, done=['x'], not_done=[], note='ok')
    assert summary['state'] == 'succeeded'
    assert json.loads((run.root / 'summary.json').read_text(encoding='utf-8'))['done'] == ['x']


def test_list_runs_order(tmp_path):
    first = ledger.new_run('doctor', {}, tmp_path)
    second = ledger.new_run('doctor', {}, tmp_path)
    rows = ledger.list_runs(tmp_path)
    names = {row['run_id'] for row in rows}
    assert {first.run_id, second.run_id} <= names


def test_list_runs_filters(tmp_path):
    a = ledger.new_run('doctor', {}, tmp_path)
    b = ledger.new_run('copilot-run', {}, tmp_path)
    b.set_state('succeeded')
    only_doctor = ledger.list_runs(tmp_path, task='doctor')
    assert [r['run_id'] for r in only_doctor] == [a.run_id]
    only_ok = ledger.list_runs(tmp_path, state='succeeded')
    assert [r['run_id'] for r in only_ok] == [b.run_id]


def test_finish_requires_note_and_items(tmp_path):
    run = ledger.new_run('doctor', {}, tmp_path)
    with pytest.raises(ValueError):
        ledger.finish(run, done=[], not_done=[], note='')
    with pytest.raises(ValueError):
        ledger.finish(run, done=[], not_done=[], note='ok')
    summary = ledger.finish(run, done=['x'], not_done=[], note='ok')
    assert summary['state'] == 'succeeded'


def test_needs_review_is_terminal(tmp_path):
    run = ledger.new_run('doctor', {}, tmp_path)
    run.set_state('needs_review')
    plan = ledger.resume_plan(ledger.load_run(run.root))
    assert plan['terminal'] is True
    assert plan['continue_remaining'] is False
    assert plan['needs_review'] is True
