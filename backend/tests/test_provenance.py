"""Revision, as-of, migration and API integration regression tests."""

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend.app import main
from backend.app.db import SCHEMA_VERSION, connect, get, now
from backend.app.market import actuals

STOCK = {
    "symbol": "TRACE",
    "name": "追跡企業",
    "market": "XNYS",
    "country": "米国",
    "currency": "USD",
    "sector": "半導体",
    "benchmark": "INDEX",
    "status": "confirmed",
    "verification_source": "テスト証拠",
    "verified_at": "2025-01-01T00:00:00Z",
}
NEWS = {
    "title": "半導体の受注増加",
    "body": "初版の記事本文",
    "source": "テスト",
    "url": "https://www.bbc.com/example",
    "published_at": "2026-01-05T13:00:00Z",
    "symbols": ["TRACE"],
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    return TestClient(main.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))


def register(client):
    assert client.post("/api/stocks/import", json=[STOCK]).status_code == 200


def prices(client, days, *, historical=True):
    items = []
    for day, stock, bench in days:
        for sym, price in [("TRACE", stock), ("INDEX", bench)]:
            items.append(
                {
                    "symbol": sym,
                    "session": day,
                    "close": price,
                    "adjusted": True,
                    "source": "テスト価格",
                    "historical_source": "テスト時刻証拠" if historical else "",
                    "available_at": day + "T21:00:00Z",
                }
            )
    response = client.post("/api/prices/import", json=items)
    assert response.status_code == 200, response.text


def test_article_versions_are_immutable_and_search_defaults_to_latest(client):
    first = client.post("/api/news", json=NEWS).json()
    second = client.post("/api/news", json={**NEWS, "body": "訂正後の本文"}).json()
    assert first["id"] != second["id"] and first["article_id"] == second["article_id"]
    assert client.post("/api/news", json=NEWS).json()["id"] == first["id"]
    detail = client.get("/api/news/" + first["id"]).json()
    assert len(detail["revisions"]) == 2 and detail["body"] == "初版の記事本文"
    assert first["feature_at"] == first["observed_at"]
    found = client.get("/api/news/search").json()
    assert found["total"] == 1 and found["items"][0]["id"] == second["id"]
    with connect() as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE news_versions SET data=?", ("{}",))


def test_historical_text_requires_explicit_evidence_and_does_not_rewrite_first_version(client):
    no_evidence = client.post(
        "/api/news", json={**NEWS, "historical_available_at": NEWS["published_at"]}
    )
    assert no_evidence.status_code == 422
    old = client.post("/api/news", json=NEWS).json()
    attested = client.post(
        "/api/news",
        json={
            **NEWS,
            "historical_available_at": NEWS["published_at"],
            "provenance_source": "保存済み原文の証拠",
        },
    ).json()
    assert attested["provenance_status"] == "user_attested"
    assert attested["observed_at"] != attested["feature_at"]
    assert attested["id"] != old["id"]
    register(client)
    prices(client, [("2026-01-02", 100, 100), ("2026-01-05", 110, 102)])
    r = client.post("/api/learning", json={"news_id": old["id"], "symbol": "TRACE", "quality": 1})
    assert r.status_code == 400 and "入手時刻" in r.json()["detail"]


def test_price_revisions_asof_and_frozen_baseline(client):
    register(client)
    prices(client, [("2026-01-02", 100, 100), ("2026-01-05", 110, 102)])
    with connect() as db:
        original = actuals(db, STOCK, NEWS, "2026-01-05T21:01:00Z")
    assert original["outcomes"][0]["abnormal_return"] == pytest.approx(8)
    # A later correction must not rewrite what could be observed in January.
    prices(client, [("2026-01-02", 500, 500)], historical=False)
    with connect() as db:
        past = actuals(db, STOCK, NEWS, "2026-01-05T21:01:00Z")
    assert past["outcomes"][0]["abnormal_return"] == pytest.approx(8)
    prices(client, [("2026-01-06", 120, 103)])
    with connect() as db:
        fixed = actuals(db, STOCK, NEWS, now(), basis=original["basis"])
    assert fixed["outcomes"][1]["raw_return"] == pytest.approx(20)
    assert fixed["outcomes"][1]["benchmark_return"] == pytest.approx(3)
    assert fixed["outcomes"][1]["evidence"]["baseline"]["close"] == 100
    history = client.get("/api/prices/history/TRACE?session=2026-01-02").json()["items"]
    assert [x["close"] for x in history] == [100, 500]
    with connect() as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM price_versions")


def test_current_import_does_not_claim_historical_price_availability(client):
    register(client)
    prices(client, [("2026-01-02", 100, 100), ("2026-01-05", 110, 102)], historical=False)
    with connect() as db:
        assert (
            actuals(db, STOCK, NEWS, "2026-01-05T21:01:00Z")["outcomes"][0]["abnormal_return"]
            is None
        )
        assert actuals(db, STOCK, NEWS, now())["outcomes"][0]["abnormal_return"] == pytest.approx(8)


def test_expired_verification_and_symbol_collision(client):
    stock = {**STOCK, "verification_expires_at": "2025-02-01T00:00:00Z"}
    assert client.post("/api/stocks/import", json=[stock]).status_code == 200
    assert client.get("/api/state").json()["stocks"][0]["status"] == "expired"
    n = client.post("/api/news", json=NEWS).json()
    assert (
        client.post("/api/local/analyze", json={"news_id": n["id"], "symbol": "TRACE"}).status_code
        == 400
    )
    assert (
        client.post(
            "/api/stocks/import", json=[{**STOCK, "market": "XTKS", "currency": "JPY"}]
        ).status_code
        == 400
    )
    assert client.post("/api/stocks/import", json=[STOCK]).status_code == 200
    with connect() as db:
        assert (
            db.execute("SELECT count(*) FROM records WHERE kind='stock_audit'").fetchone()[0] == 2
        )


def test_sql_search_pagination_dates_and_analysis(client):
    batch = [
        {
            **NEWS,
            "title": f"ニュース {i:03}",
            "url": "",
            "sector": "半導体" if i % 2 else "銀行",
            "occurred_at": "2026-01-04T00:00:00Z",
        }
        for i in range(130)
    ]
    assert client.post("/api/news/import", json=batch).status_code == 200
    s = client.get("/api/state").json()
    assert s["news_count"] == 130 and len(s["news"]) == 100
    page = client.get(
        "/api/news/search?sector=半導体&limit=10&offset=10&occurred_from=2026-01-04&until=2026-01-05"
    ).json()
    assert page["total"] == 65 and len(page["items"]) == 10
    assert client.get("/api/news/search?sector=%27%20OR%201=1%20--").json()["total"] == 0
    assert client.get("/api/news/search?limit=500").status_code == 422
    assert client.get("/api/news/search?from=invalid").status_code == 400
    assert client.get("/api/news/search?analysis=none").json()["total"] == 130


def test_additive_migration_preserves_legacy_prediction_and_is_repeatable(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    path = tmp_path / "real.sqlite"
    with sqlite3.connect(path) as db:
        db.executescript("""CREATE TABLE records(kind TEXT,id TEXT,data TEXT,PRIMARY KEY(kind,id));
            CREATE TABLE predictions(id TEXT PRIMARY KEY,data TEXT);
            CREATE TABLE prices(symbol TEXT,session TEXT,close REAL,volume REAL,adjusted INTEGER,source TEXT,available_at TEXT,PRIMARY KEY(symbol,session));""")
        legacy = {**NEWS, "id": "old", "created_at": "2026-03-01T00:00:00Z"}
        db.execute("INSERT INTO records VALUES(?,?,?)", ("news", "old", json.dumps(legacy)))
        db.execute("INSERT INTO predictions VALUES(?,?)", ("prediction", '{"unchanged":true}'))
        db.execute(
            "INSERT INTO prices VALUES(?,?,?,?,?,?,?)",
            ("TRACE", "2026-01-02", 100, None, 1, "legacy", "2026-01-02T21:00:00Z"),
        )
    for _ in range(2):
        with connect() as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
            assert db.execute("SELECT count(*) FROM price_versions").fetchone()[0] == 1
            assert db.execute("SELECT count(*) FROM news_versions").fetchone()[0] == 1
            assert db.execute("SELECT data FROM predictions").fetchone()[0] == '{"unchanged":true}'
            assert get(db, "news", "old")["provenance_status"] == "legacy_unverified"


def test_provider_alias_preserves_internal_security_id(client, monkeypatch):
    from backend.app import providers

    alias = {**STOCK, "symbol": "TRACE:XNYS", "price_provider_symbol": "TRACE"}
    assert client.post("/api/stocks/import", json=[alias]).status_code == 200
    seen = []

    def fetch(symbol, **kwargs):
        seen.append(symbol)
        return [
            {
                "symbol": symbol,
                "session": "2026-01-05",
                "close": 100,
                "adjusted": False,
                "source": "mock",
                "available_at": "2026-01-05T21:00:00Z",
            }
        ]

    monkeypatch.setattr(providers, "yfinance_prices", fetch)
    assert client.post("/api/stocks/TRACE:XNYS/prices", json={}).status_code == 200
    assert seen == ["TRACE"]
    with connect() as db:
        assert db.execute("SELECT symbol FROM price_versions").fetchone()[0] == "TRACE:XNYS"


def test_raw_refresh_never_invalidates_adjusted_research_series(client):
    register(client)
    prices(client, [("2026-01-02", 100, 100), ("2026-01-05", 110, 102)])
    raw = {
        "symbol": "TRACE",
        "session": "2026-01-05",
        "close": 999,
        "adjusted": False,
        "source": "raw quote",
        "available_at": "2026-01-05T21:00:00Z",
    }
    assert client.post("/api/prices/import", json=[raw]).status_code == 200
    with connect() as db:
        event = actuals(db, STOCK, NEWS, now())
        assert event["outcomes"][0]["abnormal_return"] == pytest.approx(8)
        assert event["outcomes"][0]["evidence"]["target"]["adjusted"] == 1


def test_legacy_real_sources_cannot_self_identify_as_synthetic(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    with sqlite3.connect(tmp_path / "real.sqlite") as db:
        db.executescript("""CREATE TABLE records(kind TEXT,id TEXT,data TEXT,PRIMARY KEY(kind,id));
            CREATE TABLE predictions(id TEXT PRIMARY KEY,data TEXT);
            CREATE TABLE prices(symbol TEXT,session TEXT,close REAL,volume REAL,adjusted INTEGER,source TEXT,available_at TEXT,PRIMARY KEY(symbol,session));""")
        article = {**NEWS, "id": "old", "source": "合成デモ", "created_at": "2026-03-01T00:00:00Z"}
        db.execute("INSERT INTO records VALUES(?,?,?)", ("news", "old", json.dumps(article)))
        db.execute(
            "INSERT INTO prices VALUES(?,?,?,?,?,?,?)",
            ("TRACE", "2026-01-02", 100, None, 1, "合成デモ（架空）", "2026-01-02T21:00:00Z"),
        )
    with connect("real") as db:
        assert get(db, "news", "old")["provenance_status"] == "legacy_unverified"
        assert get(db, "news", "old")["feature_at"] == "2026-03-01T00:00:00Z"
        assert (
            db.execute("SELECT knowledge_at FROM price_versions").fetchone()[0]
            != "2026-01-02T21:00:00Z"
        )
