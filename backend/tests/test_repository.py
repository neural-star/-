"""Search, cache and migration regression tests using isolated SQLite evidence."""

import hashlib
import json
import sqlite3
from contextlib import closing

import pytest

from backend.app import db as storage
from backend.app.cache import cached_value, fingerprint, revision_token, store_cached
from backend.app.classification import annotate_news
from backend.app.repository import (
    archive_jobs,
    article_candidates,
    current_news,
    price_attempts,
    search_news,
)


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    with storage.connect() as connection:
        yield connection


def article(identifier, title="半導体市場のAI受注", **overrides):
    return {
        "id": identifier,
        "article_id": identifier,
        "title": title,
        "body": '本文 市場 "quoted" A+B alpha beta',
        "published_at": "2026-01-05T00:00:00Z",
        "feature_at": "2026-01-05T01:00:00Z",
        "source": "テスト",
        "country": "日本",
        "sector": "半導体",
        "category": "半導体・AI",
        "symbols": ["TEST"],
        **overrides,
    }


@pytest.mark.parametrize(
    "query",
    [
        "半",
        "市場",
        "半導体",
        "AI",
        "alpha beta",
        '"quoted"',
        "A+B",
        "***",
        " OR ",
        "no-match",
        "本文 市場",
    ],
)
def test_search_fts_and_short_substrings_preserve_literal_semantics(database, query):
    for news in [article("a"), article("b", title="Rates maintain prices", body="software update")]:
        storage.put(database, "news", news["id"], news)
    indexed = search_news(database, {"q": query})
    database.execute("DROP TABLE news_fts")
    fallback = search_news(database, {"q": query})
    assert [n["id"] for n in indexed["items"]] == [n["id"] for n in fallback["items"]]
    assert indexed["total"] == fallback["total"]
    if len(query) < 3:
        assert indexed["search_method"] == "substring"


def test_latest_projection_and_asof_select_different_versions(database):
    first = article("v1", article_id="one")
    second = article("v2", title="updated", article_id="one", feature_at="2026-03-01T00:00:00Z")
    for news in [first, second]:
        storage.put(database, "news", news["id"], news)
    assert [n["id"] for n in current_news(database)] == ["v2"]
    assert [
        n["id"]
        for n in article_candidates(database, "2026-02-01T00:00:00Z", "2026-02-01T00:00:00Z")
    ] == ["v1"]
    assert [
        n["id"]
        for n in article_candidates(database, "2026-04-01T00:00:00Z", "2026-04-01T00:00:00Z")
    ] == ["v2"]
    assert article_candidates(database, "2026-04-01T00:00:00Z", "2026-04-01T00:00:00Z", "one") == []


def test_annotation_changes_projection_without_overwriting_article(database):
    news = article("a", category="企業決算")
    storage.put(database, "news", news["id"], news)
    before = storage.get(database, "news", "a")
    annotation = annotate_news(database, news, origin="auto")
    assert search_news(database, {"category": annotation["category"]})["total"] == 1
    assert storage.get(database, "news", "a") == before
    with pytest.raises(sqlite3.IntegrityError, match="immutable classification"):
        storage.put(database, "classification_annotations", annotation["id"], annotation)
    with pytest.raises(sqlite3.IntegrityError, match="immutable classification"):
        database.execute("DELETE FROM records WHERE kind='classification_annotations'")


def test_combined_search_jst_boundaries_and_page_consistency(database):
    for number in range(5):
        storage.put(
            database,
            "news",
            str(number),
            article(str(number), published_at=f"2026-01-04T{14 + number:02}:00:00Z"),
        )
    filters = {
        "from": "2026-01-05",
        "until": "2026-01-05",
        "country": "日本",
        "category": "半導体・AI",
        "symbol": "TEST",
        "q": "市場",
        "sort": "old",
        "limit": 2,
    }
    first = search_news(database, filters)
    second = search_news(database, {**filters, "offset": 2})
    assert first["total"] == second["total"] == 4
    assert [n["id"] for n in first["items"] + second["items"]] == ["1", "2", "3", "4"]


def test_cache_bounded_only_derived_entries_and_revision_tokens(database):
    before = revision_token(database, "news")
    storage.put(database, "news", "a", article("a"))
    assert revision_token(database, "news") > before
    for index in range(4):
        store_cached(database, "test", fingerprint(index), {"result": index}, maximum=2)
    assert (
        database.execute("SELECT count(*) FROM cache_entries WHERE namespace='test'").fetchone()[0]
        == 2
    )
    assert cached_value(database, "test", fingerprint(3)) == {"result": 3}
    assert storage.get(database, "news", "a") is not None


def test_archive_retains_completed_history_and_never_running_budget(database):
    for identifier, status in [("old", "success"), ("running", "running")]:
        storage.put(
            database,
            "jobs",
            identifier,
            {
                "id": identifier,
                "status": status,
                "started_at": "2020-01-01T00:00:00Z",
                "finished_at": "2020-01-01T00:01:00Z",
                "steps": [],
            },
        )
    storage.put(
        database,
        "jobs",
        "attempt",
        {
            "id": "attempt",
            "status": "running",
            "started_at": storage.now(),
            "steps": [{"task": "prices:TEST", "attempted": True}],
        },
    )
    assert archive_jobs(database) == 1
    assert storage.get(database, "jobs", "running")
    assert (
        json.loads(database.execute("SELECT data FROM job_archive WHERE id='old'").fetchone()[0])[
            "status"
        ]
        == "success"
    )
    assert price_attempts(database, "2026-01-01T00:00:00Z") == 1


def test_v1_migration_verified_backup_preserves_source_and_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    path = tmp_path / "real.sqlite"
    news = article("legacy")
    prediction = '{"id":"prediction","fixed":true}'
    with closing(sqlite3.connect(path)) as old:
        old.executescript("""CREATE TABLE records(kind TEXT,id TEXT,data TEXT,PRIMARY KEY(kind,id));
          CREATE TABLE predictions(id TEXT PRIMARY KEY,data TEXT);
          CREATE TABLE prices(symbol TEXT,session TEXT,close REAL,volume REAL,adjusted INTEGER,source TEXT,available_at TEXT,PRIMARY KEY(symbol,session));
          CREATE TABLE news_versions(id TEXT PRIMARY KEY,article_id TEXT,observed_at TEXT,data TEXT);
          PRAGMA user_version=1;""")
        old.execute("INSERT INTO records VALUES(?,?,?)", ("meta", "workspace", '"real"'))
        old.execute("INSERT INTO records VALUES(?,?,?)", ("news", "legacy", storage.dumps(news)))
        old.execute("INSERT INTO predictions VALUES(?,?)", ("prediction", prediction))
        old.execute(
            "INSERT INTO news_versions VALUES(?,?,?,?)",
            ("legacy", "legacy", news["feature_at"], storage.dumps(news)),
        )
        old.commit()
    with storage.connect() as upgraded:
        assert upgraded.execute("PRAGMA user_version").fetchone()[0] == storage.SCHEMA_VERSION
        assert upgraded.execute("SELECT data FROM predictions").fetchone()[0] == prediction
        assert upgraded.execute("SELECT data FROM news_versions").fetchone()[0] == storage.dumps(
            news
        )
        assert len(current_news(upgraded)) == 1
    manifests = list((tmp_path / "migration-backups").glob("*.json"))
    assert len(manifests) == 1
    manifest = json.loads(manifests[0].read_text())
    backup_path = manifests[0].parent / manifest["file"]
    assert manifest["sha256"] == hashlib.sha256(backup_path.read_bytes()).hexdigest()
    with closing(sqlite3.connect(backup_path)) as backup:
        assert backup.execute("PRAGMA user_version").fetchone()[0] == 1
        assert backup.execute("SELECT data FROM predictions").fetchone()[0] == prediction
        assert backup.execute("SELECT data FROM news_versions").fetchone()[0] == storage.dumps(news)
    with storage.connect() as upgraded:
        assert len(current_news(upgraded)) == 1
    assert len(list((tmp_path / "migration-backups").glob("*.json"))) == 1


def test_failed_schema_migration_rolls_back_and_can_resume(tmp_path, monkeypatch):
    from backend.app import repository

    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    path = tmp_path / "real.sqlite"
    news = article("legacy")
    with closing(sqlite3.connect(path)) as original:
        original.executescript("""CREATE TABLE records(kind TEXT,id TEXT,data TEXT,PRIMARY KEY(kind,id));
            CREATE TABLE predictions(id TEXT PRIMARY KEY,data TEXT);
            CREATE TABLE prices(symbol TEXT,session TEXT,close REAL,volume REAL,adjusted INTEGER,source TEXT,available_at TEXT,PRIMARY KEY(symbol,session));
            PRAGMA user_version=1;""")
        original.execute("INSERT INTO records VALUES(?,?,?)", ("meta", "workspace", '"real"'))
        original.execute(
            "INSERT INTO records VALUES(?,?,?)", ("news", "legacy", storage.dumps(news))
        )
        original.commit()
    project = repository.project_news

    def fail(*args):
        raise RuntimeError("simulated projection migration failure")

    monkeypatch.setattr(repository, "project_news", fail)
    with pytest.raises(RuntimeError, match="simulated projection"):
        with storage.connect():
            pass
    with closing(sqlite3.connect(path)) as preserved:
        assert preserved.execute("PRAGMA user_version").fetchone()[0] == 1
        assert preserved.execute("SELECT data FROM records WHERE kind='news'").fetchone()[
            0
        ] == storage.dumps(news)
        assert (
            preserved.execute("SELECT name FROM sqlite_master WHERE name='news_index'").fetchone()
            is None
        )
    monkeypatch.setattr(repository, "project_news", project)
    with storage.connect() as resumed:
        assert resumed.execute("PRAGMA user_version").fetchone()[0] == storage.SCHEMA_VERSION
        assert current_news(resumed)[0]["id"] == "legacy"
