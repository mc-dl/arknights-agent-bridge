"""Save inspectable tool transcripts, not private provider reasoning or duplicated images."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import uuid


def _public(value):
    if isinstance(value, dict):
        return {key: _public(item) for key, item in value.items() if key not in ('reasoning_content', 'reasoning')}
    if isinstance(value, list):
        return [_public(item) for item in value]
    if isinstance(value, str) and value.startswith('data:image/'):
        return {'image_payload_sha256': hashlib.sha256(value.encode()).hexdigest(), 'payload_omitted': True}
    return value


def save_trace(directory: Path, result: dict, timings: list) -> Path:
    directory = Path(directory) / 'traces'
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '_' + uuid.uuid4().hex[:8] + '.json')
    record = {'schema': 'arkbridge.trace.v1', 'created_at': datetime.now(timezone.utc).isoformat(),
              'training_ready': False, 'human_reviewed': False,
              'notice': 'Observation/planning trace; no verified action/reward labels. Review before SFT; not an RL rollout.',
              'result': _public(result), 'tool_timings': timings}
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    return path
