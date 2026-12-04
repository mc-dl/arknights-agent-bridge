"""Long-term memory tests: idempotency, levels, recall order, snapshots."""
import json

from arkbridge import memory


def test_record_outcome_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, 'MEMORY_DIR', tmp_path)
    monkeypatch.setattr(memory, 'OUTCOMES', tmp_path / 'outcomes.jsonl')
    first = memory.record_outcome(run_id='r1', task='maa-inventory', state='succeeded',
                                  elapsed=1.0, evidence={'chain_verified': True})
    second = memory.record_outcome(run_id='r1', task='maa-inventory', state='succeeded',
                                   elapsed=2.0, evidence={'chain_verified': True})
    assert first['level'] == 'L1'
    assert second == first
    assert len(memory._read_outcomes()) == 1


def test_levels(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, 'MEMORY_DIR', tmp_path)
    monkeypatch.setattr(memory, 'OUTCOMES', tmp_path / 'outcomes.jsonl')
    memory.record_outcome(run_id='a', task='x', state='succeeded', elapsed=1,
                          evidence={'chain_verified': True})
    memory.record_outcome(run_id='b', task='x', state='succeeded', elapsed=1,
                          evidence={'chain_verified': True, 'business_verified': True})
    memory.record_outcome(run_id='c', task='x', state='needs_review', elapsed=1)
    rows = memory.recall('x', limit=3)
    assert [row['level'] for row in rows] == ['L2', 'L1', 'L3']


def test_recall_filters_by_task(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, 'MEMORY_DIR', tmp_path)
    monkeypatch.setattr(memory, 'OUTCOMES', tmp_path / 'outcomes.jsonl')
    memory.record_outcome(run_id='a', task='maa-inventory', state='succeeded', elapsed=1)
    memory.record_outcome(run_id='b', task='maa-fight', state='succeeded', elapsed=1)
    assert [row['task'] for row in memory.recall('maa-fight')] == ['maa-fight']


def test_inventory_snapshot_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, 'MEMORY_DIR', tmp_path)
    monkeypatch.setattr(memory, 'INVENTORY', tmp_path / 'inventory.json')
    memory.record_inventory(run_id='r1', evidence={'chain_verified': True})
    snapshot = memory.inventory_snapshot()
    assert snapshot['run_id'] == 'r1'
    assert snapshot['chain_verified'] is True


def test_profile_defaults_and_merge(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, 'MEMORY_DIR', tmp_path)
    monkeypatch.setattr(memory, 'PROFILE', tmp_path / 'profile.json')
    profile = memory.load_profile()
    assert profile['preferred_event_stage'] == 'OS-7'
    merged = memory.save_profile({'sanity_potion_daily_limit': 3})
    assert merged['sanity_potion_daily_limit'] == 3


def test_truthy_strings_never_raise_level():
    assert memory.level_for('succeeded', {'chain_verified': True,
                                          'business_verified': 'false'}) == 'L1'
    assert memory.level_for('succeeded', {'chain_verified': 'true'}) == 'L3'
    assert memory.level_for('succeeded', {'business_verified': True}) == 'L3'


def test_recall_split_never_fills_recommendations(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, 'MEMORY_DIR', tmp_path)
    monkeypatch.setattr(memory, 'OUTCOMES', tmp_path / 'outcomes.jsonl')
    memory.record_outcome(run_id='a', task='x', state='succeeded', elapsed=1,
                          evidence={'chain_verified': True})
    memory.record_outcome(run_id='b', task='x', state='needs_review', elapsed=1)
    split = memory.recall_split('x')
    assert split['recommendations'] == []
    assert split['observations']
    assert split['warnings']


def test_expired_inventory_snapshot_is_flagged(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, 'MEMORY_DIR', tmp_path)
    monkeypatch.setattr(memory, 'INVENTORY', tmp_path / 'inventory.json')
    memory.record_inventory(run_id='r1', evidence={'chain_verified': True})
    data = memory.inventory_snapshot()
    assert data['payload_ok'] is False
    assert data['scope'] == 'scan-meta'
    stored = json.loads((tmp_path / 'inventory.json').read_text(encoding='utf-8'))
    stored['expires_epoch'] = 0
    (tmp_path / 'inventory.json').write_text(json.dumps(stored), encoding='utf-8')
    assert memory.inventory_snapshot()['fresh'] is False


def test_recall_scope_filters_stage(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, 'MEMORY_DIR', tmp_path)
    monkeypatch.setattr(memory, 'OUTCOMES', tmp_path / 'outcomes.jsonl')
    memory.record_outcome(run_id='a', task='maa-fight', state='succeeded', elapsed=1,
                          params={'stage': 'OS-8'},
                          evidence={'chain_verified': True, 'business_verified': True})
    memory.record_outcome(run_id='b', task='maa-fight', state='succeeded', elapsed=1,
                          params={'stage': 'OS-7'},
                          evidence={'chain_verified': True, 'business_verified': True})
    split = memory.recall_split('maa-fight', scope={'stage': 'OS-8'})
    assert [row['run_id'] for row in split['recommendations']] == ['a']


def test_recall_scope_filters_serial(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, 'MEMORY_DIR', tmp_path)
    monkeypatch.setattr(memory, 'OUTCOMES', tmp_path / 'outcomes.jsonl')
    memory.record_outcome(run_id='a', task='maa-inventory', state='succeeded', elapsed=1,
                          evidence={'chain_verified': True}, scope={'serial': 'emulator-5554'})
    memory.record_outcome(run_id='b', task='maa-inventory', state='succeeded', elapsed=1,
                          evidence={'chain_verified': True}, scope={'serial': 'emulator-9999'})
    split = memory.recall_split('maa-inventory', scope={'serial': 'emulator-5554'})
    assert [row['run_id'] for row in split['observations']] == ['a']


def test_record_outcome_keeps_settlement_scope(tmp_path, monkeypatch):
    from arkbridge import memory
    monkeypatch.setattr(memory, 'MEMORY_DIR', tmp_path)
    monkeypatch.setattr(memory, 'OUTCOMES', tmp_path / 'outcomes.jsonl')
    record = memory.record_outcome(
        run_id='run_demo', task='maa-fight', state='succeeded', elapsed=150.0,
        params={'stage': 'OS-8', 'times': 1},
        evidence={'chain_verified': True, 'business_verified': True,
                  'settlement': {'status': 'full_clear', 'stars': 3,
                                 'scope': 'settlement_page'}},
        note='verified')
    assert record['level'] == 'L2'
    assert record['scope']['settlement_scope'] == 'settlement_page'
    assert record['settlement'] == {'status': 'full_clear', 'stars': 3}


def test_parse_depot_items(tmp_path):
    import json

    from arkbridge.memory import parse_depot_items

    payload = {'class': 'asst::DepotRecognitionTask',
               'details': {'data': json.dumps({'2001': 3600, '30073': 212})}}
    lines = [
        json.dumps({'message': 20003, 'subtask': 'DepotRecognitionTask',
                    'details_json_excerpt': json.dumps(payload, ensure_ascii=False)}),
        json.dumps({'message': 20003, 'subtask': 'DepotRecognitionTask',
                    'details_json_excerpt': json.dumps(
                        {'class': 'asst::DepotRecognitionTask',
                         'details': {'data': json.dumps({'2001': 3580, '30073': 212})}},
                        ensure_ascii=False)}),
    ]
    path = tmp_path / 'callbacks.jsonl'
    path.write_text('\n'.join(lines), encoding='utf-8')
    items = parse_depot_items(path)
    assert items == {'2001': 3580, '30073': 212}
    assert parse_depot_items(tmp_path / 'missing.jsonl') == {}


def test_parse_depot_items_ignores_malformed(tmp_path):
    from arkbridge.memory import parse_depot_items

    path = tmp_path / 'callbacks.jsonl'
    path.write_text(
        'not json\n'
        '{"message": 20002, "subtask": "DepotRecognitionTask"}\n'
        '{"message": 20003, "subtask": "DepotRecognitionTask", '
        '"details_json_excerpt": "{bad json"}\n',
        encoding='utf-8')
    assert parse_depot_items(path) == {}
