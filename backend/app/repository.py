"""Rebuildable read projections; immutable JSON/version tables remain the source."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .errors import DomainError


def initialize_projection(db: sqlite3.Connection) -> None:
    from .db import execute_schema

    execute_schema(
        db,
        """
    CREATE TABLE IF NOT EXISTS news_index (
      id TEXT PRIMARY KEY, article_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
      published_at REAL NOT NULL, feature_at REAL, occurred_at REAL,
      category TEXT NOT NULL, country TEXT NOT NULL, sector TEXT NOT NULL,
      symbol_count INTEGER NOT NULL, search_text TEXT NOT NULL, annotation_id TEXT);
    CREATE INDEX IF NOT EXISTS news_index_public ON news_index(published_at,id);
    CREATE INDEX IF NOT EXISTS news_index_feature ON news_index(feature_at,article_id);
    CREATE INDEX IF NOT EXISTS news_index_category ON news_index(category,published_at);
    CREATE INDEX IF NOT EXISTS news_index_country ON news_index(country,published_at);
    CREATE INDEX IF NOT EXISTS news_index_sector ON news_index(sector,published_at);
    CREATE INDEX IF NOT EXISTS news_index_article ON news_index(article_id,ordinal DESC);
    CREATE TABLE IF NOT EXISTS news_latest (article_id TEXT PRIMARY KEY, news_id TEXT NOT NULL UNIQUE);
    CREATE TABLE IF NOT EXISTS news_symbols (news_id TEXT NOT NULL, symbol TEXT NOT NULL, PRIMARY KEY(news_id,symbol));
    CREATE INDEX IF NOT EXISTS news_symbols_lookup ON news_symbols(symbol,news_id);
    CREATE INDEX IF NOT EXISTS classification_lookup ON records(kind,json_extract(data,'$.news_id'));
    """,
    )
    try:
        db.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS news_fts USING fts5(search_text,tokenize='trigram')"
        )
    except sqlite3.OperationalError as error:
        # Old SQLite builds can still search correctly with the substring path.
        if not any(
            message in str(error).lower() for message in ("no such module", "no such tokenizer")
        ):
            raise


def _stamp(value: str | None) -> float | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise DomainError("日時にタイムゾーンが必要です")
    return parsed.timestamp()


def fts_available(db: sqlite3.Connection) -> bool:
    return db.execute("SELECT 1 FROM sqlite_master WHERE name='news_fts'").fetchone() is not None


def _search_text(news: dict[str, Any], symbols: list[str]) -> str:
    # Match the old API's ASCII lower(), preserving Japanese substrings.
    return (
        f"{news.get('title', '')} {news.get('body', '')} {json.dumps(symbols, ensure_ascii=False)}"
    )


def project_news(db: sqlite3.Connection, news_id: str, news: dict[str, Any]) -> None:
    ordinal = db.execute(
        "SELECT rowid FROM records WHERE kind='news' AND id=?", (news_id,)
    ).fetchone()[0]
    article_id = news.get("article_id") or news_id
    symbols = news.get("symbols", [])
    db.execute(
        """INSERT INTO news_index VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL)
      ON CONFLICT(id) DO UPDATE SET article_id=excluded.article_id,ordinal=excluded.ordinal,
      published_at=excluded.published_at,feature_at=excluded.feature_at,occurred_at=excluded.occurred_at,
      category=excluded.category,country=excluded.country,sector=excluded.sector,
      symbol_count=excluded.symbol_count,search_text=excluded.search_text""",
        (
            news_id,
            article_id,
            ordinal,
            _stamp(news["published_at"]),
            _stamp(news.get("feature_at") or news.get("observed_at") or news.get("created_at")),
            _stamp(news.get("occurred_at")),
            news.get("category", "未分類"),
            news.get("country", "未分類"),
            news.get("sector", "未分類"),
            len(symbols),
            _search_text(news, symbols),
        ),
    )
    db.execute(
        """INSERT INTO news_latest VALUES(?,?) ON CONFLICT(article_id) DO UPDATE SET
      news_id=(SELECT id FROM news_index WHERE article_id=excluded.article_id ORDER BY ordinal DESC LIMIT 1)""",
        (article_id, news_id),
    )
    _project_symbols(db, news_id, symbols)
    annotation = db.execute(
        "SELECT data FROM records WHERE kind='classification_annotations' AND json_extract(data,'$.news_id')=? ORDER BY rowid DESC LIMIT 1",
        (news_id,),
    ).fetchone()
    if annotation:
        project_annotation(db, json.loads(annotation[0]))
    else:
        _index_text(db, news_id)


def _index_text(db: sqlite3.Connection, news_id: str) -> None:
    if fts_available(db):
        row = db.execute(
            "SELECT rowid,search_text FROM news_index WHERE id=?", (news_id,)
        ).fetchone()
        db.execute("DELETE FROM news_fts WHERE rowid=?", (row[0],))
        db.execute("INSERT INTO news_fts(rowid,search_text) VALUES(?,?)", tuple(row))


def _project_symbols(db: sqlite3.Connection, news_id: str, symbols: list[str]) -> None:
    db.execute("DELETE FROM news_symbols WHERE news_id=?", (news_id,))
    db.executemany(
        "INSERT OR IGNORE INTO news_symbols VALUES(?,?)", [(news_id, symbol) for symbol in symbols]
    )


def project_annotation(db: sqlite3.Connection, annotation: dict[str, Any]) -> None:
    row = db.execute(
        "SELECT data FROM records WHERE kind='news' AND id=?", (annotation["news_id"],)
    ).fetchone()
    if row is None:
        raise DomainError("分類対象の記事版が見つかりません")
    news = json.loads(row[0])
    symbols = annotation["symbols"]
    db.execute(
        "UPDATE news_index SET category=?,symbol_count=?,search_text=?,annotation_id=? WHERE id=?",
        (
            annotation["category"],
            len(symbols),
            _search_text(news, symbols),
            annotation["id"],
            annotation["news_id"],
        ),
    )
    _project_symbols(db, annotation["news_id"], symbols)
    _index_text(db, annotation["news_id"])


def _decode(row: sqlite3.Row) -> dict[str, Any]:
    news = json.loads(row["data"])
    if row["annotation"]:
        annotation = json.loads(row["annotation"])
        news.update(
            category=annotation["category"],
            symbols=annotation["symbols"],
            classification=annotation,
        )
    return news


_CURRENT = """FROM news_latest l JOIN news_index n ON n.id=l.news_id
              JOIN records r ON r.kind='news' AND r.id=n.id
              LEFT JOIN records a ON a.kind='classification_annotations' AND a.id=n.annotation_id"""


def current_news(db: sqlite3.Connection, limit: int | None = None) -> list[dict[str, Any]]:
    query = "SELECT r.data,a.data AS annotation " + _CURRENT + " ORDER BY n.published_at DESC,n.id"
    params = () if limit is None else (limit,)
    if limit is not None:
        query += " LIMIT ?"
    return [_decode(row) for row in db.execute(query, params)]


def search_news(db: sqlite3.Connection, filters: dict[str, Any]) -> dict[str, Any]:
    clauses, params = [], []
    for field in ("category", "country", "sector"):
        if filters.get(field):
            clauses.append(f"n.{field}=?")
            params.append(filters[field])
    query = filters.get("q", "")
    used_fts = False
    if query:
        if len(query) >= 3 and "\x00" not in query and fts_available(db):
            clauses.append("n.rowid IN (SELECT rowid FROM news_fts WHERE news_fts MATCH ?)")
            params.append('"' + query.replace('"', '""') + '"')
            used_fts = True
        clauses.append("instr(lower(n.search_text),lower(?))>0")
        params.append(query)
    if filters.get("symbol"):
        clauses.append("EXISTS(SELECT 1 FROM news_symbols s WHERE s.news_id=n.id AND s.symbol=?)")
        params.append(filters["symbol"])
    for field, first, last in (
        ("published_at", "from", "until"),
        ("occurred_at", "occurred_from", "occurred_until"),
    ):
        for parameter, operator, extra in ((first, ">=", 0), (last, "<", 1)):
            value = filters.get(parameter) or (filters.get("from_") if parameter == "from" else "")
            if value:
                try:
                    day = date.fromisoformat(value) + timedelta(days=extra)
                except (ValueError, OverflowError):
                    raise DomainError("日付はYYYY-MM-DD形式で指定してください") from None
                stamp = datetime.fromisoformat(day.isoformat() + "T00:00:00+09:00").timestamp()
                clauses.append(f"n.{field}{operator}?")
                params.append(stamp)
    analysis = filters.get("analysis", "")
    if analysis == "groq":
        clauses.append("EXISTS(SELECT 1 FROM records g WHERE g.kind='groq' AND g.id=n.id)")
    elif analysis == "local":
        clauses.append(
            "EXISTS(SELECT 1 FROM records g WHERE g.kind='local_analysis' AND g.id LIKE n.id || ':%')"
        )
    elif analysis == "none":
        clauses.append(
            "NOT EXISTS(SELECT 1 FROM records g WHERE g.kind IN ('groq','local_analysis') AND (g.id=n.id OR g.id LIKE n.id || ':%'))"
        )
    sort = {
        "new": "n.published_at DESC",
        "old": "n.published_at ASC",
        "related": "n.symbol_count DESC",
    }.get(filters.get("sort", "new"))
    if sort is None:
        raise DomainError("未対応の並び順です")
    limit, offset = int(filters.get("limit", 25)), int(filters.get("offset", 0))
    if not 1 <= limit <= 100 or offset < 0:
        raise DomainError("ページ指定が不正です")
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    total = db.execute("SELECT count(*) " + _CURRENT + where, params).fetchone()[0]
    rows = db.execute(
        "SELECT r.data,a.data AS annotation "
        + _CURRENT
        + where
        + f" ORDER BY {sort},n.id LIMIT ? OFFSET ?",
        [*params, limit, offset],
    )
    return {
        "items": [_decode(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
        "search_method": "fts5_trigram" if used_fts else "substring",
    }


def article_candidates(
    db: sqlite3.Connection, before: str, asof: str, exclude_article: str | None = None
) -> list[dict[str, Any]]:
    """Select one visible version per article without consulting future text."""
    rows = db.execute(
        """SELECT r.data FROM news_index n JOIN records r ON r.kind='news' AND r.id=n.id
       WHERE n.published_at<? AND n.feature_at<=? AND (? IS NULL OR n.article_id!=?)
       AND NOT EXISTS(SELECT 1 FROM news_index newer WHERE newer.article_id=n.article_id
         AND newer.feature_at<=? AND newer.published_at<? AND newer.ordinal>n.ordinal)
       ORDER BY n.ordinal""",
        (
            _stamp(before),
            _stamp(asof),
            exclude_article,
            exclude_article,
            _stamp(asof),
            _stamp(before),
        ),
    )
    return [json.loads(row[0]) for row in rows]


def next_article_availability(db: sqlite3.Connection, before: str, asof: str) -> float | None:
    """Conservative next boundary for a fixed publication-before query.

    Versions of excluded articles can shorten a cache window, never extend it.
    Exact projections already use these epoch timestamps for eligibility.
    """
    row = db.execute(
        """SELECT min(max(feature_at,published_at)) FROM news_index
           WHERE published_at<? AND max(feature_at,published_at)>?""",
        (_stamp(before), _stamp(asof)),
    ).fetchone()
    return row[0]


def recent_records(
    db: sqlite3.Connection, kind: str, limit: int = 50, offset: int = 0
) -> list[dict[str, Any]]:
    return [
        json.loads(row[0])
        for row in db.execute(
            "SELECT data FROM records WHERE kind=? ORDER BY rowid DESC LIMIT ? OFFSET ?",
            (kind, limit, offset),
        )
    ]


def record_count(db: sqlite3.Connection, kind: str) -> int:
    return db.execute("SELECT count(*) FROM records WHERE kind=?", (kind,)).fetchone()[0]


def archive_jobs(db: sqlite3.Connection, days: int = 90) -> int:
    """Move completed old jobs atomically; no historical information is deleted."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    where = "kind='jobs' AND json_extract(data,'$.status')!='running' AND julianday(json_extract(data,'$.finished_at'))<julianday(?)"
    stamp = datetime.now(timezone.utc).isoformat()
    db.execute(
        "INSERT OR IGNORE INTO job_archive SELECT id,data,? FROM records WHERE " + where,
        (stamp, cutoff),
    )
    cursor = db.execute(
        "DELETE FROM records WHERE " + where + " AND id IN (SELECT id FROM job_archive)", (cutoff,)
    )
    return cursor.rowcount


def price_attempts(db: sqlite3.Connection, since: str) -> int:
    return db.execute(
        """SELECT count(*) FROM records j, json_each(j.data,'$.steps') s
       WHERE j.kind='jobs' AND julianday(json_extract(j.data,'$.started_at'))>julianday(?)
       AND json_extract(s.value,'$.task') LIKE 'prices:%' AND json_extract(s.value,'$.attempted')=1""",
        (since,),
    ).fetchone()[0]
