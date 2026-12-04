"""Export operation evidence into datasets for RAG ingestion and SFT review.

Two families of artifacts are produced under `data/dataset/`:
- `rag_chunks.jsonl`: deterministic facts harvested from tap-verified action
  records and the task evidence store. These are operator-verified or
  tool-emitted facts and are safe corpus material as-is.
- `sft_samples.jsonl`: sanitized tool-loop transcripts from `ask` traces.
  Every trace carries the gate flags written by `trace.save_trace`
  (`human_reviewed`, `training_ready`), so by default only traces marked
  `human_reviewed=True` become SFT samples; `--all` (include_unreviewed)
  additionally exports unreviewed traces explicitly labelled with
  `review_status: unreviewed` as candidates only — never silent training
  material.

Nothing here writes into the read-only `arknights-dataset`; secrets, raw
provider reasoning and inline base64 images are excluded throughout.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import time
import uuid

from .state import StateStore

ACTION_SCHEMA = 'arkbridge.dataset.export.v1'


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _line(record: dict) -> str:
    return json.dumps(record, ensure_ascii=False, allow_nan=False)


REDACTED_KEYS = frozenset({'reasoning_content', 'reasoning'})


def _sanitize(value):
    """Defense in depth: strip provider reasoning payloads again on export."""
    if isinstance(value, dict):
        return {key: _sanitize(item) for key, item in value.items()
                if key not in REDACTED_KEYS}
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    return value


def _action_chunk(record: dict, path: Path) -> dict | None:
    if record.get('kind') != 'tap_verified':
        return None
    before = record.get('observation_before') or {}
    after = record.get('observation_after') or {}
    anchor = record.get('anchor')
    check = record.get('identity_check') or {}
    coordinates = record.get('coordinates') or []
    text = (
        f"操作记录 kind=tap_verified：参照观察 {record.get('observation_id')}，"
        f"guest 像素 ({coordinates[0]},{coordinates[1]})，"
        f"输入编码 input_kind={record.get('input_kind')}，目的：{record.get('reason')}。"
        f"单击前重截屏并校验页面同一性（method={check.get('method')}，"
        f"identity_ok={check.get('identity_ok')}，target_ratio={check.get('target_ratio')}"
        + (f"，anchor_box={anchor}" if anchor else "")
        + f"），结果 status={record.get('status')}，executed={record.get('executed')}，"
        f"前置截图 {before.get('observation_id')}，后置截图 {after.get('observation_id')}。"
        f"实测编码事实：本游戏忽略普通来源 input tap 与短时 swipe 编码，"
        f"input touchscreen tap 对 UI 有效；任务列表在当日奖励已领完时显示灰印章"
        f"且按钮无响应属正常（04:00 游戏日刷新重置）。"
    )
    return {'schema': ACTION_SCHEMA, 'kind': 'rag_chunk',
            'chunk_type': 'verified_action',
            'id': 'act_' + uuid.uuid5(uuid.NAMESPACE_URL, str(path)).hex[:16],
            'title': f"tap_verified {record.get('status')}",
            'text': text, 'created_at': record.get('created_at'),
            'executed': record.get('executed'), 'input_kind': record.get('input_kind'),
            'coordinates': coordinates, 'anchor': list(anchor) if anchor else None,
            'observation_before': before, 'observation_after': after,
            'reason': record.get('reason'),
            'source_path': str(path), 'source_path_sha256': _sha256(path)}


def _state_chunk(config) -> list:
    store = StateStore(config.output_dir / 'state.sqlite', timezone=config.timezone,
                       reset_hour=config.reset_hour)
    chunks = []
    day = store.game_day()
    tasks = store.list_tasks(config.server, day)
    text = f"游戏日 {day} 的本地证据任务状态："
    details = []
    for row in tasks:
        evidence = row.get('evidence')
        details.append(f"{row['task_id']}={row['status']}，证据={json.dumps(evidence, ensure_ascii=False)}")
    text += ('；'.join(details) + '。') if details else ' 无记录（未知，不代表完成或未执行）。'
    chunks.append({'schema': ACTION_SCHEMA, 'kind': 'rag_chunk',
                   'chunk_type': 'state_evidence', 'id': 'state_' + day.replace('-', ''),
                   'title': f'游戏日 {day} 任务证据摘要', 'text': text,
                   'server': config.server, 'game_day': day, 'rows': tasks,
                   'note': '本地记录仅表示预览/执行发生；无证据支持的 completed 不存在'})
    return chunks


def _review_verdicts(out: Path) -> dict:
    path = out / 'review.json'
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def export_dataset(config, *, sft=True, rag=True, include_unreviewed=False,
                   output_dir=None) -> dict:
    out = Path(output_dir).resolve() if output_dir else config.output_dir.parent / 'dataset'
    out.mkdir(parents=True, exist_ok=True)
    result = {'schema': ACTION_SCHEMA,
              'generated_at': time.time(),
              'output_dir': str(out),
              'sft_included_unreviewed': bool(include_unreviewed),
              'files': {}}

    if rag:
        actions_path = out / 'rag_chunks.jsonl'
        chunks = _state_chunk(config)
        actions_dir = config.output_dir / 'actions'
        for path in sorted(actions_dir.glob('*.json')):
            try:
                record = json.loads(path.read_text(encoding='utf-8'))
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            chunk = _action_chunk(record, path)
            if chunk:
                chunks.append(chunk)
        actions_path.write_text('\n'.join(_line(c) for c in chunks) + ('\n' if chunks else ''),
                                encoding='utf-8')
        result['files']['rag_chunks'] = {'path': str(actions_path), 'rows': len(chunks),
                                         'sha256': _sha256(actions_path)}

    if sft:
        sft_path = out / 'sft_samples.jsonl'
        verdicts = _review_verdicts(out)
        samples = []
        rejected = []
        traces_dir = config.output_dir / 'traces'
        for path in sorted(traces_dir.glob('*.json')):
            try:
                record = json.loads(path.read_text(encoding='utf-8'))
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            if not isinstance(record, dict) or record.get('schema') != 'arkbridge.trace.v1':
                continue
            sample_id = 'sft_' + path.stem
            verdict = verdicts.get(sample_id) or verdicts.get(path.stem)
            if isinstance(verdict, dict) and verdict.get('verdict') == 'rejected':
                rejected.append(sample_id)
                continue
            reviewed = bool(record.get('human_reviewed')) or bool(
                isinstance(verdict, dict) and verdict.get('verdict') == 'approved')
            if not reviewed and not include_unreviewed:
                continue
            run = record.get('result') or {}
            samples.append({
                'schema': ACTION_SCHEMA, 'kind': 'sft_sample',
                'id': sample_id,
                'review_status': 'approved' if reviewed else 'unreviewed',
                'training_ready': reviewed,
                'review_note': verdict.get('note') if isinstance(verdict, dict) else None,
                'run_status': run.get('status'), 'executed': bool(run.get('executed', False)),
                'task': _first_user_text(run.get('messages') or []),
                'messages': _sanitize(run.get('messages') or []),
                'source_path': str(path), 'source_path_sha256': _sha256(path),
                'notice': record.get('notice'),
            })
        sft_path.write_text('\n'.join(_line(s) for s in samples) + ('\n' if samples else ''),
                            encoding='utf-8')
        result['files']['sft_samples'] = {'path': str(sft_path), 'rows': len(samples),
                                          'rejected': rejected,
                                          'sha256': _sha256(sft_path)}

    manifest = dict(result)
    manifest['gate_notice'] = ('RAG 块为操作者验证/工具产生的事实；SFT 样本尊重 trace 的 human_reviewed 审核门，'
                               'unreviewed 样本仅在 --all 时以 review_status=unreviewed 导出为候选，'
                               '须经人工复核标记 approved 后才可进入训练管线。')
    manifest_path = out / 'manifest.json'
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False),
                             encoding='utf-8')
    result['manifest'] = str(manifest_path)
    return result


def _first_user_text(messages: list) -> str:
    for message in messages:
        if message.get('role') == 'user':
            content = message.get('content')
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                texts = [part.get('text', '') for part in content
                         if isinstance(part, dict) and part.get('type') == 'text']
                if texts:
                    return texts[0]
    return ''
