"""Briefing drops aggregation tests (offline, no device)."""
import json
import time
from pathlib import Path

from arkbridge.briefing import _aggregate_drops


def _run_with_drops(root: Path, name: str, items: list) -> Path:
    run = root / name
    (run / 'artifacts').mkdir(parents=True, exist_ok=True)
    (run / 'artifacts' / 'drops.json').write_text(
        json.dumps(items, ensure_ascii=False), encoding='utf-8')
    return run


def test_aggregate_sums_today_only(tmp_path):
    _run_with_drops(tmp_path, 'run_a', [
        {'item': '龙门币', 'quantity': 252},
        {'item': '探测器', 'quantity': 21},
    ])
    _run_with_drops(tmp_path, 'run_b', [
        {'item': '龙门币', 'quantity': 100},
        {'bad': True},
    ])
    old = _run_with_drops(tmp_path, 'run_old', [{'item': '龙门币', 'quantity': 1}])
    old_time = time.time() - 86400
    (old / 'artifacts' / 'drops.json').touch()
    import os
    os.utime(old / 'artifacts' / 'drops.json', (old_time, old_time))

    totals, runs, by_stage = _aggregate_drops(tmp_path, time.time() - 3600)
    assert runs == 2
    assert totals == {'龙门币': 352, '探测器': 21}


def test_aggregate_ignores_missing_and_bad(tmp_path):
    _run_with_drops(tmp_path, 'run_c', [])
    totals, runs, by_stage = _aggregate_drops(tmp_path, 0)
    assert totals == {}
    assert runs == 0


def test_aggregate_groups_by_stage(tmp_path):
    run = tmp_path / 'run_x'
    (run / 'artifacts').mkdir(parents=True)
    (run / 'artifacts' / 'drops.json').write_text(
        json.dumps([{'item': '龙门币', 'quantity': 10}], ensure_ascii=False), encoding='utf-8')
    (run / 'artifacts' / 'stdout.log').write_text(
        json.dumps({'params': {'stage': 'OS-8'}}), encoding='utf-8')
    totals, runs, by_stage = _aggregate_drops(tmp_path, 0)
    assert runs == 1
    assert by_stage['OS-8']['龙门币'] == 10


def test_briefing_reports_preferred_stage(monkeypatch):
    from arkbridge import briefing as B

    monkeypatch.setattr(B, '_aggregate_drops',
                        lambda *a, **k: ({'糖组': 3}, 2, {'OS-7': {'糖组': 3}}))
    out = B.briefing()
    summary = out['drops_today']
    assert summary['by_stage']['OS-7'] == {'糖组': 3}
    assert summary['preferred_stage'] == 'OS-7'
    assert summary['preferred_items'] == {'糖组': 3}


def test_aggregate_drops_normalizes_mojibake_by_item_id(tmp_path):
    run = tmp_path / 'run1'
    (run / 'artifacts').mkdir(parents=True)
    (run / 'artifacts' / 'drops.json').write_text(
        '[{"item": "\ufffd\ufffd\ufffd", "itemId": "4001", "quantity": 252}]',
        encoding='utf-8')
    from arkbridge.briefing import _aggregate_drops

    totals, runs, _ = _aggregate_drops(tmp_path, 0)
    assert runs == 1
    assert totals == {'龙门币': 252}


def test_aggregate_drops_collapses_aliases_by_item_id(tmp_path):
    run = tmp_path / 'run1'
    (run / 'artifacts').mkdir(parents=True)
    payload = (
        '[{"item": "\u9f99\u95e8\u5e01", "itemId": "4001", "quantity": 100},'
        ' {"item": "LMD", "itemId": "4001", "quantity": 50}]'
    )
    (run / 'artifacts' / 'drops.json').write_text(payload, encoding='utf-8')
    from arkbridge.briefing import _aggregate_drops

    totals, _, _ = _aggregate_drops(tmp_path, 0)
    assert totals == {'\u9f99\u95e8\u5e01': 150}


def test_day_start_is_local_4am():
    from datetime import datetime

    from arkbridge.briefing import _day_start

    start = _day_start()
    local = datetime.fromtimestamp(start)
    assert (local.hour, local.minute, local.second) == (4, 0, 0)
    assert start <= datetime.now().timestamp()


def test_briefing_uses_config_output_dir(tmp_path, monkeypatch):
    import json as _json

    from arkbridge import briefing as B

    runs = tmp_path / 'runs'
    runs.mkdir()
    cfg = tmp_path / 'config.json'
    cfg.write_text(_json.dumps({'output_dir': str(runs)}), encoding='utf-8')

    seen = {}

    def fake_agg(root_arg, _day):
        seen['root'] = root_arg
        return {}, 0, {}

    monkeypatch.setattr(B, '_aggregate_drops', fake_agg)
    B.briefing(cfg)
    assert Path(seen['root']) == runs
