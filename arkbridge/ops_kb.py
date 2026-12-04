"""Operator knowledge base: a small local FTS5 index of verified operation facts.

Distinct from the read-only arknights-dataset index: this one holds only facts
this bridge itself produced or verified (tap evidence narratives, page anchor
coordinates, input-encoding rules, operator status, funded material plans).
The model reaches it through the read-only `search_ops` tool so decisions can
be grounded without a fresh screenshot for every step.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sqlite3

from .dataset_export import _sha256  # reuse hashing helper

SCHEMA = 'arkbridge.ops_kb.v1'


class OpsKB:
    """Build/refresh and query the local operations knowledge index."""

    def __init__(self, index_path: str | Path):
        self.path = Path(index_path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _connection(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.execute('PRAGMA journal_mode=WAL')
        return db

    def rebuild(self, sources: list[Path]) -> dict:
        """Recreate the index from JSONL chunk files and JSON fact files."""
        chunks: list[dict] = []
        for source in sources:
            source = Path(source)
            if not source.is_file():
                continue
            if source.suffix == '.jsonl':
                for line in source.read_text(encoding='utf-8').splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(record, dict) and record.get('text'):
                        chunks.append(self._chunk(record, source))
            elif source.suffix == '.json':
                try:
                    record = json.loads(source.read_text(encoding='utf-8'))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                if isinstance(record, dict) and isinstance(record.get('facts'), list):
                    for fact in record['facts']:
                        if isinstance(fact, dict) and fact.get('text'):
                            chunks.append(self._chunk(fact, source))
                elif isinstance(record, dict):
                    chunks.append(self._chunk(self._fact_to_text(record, source), source))
        db = self._connection()
        try:
            db.execute('DROP TABLE IF EXISTS ops_fts')
            db.execute('DROP TABLE IF EXISTS ops')
            db.execute('''CREATE TABLE ops (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, text TEXT NOT NULL,
                tags TEXT NOT NULL, source TEXT NOT NULL,
                source_sha256 TEXT NOT NULL, created_at REAL)''')
            db.execute('''CREATE VIRTUAL TABLE ops_fts USING fts5(
                title, text, tags, content='ops', content_rowid='rowid',
                tokenize='unicode61 remove_diacritics 2')''')
            db.executemany(
                'INSERT INTO ops(id,title,text,tags,source,source_sha256,created_at) VALUES(?,?,?,?,?,?,?)',
                [(c['id'], c['title'], c['text'], c['tags'], c['source'],
                  c.get('source_sha256', ''), c.get('created_at')) for c in chunks])
            db.execute("INSERT INTO ops_fts(ops_fts) VALUES('rebuild')")
            db.commit()
        finally:
            db.close()
        return {'schema': SCHEMA, 'index': str(self.path), 'chunks': len(chunks)}

    @staticmethod
    def _chunk(record: dict, source: Path) -> dict:
        text = str(record.get('text') or '')
        title = str(record.get('title') or record.get('chunk_type') or source.stem)
        tags = record.get('tags') or record.get('chunk_type') or 'ops'
        if not isinstance(tags, str):
            tags = ' '.join(str(t) for t in tags)
        created = record.get('created_at')
        return {'id': str(record.get('id') or 'ops_' + hashlib.sha256(
            (str(source) + text[:80]).encode()).hexdigest()[:16]),
            'title': title, 'text': text, 'tags': tags,
            'source': str(source), 'source_sha256': _sha256(source) if source.exists() else '',
            'created_at': created if isinstance(created, (int, float)) else None}

    @staticmethod
    def _fact_to_text(record: dict, source: Path) -> dict:
        name = source.stem
        parts = [f"事实档案 {name}（{source.name}）："]
        if name.startswith('plan'):
            parts.append("内容为干员专精材料缺口与工坊合成链计划（required=阶段材料需求，"
                         "crafts=工坊合成批次，leaf_shortages=不可合成缺口，can_fund_plan=库存是否够用）。")
        for key, value in record.items():
            if key in ('schema',):
                continue
            parts.append(f"{key}={json.dumps(value, ensure_ascii=False)}")
        return {'text': '；'.join(parts) + '。', 'title': name, 'tags': 'fact ' + name}

    def search(self, query: str, limit: int = 3) -> list:
        """Term-OR retrieval with match-count scoring; robust for CJK where
        the default FTS5 tokenizer does not segment Chinese."""
        if not isinstance(query, str) or not query.strip():
            raise ValueError('query must be nonempty text')
        if type(limit) is not int or not 1 <= limit <= 20:
            raise ValueError('limit must be an integer in 1..20')
        if not self.path.is_file():
            raise FileNotFoundError('ops index missing; run rebuild first')
        terms = self._like_terms(query)
        if not terms:
            raise ValueError('query produced no searchable terms')
        db = self._connection()
        try:
            scored = []
            rows = db.execute('SELECT id, title, text, tags, source FROM ops').fetchall()
            for row in rows:
                title, text, tags = row[1].lower(), row[2].lower(), row[3].lower()
                score = 0.0
                for term in terms:
                    term = term.lower()
                    hit = 0.0
                    if term in title:
                        hit += 2.0
                    if term in tags:
                        hit += 1.5
                    if term in text:
                        hit += 1.0
                    score += hit / 4.5
                if score:
                    scored.append((score, row))
            scored.sort(key=lambda pair: -pair[0])
            return [{'id': row[0], 'title': row[1], 'text': row[2], 'tags': row[3],
                     'source': row[4], 'score': round(score / len(terms), 3)}
                    for score, row in scored[:limit]]
        finally:
            db.close()

    @staticmethod
    def _like_terms(query: str) -> list:
        terms = re.findall(r'[\x80-\uffff]+|[a-zA-Z0-9]{2,}', query)
        return terms or [query.strip()]

    @staticmethod
    def _fts_query(query: str) -> str:
        if re.fullmatch(r'[\w\x80-\uffff "\-^*():]+', query):
            return query
        return ' AND '.join(re.findall(r'[\w\x80-\uffff]+', query))
