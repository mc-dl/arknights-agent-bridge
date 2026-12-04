"""Transactional daily-task evidence, partitioned by server and game day."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone as datetime_timezone
import json
import math
from pathlib import Path
import sqlite3
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class StateStore:
    def __init__(self, path: str | Path, timezone: str = 'Asia/Shanghai', reset_hour: int = 4):
        if type(reset_hour) is not int or not 0 <= reset_hour <= 23:
            raise ValueError('reset_hour must be an integer 0..23')
        self.path = Path(path).resolve()
        self.reset_hour = reset_hour
        try:
            self.timezone = ZoneInfo(timezone)
        except ZoneInfoNotFoundError:
            # Windows Python does not always bundle IANA data. Shanghai has a
            # constant UTC+8 offset for the supported modern game dates.
            if timezone != 'Asia/Shanghai':
                raise ValueError('Timezone unavailable; install IANA tzdata or use Asia/Shanghai') from None
            self.timezone = datetime_timezone(timedelta(hours=8), 'Asia/Shanghai')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = self._connection()
        try:
            db.execute('''CREATE TABLE IF NOT EXISTS tasks (
                server TEXT NOT NULL, game_day TEXT NOT NULL, task_id TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('pending','running','complete','blocked')),
                evidence TEXT NOT NULL, updated_at REAL NOT NULL,
                PRIMARY KEY(server, game_day, task_id))''')
            db.commit()
        finally:
            db.close()

    def _connection(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def game_day(self, now: datetime | float | None = None) -> str:
        if now is None:
            now = datetime.now(datetime_timezone.utc)
        elif isinstance(now, (int, float)):
            now = datetime.fromtimestamp(now, datetime_timezone.utc)
        if not isinstance(now, datetime) or now.tzinfo is None:
            raise ValueError('An aware datetime or epoch timestamp is required')
        return (now.astimezone(self.timezone) - timedelta(hours=self.reset_hour)).date().isoformat()

    @staticmethod
    def _key(server: str, game_day: str, task_id: str) -> tuple[str,str,str]:
        if not all(isinstance(value,str) and value.strip() for value in (server,game_day,task_id)):
            raise ValueError('server, game_day and task_id must be non-empty strings')
        if datetime.strptime(game_day,'%Y-%m-%d').date().isoformat() != game_day:
            raise ValueError('game_day must be YYYY-MM-DD')
        return server, game_day, task_id

    @staticmethod
    def _record(row) -> dict | None:
        if row is None:
            return None
        result = dict(row)
        result['evidence'] = json.loads(result['evidence'])
        return result

    def get(self, server: str, game_day: str, task_id: str) -> dict | None:
        key = self._key(server, game_day, task_id)
        db = self._connection()
        try:
            return self._record(db.execute('SELECT * FROM tasks WHERE server=? AND game_day=? AND task_id=?',key).fetchone())
        finally:
            db.close()

    def update(self, server: str, game_day: str, task_id: str, status: str,
               evidence: dict | list | None = None, *, updated_at: float | None = None,
               reset: bool = False) -> dict:
        key = self._key(server, game_day, task_id)
        if status not in {'pending','running','complete','blocked'}:
            raise ValueError('Unknown task status')
        if evidence is None:
            evidence = {}
        if not isinstance(evidence,(dict,list)):
            raise ValueError('Evidence must be a JSON object or list')
        if status == 'complete' and not evidence:
            raise ValueError('Completion requires non-empty evidence')
        evidence_json = json.dumps(evidence, ensure_ascii=False, allow_nan=False)
        timestamp = time.time() if updated_at is None else float(updated_at)
        if not math.isfinite(timestamp):
            raise ValueError('Timestamp must be finite')
        db = self._connection()
        try:
            db.execute('BEGIN IMMEDIATE')
            old = db.execute('SELECT * FROM tasks WHERE server=? AND game_day=? AND task_id=?',key).fetchone()
            if old:
                if timestamp <= old['updated_at']:
                    raise ValueError('Stale timestamp cannot overwrite task evidence')
                if old['status'] == 'complete' and status != 'complete' and not reset:
                    raise ValueError('Completed task requires an explicit reset before rerun')
            db.execute('''INSERT INTO tasks(server,game_day,task_id,status,evidence,updated_at)
                VALUES(?,?,?,?,?,?) ON CONFLICT(server,game_day,task_id) DO UPDATE SET
                status=excluded.status,evidence=excluded.evidence,updated_at=excluded.updated_at''',
                       (*key,status,evidence_json,timestamp))
            db.commit()
            return {'server':server,'game_day':game_day,'task_id':task_id,'status':status,
                    'evidence':json.loads(evidence_json),'updated_at':timestamp}
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def list_tasks(self, server: str, game_day: str) -> list[dict]:
        self._key(server, game_day, '_list')
        db = self._connection()
        try:
            return [self._record(row) for row in db.execute(
                'SELECT * FROM tasks WHERE server=? AND game_day=? ORDER BY task_id',
                (server,game_day)).fetchall()]
        finally:
            db.close()
