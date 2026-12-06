import hashlib
import json
import os
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def uid():
    return uuid4().hex


def dumps(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


DEFAULTS = {
    "minimum": 200,
    "category_minimum": 8,
    "quality": 1.0,
    "improvement": 0.02,
    "interval_days": 7,
}
SCHEMA_VERSION = 2
_SCHEMA_LOCK = threading.RLock()


@contextmanager
def connect(workspace: str = "real") -> Iterator[sqlite3.Connection]:
    if workspace not in ("real", "demo"):
        raise ValueError("Unknown workspace")
    root = Path(os.environ.get("NI_DATA_DIR", ".data")).resolve()
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / f"{workspace}.sqlite", timeout=30)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        with _SCHEMA_LOCK:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise ValueError("このDBはより新しいアプリ版で作成されています")
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            previous = get(db, "meta", "workspace") if "records" in tables else None
            if previous and previous != workspace:
                raise ValueError("DBのワークスペースが一致しません")
            if version < SCHEMA_VERSION:
                if tables:
                    migration_backup(db, root, workspace, version)
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("BEGIN IMMEDIATE")
                initialize(db)
                migrate(db, workspace)
                if not previous:
                    put(db, "meta", "workspace", workspace)
                db.commit()
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def execute_schema(db, script):
    """Execute DDL without executescript's implicit pre-commit."""
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            db.execute(statement)
            statement = ""
    if statement.strip():
        db.execute(statement)


def migration_backup(db, root, workspace, version):
    """Keep a verified pre-migration SQLite image; never prune these backups."""
    directory = root / "migration-backups"
    directory.mkdir(parents=True, exist_ok=True)
    name = f"{workspace}-v{version}-{uid()}"
    path = directory / f"{name}.sqlite"
    with closing(sqlite3.connect(path)) as destination:
        db.backup(destination)
        if destination.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("移行前バックアップの整合性を確認できません")
    path.chmod(0o600)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = {
        "workspace": workspace,
        "schema_version": version,
        "created_at": now(),
        "sha256": digest,
        "file": path.name,
        "purpose": "pre-migration",
    }
    (directory / f"{name}.json").write_text(dumps(manifest), encoding="utf-8")


def initialize(db):
    execute_schema(
        db,
        """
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
    """,
    )


def get(db, kind, id, default=None):
    row = db.execute("SELECT data FROM records WHERE kind=? AND id=?", (kind, id)).fetchone()
    return json.loads(row[0]) if row else default


def all_records(db, kind):
    return [
        json.loads(row[0])
        for row in db.execute("SELECT data FROM records WHERE kind=? ORDER BY rowid", (kind,))
    ]


def put(db, kind, id, data):
    db.execute(
        "INSERT INTO records VALUES(?,?,?) ON CONFLICT(kind,id) DO UPDATE SET data=excluded.data",
        (kind, id, dumps(data)),
    )
    if kind == "news":
        from .repository import project_news

        project_news(db, id, data)
    elif kind == "classification_annotations":
        from .repository import project_annotation

        project_annotation(db, data)


def settings(db):
    result = {**DEFAULTS, **get(db, "settings", "main", {})}
    result["minimum"] = max(DEFAULTS["minimum"], result["minimum"])
    return result


def notify(db, title, link):
    id = uid()
    put(
        db,
        "notifications",
        id,
        {"id": id, "title": title, "link": link, "created_at": now(), "read": False},
    )


def migrate(db, workspace):
    """Additive migration: retain existing predictions and mark legacy knowledge honestly."""
    version = db.execute("PRAGMA user_version").fetchone()[0]
    execute_schema(
        db,
        """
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
    """,
    )
    if version == 0:
        stamp = now()
        for row in db.execute("SELECT id,data FROM records WHERE kind='news'").fetchall():
            data = json.loads(row["data"])
            article_key = (
                data.get("url", "").split("#")[0]
                if data.get("url")
                else dumps([data.get("source", ""), data["title"], data["published_at"]])
            )
            data.setdefault("article_id", hashlib.sha256(article_key.encode()).hexdigest())
            data.setdefault("observed_at", data.get("created_at", stamp))
            synthetic = workspace == "demo" and data.get("source") == "合成デモ"
            data.setdefault(
                "feature_at", data["published_at"] if synthetic else data["observed_at"]
            )
            data.setdefault("provenance_status", "synthetic" if synthetic else "legacy_unverified")
            db.execute(
                "UPDATE records SET data=? WHERE kind='news' AND id=?", (dumps(data), row["id"])
            )
            db.execute(
                "INSERT OR IGNORE INTO news_versions VALUES(?,?,?,?)",
                (row["id"], data["article_id"], data["observed_at"], dumps(data)),
            )
        for row in db.execute("SELECT * FROM prices").fetchall():
            synthetic = workspace == "demo" and row["source"] == "合成デモ（架空）"
            db.execute(
                """INSERT INTO price_versions(symbol,session,close,volume,adjusted,source,available_at,observed_at,knowledge_at,historical_source)
                          VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    *tuple(row),
                    stamp,
                    row["available_at"] if synthetic else stamp,
                    "synthetic" if synthetic else "",
                ),
            )
    if version < 2:
        from .repository import initialize_projection, project_news

        initialize_projection(db)
        for row in db.execute(
            "SELECT id,data FROM records WHERE kind='news' ORDER BY rowid"
        ).fetchall():
            project_news(db, row["id"], json.loads(row["data"]))
        execute_schema(
            db,
            """
        CREATE TABLE IF NOT EXISTS cache_entries (
          namespace TEXT NOT NULL, key TEXT NOT NULL, data TEXT NOT NULL,
          created_at TEXT NOT NULL, PRIMARY KEY(namespace,key));
        CREATE INDEX IF NOT EXISTS cache_created ON cache_entries(namespace,created_at);
        CREATE TABLE IF NOT EXISTS data_revisions (kind TEXT PRIMARY KEY, revision INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS job_archive (id TEXT PRIMARY KEY, data TEXT NOT NULL, archived_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS jobs_started ON records(kind,json_extract(data,'$.started_at'));
        CREATE TRIGGER IF NOT EXISTS records_revision_insert AFTER INSERT ON records
          BEGIN INSERT INTO data_revisions VALUES(NEW.kind,1)
          ON CONFLICT(kind) DO UPDATE SET revision=revision+1; END;
        CREATE TRIGGER IF NOT EXISTS records_revision_update AFTER UPDATE ON records
          BEGIN INSERT INTO data_revisions VALUES(NEW.kind,1)
          ON CONFLICT(kind) DO UPDATE SET revision=revision+1; END;
        CREATE TRIGGER IF NOT EXISTS price_revision_insert AFTER INSERT ON price_versions
          BEGIN INSERT INTO data_revisions VALUES('prices',1)
          ON CONFLICT(kind) DO UPDATE SET revision=revision+1; END;
        CREATE TRIGGER IF NOT EXISTS prices_compat_revision_insert AFTER INSERT ON prices
          BEGIN INSERT INTO data_revisions VALUES('prices',1)
          ON CONFLICT(kind) DO UPDATE SET revision=revision+1; END;
        CREATE TRIGGER IF NOT EXISTS prices_compat_revision_update AFTER UPDATE ON prices
          BEGIN INSERT INTO data_revisions VALUES('prices',1)
          ON CONFLICT(kind) DO UPDATE SET revision=revision+1; END;
        CREATE TRIGGER IF NOT EXISTS classification_no_update BEFORE UPDATE ON records
          WHEN OLD.kind='classification_annotations'
          BEGIN SELECT RAISE(ABORT, 'immutable classification annotation'); END;
        CREATE TRIGGER IF NOT EXISTS classification_no_delete BEFORE DELETE ON records
          WHEN OLD.kind='classification_annotations'
          BEGIN SELECT RAISE(ABORT, 'immutable classification annotation'); END;
        """,
        )
        db.execute("PRAGMA user_version=2")
