"""Evidence summarizer tests: top-level callback codes -> layered verification."""
import json

from arkbridge import evidence


def _cb(message, taskchain='Depot', at=0.0, what='', why=''):
    return {'at': at, 'message': message, 'taskchain': taskchain,
            'details_json_excerpt': json.dumps({'what': what, 'why': why,
                                                'details': {'subtask': 'X'}})}


def _write_run(root, *, completed=True, error=None, stopped=False,
               callbacks=None, dropped=0, task_type='Depot'):
    run = root / 'maa_testrun'
    run.mkdir(parents=True)
    (run / 'result.json').write_text(json.dumps({
        'status': 'worker_completed', 'chain_completed': completed,
        'chain_error': error is not None, 'chain_stopped': stopped,
        'chain_error_message': error, 'task_id': 1, 'task_type': task_type,
        'callbacks_dropped': dropped,
        'observations': {'before': {'image': str(run / 'obs_b.png')},
                         'after': {'image': str(run / 'obs_a.png')}},
    }), encoding='utf-8')
    (run / 'plan.json').write_text(json.dumps({'module': 'inventory'}), encoding='utf-8')
    (run / 'obs_b.png').write_bytes(b'x')
    (run / 'obs_a.png').write_bytes(b'x')
    rows = callbacks if callbacks is not None else [
        _cb(10001, at=1.0), _cb(10002, at=9.5)]
    (run / 'callbacks.jsonl').write_text(
        '\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
    return run


def test_chain_verified_on_start_and_complete(tmp_path):
    summary = evidence.summarize_run(_write_run(tmp_path))
    assert summary['chain_started'] == 1
    assert summary['chain_finished'] == 1
    assert summary['chain_verified'] is True
    assert summary['chain_verified_reasons'] == []
    assert summary['business_verified'] is False
    assert summary['evidence_checks']['has_before_after'] is True
    assert summary['duration_s'] == 8.5


def test_chain_completed_without_start_is_unverified(tmp_path):
    run = _write_run(tmp_path, callbacks=[_cb(10002)])
    summary = evidence.summarize_run(run)
    assert summary['chain_started'] == 0
    assert summary['chain_verified'] is False


def test_chain_error_blocks_verification(tmp_path):
    run = _write_run(tmp_path, completed=False, error='Missing operator',
                     callbacks=[_cb(10001), _cb(10000, why='Missing operator')])
    summary = evidence.summarize_run(run)
    assert summary['chain_verified'] is False
    assert summary['chain_error_events'] == 1
    assert any('error' in reason for reason in summary['chain_verified_reasons'])


def test_subtask_error_without_completion_is_unverified(tmp_path):
    run = _write_run(tmp_path, completed=False,
                     callbacks=[_cb(10001), _cb(20000, why='stage missing')])
    summary = evidence.summarize_run(run)
    assert summary['subtask_error_events'] == 1
    assert summary['chain_verified'] is False


def test_dropped_callbacks_are_reported(tmp_path):
    summary = evidence.summarize_run(_write_run(tmp_path, dropped=2))
    assert summary['chain_verified'] is False
    assert any('dropped' in reason for reason in summary['chain_verified_reasons'])


def test_missing_files_are_reported_not_inferred(tmp_path):
    empty = tmp_path / 'maa_empty'
    empty.mkdir()
    summary = evidence.summarize_run(empty)
    assert summary['chain_verified'] is False
    assert summary['notes']
    assert summary['business_verified'] is False


def test_evidence_for_pretty_printed_output(tmp_path):
    run = _write_run(tmp_path)
    pretty = json.dumps({'run_dir': str(run)}, indent=2)
    summary = evidence.evidence_for_output('noise\n' + pretty)
    assert summary['run_id'] == run.name


def test_evidence_for_output_missing_json():
    assert evidence.evidence_for_output('no json') is None
