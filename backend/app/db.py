import hashlib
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
    migrate(db, workspace)
    previous = get(db, 'meta', 'workspace')
    if previous and previous != workspace:
        db.close()
        raise ValueError('DBのワークスペースが一致しません')
    if not previous:
        put(db, 'meta', 'workspace', workspace)
        db.commit()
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


def migrate(db, workspace):
    """Additive migration: retain existing predictions and mark legacy knowledge honestly."""
    version = db.execute('PRAGMA user_version').fetchone()[0]
    if version > 1:
        raise ValueError('このDBはより新しいアプリ版で作成されています')
    db.executescript('''
    CREATE TABLE IF NOT EXISTS news_versions (
      id TEXT PRIMARY KEY, article_id TEXT NOT NULL, observed_at TEXT NOT NULL, data TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS news_versions_article ON news_versions(article_id, observed_at);
    CREATE TABLE IF NOT EXISTS price_versions (
      id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, session TEXT NOT NULL,
      close REAL NOT NULL, volume REAL, adjusted INTEGER NOT NULL, source TEXT NOT NULL,
      available_at TEXT NOT NULL, observed_at TEXT NOT NULL, knowledge_at TEXT NOT NULL,
      historical_source TEXT NOT NULL DEFAULT '');
    CREATE INDEX IF NOT EXISTS price_versions_lookup ON price_versions(symbol,session,id DESC);
    CREATE INDEX IF NOT EXISTS adjusted_versions_lookup ON price_versions(symbol,session,adjusted,id DESC);
    CREATE INDEX IF NOT EXISTS news_published ON records(kind, json_extract(data,'$.published_at'));
    CREATE INDEX IF NOT EXISTS news_article ON records(kind, json_extract(data,'$.article_id'));
    CREATE TRIGGER IF NOT EXISTS news_versions_no_update BEFORE UPDATE ON news_versions
      BEGIN SELECT RAISE(ABORT, 'immutable article version'); END;
    CREATE TRIGGER IF NOT EXISTS news_versions_no_delete BEFORE DELETE ON news_versions
      BEGIN SELECT RAISE(ABORT, 'immutable article version'); END;
    CREATE TRIGGER IF NOT EXISTS price_versions_no_update BEFORE UPDATE ON price_versions
      BEGIN SELECT RAISE(ABORT, 'immutable price version'); END;
    CREATE TRIGGER IF NOT EXISTS price_versions_no_delete BEFORE DELETE ON price_versions
      BEGIN SELECT RAISE(ABORT, 'immutable price version'); END;
    ''')
    if version == 0:
        stamp = now()
        for row in db.execute("SELECT id,data FROM records WHERE kind='news'").fetchall():
            data = json.loads(row['data'])
            article_key=data.get('url','').split('#')[0] if data.get('url') else dumps([data.get('source',''),data['title'],data['published_at']])
            data.setdefault('article_id', hashlib.sha256(article_key.encode()).hexdigest())
            data.setdefault('observed_at', data.get('created_at', stamp))
            synthetic = workspace == 'demo' and data.get('source') == '合成デモ'
            data.setdefault('feature_at', data['published_at'] if synthetic else data['observed_at'])
            data.setdefault('provenance_status', 'synthetic' if synthetic else 'legacy_unverified')
            db.execute("UPDATE records SET data=? WHERE kind='news' AND id=?", (dumps(data), row['id']))
            db.execute('INSERT OR IGNORE INTO news_versions VALUES(?,?,?,?)', (row['id'], data['article_id'], data['observed_at'], dumps(data)))
        for row in db.execute('SELECT * FROM prices').fetchall():
            synthetic = workspace == 'demo' and row['source'] == '合成デモ（架空）'
            db.execute('''INSERT INTO price_versions(symbol,session,close,volume,adjusted,source,available_at,observed_at,knowledge_at,historical_source)
                          VALUES(?,?,?,?,?,?,?,?,?,?)''', (*tuple(row), stamp, row['available_at'] if synthetic else stamp, 'synthetic' if synthetic else ''))
        db.execute('PRAGMA user_version=1')
        db.commit()
