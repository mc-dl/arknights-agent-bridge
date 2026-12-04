"""Read a sealed Depot callback; never infer missing items are zero."""
import hashlib
import json
from pathlib import Path


def extract_inventory(run_dir):
    root = Path(run_dir).resolve()
    result_path = root / 'result.json'
    result = json.loads(result_path.read_text(encoding='utf-8'))
    if (result.get('module') != 'inventory' or result.get('chain_completed') is not True
            or result.get('executed') is not True or result.get('worker_exit_code') != 0
            or result.get('callbacks_dropped', 0)):
        raise ValueError('Successful, fully logged, exited inventory worker required')
    callback_path = root / 'callbacks.jsonl'
    payload = callback_path.read_bytes()
    counts = None
    captured_at = None
    for line in payload.decode('utf-8').splitlines():
        row = json.loads(line)
        if row.get('details_truncated') or row.get('message') != 20003:
            continue
        detail = json.loads(row['details_json_excerpt'])
        if detail.get('what') != 'DepotInfo' or detail.get('taskchain') != 'Depot':
            continue
        values = detail.get('details', {})
        if values.get('done') is not True:
            continue
        candidate = json.loads(values['data'])
        if not isinstance(candidate, dict) or not candidate or any(
                not isinstance(key, str) or not key or type(value) is not int or value < 0
                for key, value in candidate.items()):
            raise ValueError('Invalid inventory item counts')
        if counts is not None and counts != candidate:
            raise ValueError('Conflicting complete inventory snapshots')
        counts, captured_at = candidate, row.get('at')
    if counts is None:
        raise ValueError('No complete, untruncated DepotInfo snapshot')
    return dict(counts=counts, item_types=len(counts), captured_at=captured_at,
                source_run_dir=str(root), callback_sha256=hashlib.sha256(payload).hexdigest(),
                account_counts_manually_verified=False,
                missing_items='unknown; not equivalent to zero',
                scope='MAA-recognized snapshot; may become stale after any game action')


def export_inventory(run_dir):
    snapshot = extract_inventory(run_dir)
    root = Path(run_dir).resolve()
    for name, value in [('inventory.counts.json', snapshot['counts']), ('inventory.snapshot.json', snapshot)]:
        (root / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    return dict(snapshot, counts_path=str(root / 'inventory.counts.json'),
                snapshot_path=str(root / 'inventory.snapshot.json'))
