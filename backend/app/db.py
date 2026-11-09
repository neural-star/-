import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def now():
    return datetime.now(timezone.utc).isoformat()


def uid():
    return uuid4().hex


def dumps(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


DEFAULTS = {'minimum': 40, 'category_minimum': 8, 'quality': 1.0, 'improvement': 0.02, 'interval_days': 7}


@contextmanager
def connect(workspace='real'):
    if workspace not in ('real', 'demo'):
        raise ValueError('Unknown workspace')
    root = Path(os.environ.get('NI_DATA_DIR', '.data')).resolve()
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / f'{workspace}.sqlite', timeout=30)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('PRAGMA journal_mode=WAL')
    db.executescript('''
    CREATE TABLE IF NOT EXISTS records (
      kind TEXT NOT NULL, id TEXT NOT NULL, data TEXT NOT NULL,
      PRIMARY KEY(kind,id));
    CREATE TABLE IF NOT EXISTS predictions (
      id TEXT PRIMARY KEY, data TEXT NOT NULL);
    CREATE TRIGGER IF NOT EXISTS predictions_no_update BEFORE UPDATE ON predictions
      BEGIN SELECT RAISE(ABORT, 'immutable prediction'); END;
    CREATE TRIGGER IF NOT EXISTS predictions_no_delete BEFORE DELETE ON predictions
      BEGIN SELECT RAISE(ABORT, 'immutable prediction'); END;
    CREATE TABLE IF NOT EXISTS prices (
      symbol TEXT NOT NULL, session TEXT NOT NULL, close REAL NOT NULL CHECK(close>0),
      volume REAL, adjusted INTEGER NOT NULL, source TEXT NOT NULL,
      available_at TEXT NOT NULL, PRIMARY KEY(symbol,session));
    ''')
    try:
        yield db
        db.commit()
    finally:
        db.close()


def get(db, kind, id, default=None):
    row = db.execute('SELECT data FROM records WHERE kind=? AND id=?', (kind, id)).fetchone()
    return json.loads(row[0]) if row else default


def all_records(db, kind):
    return [json.loads(row[0]) for row in db.execute('SELECT data FROM records WHERE kind=? ORDER BY rowid', (kind,))]


def put(db, kind, id, data):
    db.execute('INSERT INTO records VALUES(?,?,?) ON CONFLICT(kind,id) DO UPDATE SET data=excluded.data', (kind, id, dumps(data)))


def settings(db):
    return {**DEFAULTS, **get(db, 'settings', 'main', {})}


def notify(db, title, link):
    id = uid()
    put(db, 'notifications', id, {'id': id, 'title': title, 'link': link, 'created_at': now(), 'read': False})
