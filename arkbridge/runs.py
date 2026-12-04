"""JSON run/evidence records shared by craft, flow, maa-runner and workflow.

Two tiny helpers, kept dependency-free so every module can persist a record:

* :func:`write_report` — atomically write a JSON document to an explicit path
* :func:`read_run` — read ``<output_dir>/<run_id>/report.json`` for a config

The richer agent-facing ledger (states / resume / finish) lives in
:mod:`arkbridge.ledger`; this module stays the low-level primitive the rest of
the toolchain already imports.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

_RUN_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{2,80}')


def write_report(path, data) -> Path:
    """Atomically write ``data`` as UTF-8 JSON to ``path``; return the path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    os.replace(tmp, path)
    return path


def report_path(config, run_id: str) -> Path:
    """Resolve ``<output_dir>/<run_id>/report.json`` with a path-traversal guard."""
    if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
        raise ValueError('Invalid run ID')
    return Path(config.output_dir) / run_id / 'report.json'


def read_run(config, run_id: str) -> dict:
    """Read the report of a run created by craft / flow / maa-runner / workflow.

    Most modules write ``report.json``; MaaCore runs write ``result.json``.
    """
    base = Path(config.output_dir) / run_id
    if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
        raise ValueError('Invalid run ID')
    for name in ('report.json', 'result.json'):
        candidate = base / name
        if candidate.is_file():
            return json.loads(candidate.read_text(encoding='utf-8-sig'))
    raise FileNotFoundError(f'no report.json/result.json in {base}')
