"""Bounded, rebuildable JSON cache. Callers must include visible evidence in keys."""

import hashlib
import json
import sqlite3
from typing import Any

from .db import dumps, now


def fingerprint(*values: Any) -> str:
    payload = json.dumps(
        values, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def revision_token(db: sqlite3.Connection, kind: str) -> int:
    row = db.execute("SELECT revision FROM data_revisions WHERE kind=?", (kind,)).fetchone()
    return row[0] if row else 0


def cached_value(db: sqlite3.Connection, namespace: str, key: str) -> Any:
    row = db.execute(
        "SELECT data FROM cache_entries WHERE namespace=? AND key=?", (namespace, key)
    ).fetchone()
    return json.loads(row[0]) if row else None


def store_cached(
    db: sqlite3.Connection,
    namespace: str,
    key: str,
    value: Any,
    dependencies: Any = None,
    maximum: int = 10000,
) -> None:
    # Cache pruning affects derived values only, never evidence, predictions or evaluation usage.
    data = dumps(value)
    if len(data.encode()) > 2_000_000:
        return
    db.execute(
        "INSERT INTO cache_entries VALUES(?,?,?,?) ON CONFLICT(namespace,key) DO UPDATE SET data=excluded.data,created_at=excluded.created_at",
        (namespace, key, data, now()),
    )
    db.execute(
        "DELETE FROM cache_entries WHERE namespace=? AND key IN (SELECT key FROM cache_entries WHERE namespace=? ORDER BY created_at DESC,key LIMIT -1 OFFSET ?)",
        (namespace, namespace, maximum),
    )
