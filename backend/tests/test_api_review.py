"""Public workflow regressions for the assessment fixes, with isolated data."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import main, providers
from backend.app.db import connect, get


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    return TestClient(
        main.app,
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
        raise_server_exceptions=False,
    )


def feed(items):
    return ("<rss><channel>" + "".join(items) + "</channel></rss>").encode()


def entry(title, date="Fri, 06 Nov 2026 10:00:00 GMT"):
    return f"<item><title>{title}</title><pubDate>{date}</pubDate></item>"


def test_partial_rss_saves_valid_articles_and_counts_retry_without_duplicate_notifications(
    client, monkeypatch
):
    xml = feed([entry("First valid title"), entry("x"), entry("Second valid title")])
    monkeypatch.setattr(providers, "fetch", lambda *args: xml)
    response = client.post("/api/sync/bbc", json={})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "partial"
    assert result["seen_count"] == 3 and result["valid_count"] == 2
    assert result["new_count"] == 2 and result["skipped_count"] == 1
    assert result["reason_counts"] == {"invalid_fields": 1}
    again = client.post("/api/sync/bbc", json={}).json()
    assert again["new_count"] == 0 and again["duplicate_count"] == 2
    state = client.get("/api/dashboard").json()
    assert state["news_count"] == 2
    assert state["source_status"][0]["skipped_count"] == 1


def test_all_invalid_feed_is_not_a_network_failure_and_later_fetch_failure_is_recorded(
    client, monkeypatch
):
    monkeypatch.setattr(providers, "fetch", lambda *args: feed([entry("Invalid date", "bad")]))
    response = client.post("/api/sync/bbc", json={})
    assert response.status_code == 200
    assert response.json()["status"] == "invalid"
    assert response.json()["skipped_count"] == 1

    def fail(*args):
        raise httpx.ConnectError("https://provider/?apikey=PRIVATE_PROVIDER_KEY")

    monkeypatch.setattr(providers, "fetch", fail)
    response = client.post("/api/sync/bbc", json={})
    assert response.status_code == 502
    assert response.json()["code"] == "network_error"
    with connect() as db:
        status = get(db, "source_status", "bbc")
        assert status["status"] == "fetch_failed"
        assert status["error_id"] == response.json()["error_id"]
    assert "PRIVATE_PROVIDER_KEY" not in response.text


def test_get_endpoints_do_not_change_business_database_state(client):
    assert client.get("/api/dashboard").status_code == 200
    with connect() as db:
        before = list(db.iterdump())
    for path in (
        "/api/state",
        "/api/dashboard",
        "/api/predictions",
        "/api/indices",
        "/api/news/search?q=市場",
        "/api/models?limit=1",
        "/api/learning?limit=1",
        "/api/training-runs?limit=1",
        "/api/operations/status",
    ):
        response = client.get(path)
        assert response.status_code == 200, (path, response.text)
    with connect() as db:
        assert list(db.iterdump()) == before


def test_reclassification_updates_current_views_without_rewriting_article_version(client):
    article = client.post(
        "/api/news",
        json={
            "title": "software update",
            "source": "合成検証",
            "category": "企業決算",
            "published_at": "2026-01-01T00:00:00Z",
        },
    ).json()
    with connect() as db:
        immutable = db.execute(
            "SELECT data FROM news_versions WHERE id=?", (article["id"],)
        ).fetchone()[0]
    for path in (f"/api/news/{article['id']}", "/api/dashboard", "/api/news/search"):
        result = client.get(path).json()
        item = (
            result["news"][0]
            if "news" in result
            else result["items"][0]
            if "items" in result
            else result
        )
        assert item["category"] == "企業決算"
    changed = client.post(f"/api/news/{article['id']}/reclassify", json={})
    assert changed.status_code == 200 and changed.json()["category"] == "その他"
    assert client.get("/api/news/search?category=その他").json()["total"] == 1
    assert client.get("/api/news/search?category=企業決算").json()["total"] == 0
    with connect() as db:
        assert (
            db.execute("SELECT data FROM news_versions WHERE id=?", (article["id"],)).fetchone()[0]
            == immutable
        )


def test_index_metadata_is_separate_from_sbi_tradability_and_prices_are_observed(client):
    item = {
        "symbol": "TEST_INDEX",
        "name": "合成指数",
        "market": "XNYS",
        "currency": "USD",
        "source": "合成検証用データ",
        "kind": "index",
    }
    assert client.post("/api/indices", json=item).status_code == 200
    assert client.get("/api/dashboard").json()["stocks"] == []
    assert client.get("/api/indices").json()["items"][0]["latest_price"] is None
    prices = [
        {
            "symbol": "TEST_INDEX",
            "session": session,
            "close": close,
            "adjusted": False,
            "source": "合成検証",
            "available_at": session + "T21:00:00Z",
        }
        for session, close in [("2026-01-02", 100), ("2026-01-05", 110)]
    ]
    assert client.post("/api/prices/import", json=prices).status_code == 200
    actual = client.get("/api/indices").json()["items"][0]
    assert actual["change"] == 10 and actual["change_percent"] == pytest.approx(10)
    assert actual["kind"] == "index" and "status" not in actual
    assert client.post("/api/indices", json={**item, "kind": "etf"}).status_code == 400


def test_today_top_ten_uses_entire_jst_day_and_latest_article_versions(client, monkeypatch):
    monkeypatch.setattr(main, "now", lambda: "2026-11-06T14:00:00Z")
    articles = [
        {
            "title": f"取得済み記事 {i:03}",
            "body": "本文",
            "source": "合成検証",
            "published_at": f"2026-11-05T15:{i:02}:00Z",
            "country": "未特定",
            "category": "その他",
        }
        for i in range(12)
    ]
    assert client.post("/api/news/import", json=articles).status_code == 200
    # The previous JST day must not be included even if an article is recent in UTC.
    assert (
        client.post(
            "/api/news",
            json={**articles[0], "title": "JST前日の記事", "published_at": "2026-11-05T14:59:59Z"},
        ).status_code
        == 200
    )
    summary = client.get("/api/dashboard").json()["summary"]
    assert summary["date_jst"] == "2026-11-06" and summary["total"] == 12
    assert len(summary["top_items"]) == 10
    assert summary["top_items"][0]["title"] == "取得済み記事 011"
    assert summary["economy_notes"] == []
    assert "参考順位" in summary["ranking_method"]


def test_validation_external_errors_and_raw_value_errors_do_not_expose_inputs(
    client, monkeypatch, tmp_path
):
    marker = "PRIVATE_INPUT_OR_CREDENTIAL"
    response = client.post(
        "/api/news", json={"title": "入力検証", "source": "test", "published_at": marker}
    )
    assert response.status_code == 422 and marker not in response.text

    def fail(*args):
        raise ValueError(marker)

    monkeypatch.setattr(providers, "groq", fail)
    article = client.post(
        "/api/news",
        json={"title": "Groq障害確認", "source": "test", "published_at": "2026-01-01T00:00:00Z"},
    ).json()
    response = client.post(f"/api/news/{article['id']}/groq", json={})
    assert response.status_code == 502 and marker not in response.text
    with connect() as db:
        error = get(db, "groq_error", article["id"])
        assert error["error_id"] == response.json()["error_id"]
        assert marker not in json.dumps(error)
    assert marker not in (tmp_path / "logs" / "backend.jsonl").read_text()


def test_legacy_candidate_cannot_bypass_new_adoption_policy(client):
    import pytest

    from backend.app import ml, services
    from backend.app.db import connect, put
    from backend.app.errors import DomainError
    from backend.tests.test_app import STOCK

    with connect("real") as db:
        put(db, "stocks", STOCK["symbol"], STOCK)
        put(
            db,
            "models",
            "legacy-candidate",
            {
                "id": "legacy-candidate",
                "symbol": STOCK["symbol"],
                "eligible": True,
                "reference_model": None,
                "stock_signature": ml.stock_signature(STOCK),
            },
        )
    with pytest.raises(DomainError, match="改善条件"):
        services.activate_model("legacy-candidate", "real")
