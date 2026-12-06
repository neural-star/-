import copy
import json
import sqlite3
from datetime import timedelta
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import main, ml, providers
from backend.app.db import connect, get, now, put
from backend.app.market import actuals, calendar, schedule, ts


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("ALPHAVANTAGE_API_KEY", raising=False)
    monkeypatch.delenv("NI_EMBEDDING_MODEL", raising=False)
    return TestClient(main.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))


STOCK = {
    "symbol": "TEST",
    "name": "テスト企業",
    "market": "XNYS",
    "country": "米国",
    "currency": "USD",
    "sector": "半導体",
    "benchmark": "BENCH",
    "status": "confirmed",
    "verification_source": "テスト用確認元",
    "verified_at": "2026-01-01T00:00:00Z",
}
NEWS = {
    "title": "テスト半導体、利益増加",
    "body": "半導体 AI 利益拡大",
    "source": "テスト用記事",
    "published_at": "2026-01-05T13:00:00Z",
    "symbols": ["TEST"],
}


def stock(client, **overrides):
    item = {**STOCK, **overrides}
    r = client.post("/api/stocks/import", json=[item])
    assert r.status_code == 200, r.text
    return item


def news(client, **overrides):
    r = client.post("/api/news", json={**NEWS, **overrides})
    assert r.status_code == 200, r.text
    return r.json()


def test_calendar_after_close_holidays_early_close():
    s = schedule(STOCK, "2026-11-06T22:00:00Z")
    assert s["reaction_session"] == "2026-11-09"
    assert s["baseline"] == "2026-11-06"
    early = schedule(STOCK, "2026-11-27T18:01:00Z")
    assert early["reaction_session"] == "2026-11-30"
    jp = schedule({"market": "XTKS"}, "2026-11-23T00:00:00Z")
    assert jp["reaction_session"] == "2026-11-24"
    during = schedule(STOCK, "2026-11-06T16:00:00Z")
    assert during["reaction_session"] == "2026-11-06"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1",
        "https://127.0.0.1",
        "https://169.254.169.254/latest",
        "https://localhost/",
        "file:///etc/passwd",
        "https://www.bbc.com@127.0.0.1/",
        "https://www.bbc.com:8443",
        "https://attacker.example",
        "https://www.bbc.com.evil.example",
    ],
)
def test_ssrf_rejected(client, url):
    r = client.post("/api/article", json={"url": url})
    assert r.status_code == 400


def test_private_resolution_rejected(monkeypatch):
    monkeypatch.setattr(
        providers.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("10.0.0.1", 443))]
    )
    with pytest.raises(ValueError, match="内部"):
        providers.validate_url("https://www.bbc.com/article", providers.ARTICLE_HOSTS)


def test_redirect_and_size_limit(monkeypatch):
    monkeypatch.setattr(
        providers.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("8.8.8.8", 443))]
    )
    transport = httpx.MockTransport(
        lambda req: httpx.Response(302, headers={"Location": "https://127.0.0.1/"})
    )
    monkeypatch.setattr(providers, "client", lambda: httpx.Client(transport=transport))
    with pytest.raises(ValueError):
        providers.fetch("https://www.bbc.com/", providers.ARTICLE_HOSTS)
    transport = httpx.MockTransport(lambda req: httpx.Response(200, content=b"x" * 2000001))
    monkeypatch.setattr(providers, "client", lambda: httpx.Client(transport=transport))
    with pytest.raises(ValueError, match="2MB"):
        providers.fetch("https://www.bbc.com/", providers.ARTICLE_HOSTS)


def test_stock_confirmation_and_news_dedup(client):
    bad = {**STOCK, "verification_source": ""}
    assert client.post("/api/stocks/import", json=[bad]).status_code == 422
    stock(client, status="unverified", verification_source="", verified_at=None)
    n = news(client)
    assert news(client)["id"] == n["id"]
    assert (
        client.post("/api/local/analyze", json={"news_id": n["id"], "symbol": "TEST"}).status_code
        == 400
    )
    assert len(client.get("/api/state").json()["news"]) == 1


def test_missing_data_no_fabrication(client):
    stock(client)
    n = news(client, published_at=now())
    r = client.post("/api/local/analyze", json={"news_id": n["id"], "symbol": "TEST"})
    assert r.status_code == 200
    assert all(f["value"] is None for f in r.json()["forecasts"])
    assert (
        client.post("/api/predictions", json={"news_id": n["id"], "symbol": "TEST"}).status_code
        == 400
    )
    assert (
        client.post(
            "/api/learning", json={"news_id": n["id"], "symbol": "TEST", "quality": 1}
        ).status_code
        == 400
    )
    assert client.get("/api/predictions").json()["metrics"] is None


def test_price_validation_and_atomicity(client):
    stock(client)
    valid = {
        "symbol": "TEST",
        "session": "2026-01-05",
        "close": 100,
        "adjusted": True,
        "source": "テスト",
        "historical_source": "合成テストの利用可能時刻",
        "available_at": "2026-01-05T21:00:00Z",
    }
    early = {**valid, "symbol": "BENCH", "available_at": "2026-01-05T20:00:00Z"}
    assert client.post("/api/prices/import", json=[valid, early]).status_code == 400
    assert client.get("/api/state").json()["price_count"] == 0
    assert (
        client.post("/api/prices/import", json=[{**valid, "session": "2026-01-04"}]).status_code
        == 400
    )
    assert client.post("/api/prices/import", json=[{**valid, "close": -1}]).status_code == 422
    assert (
        client.post("/api/news", json={**NEWS, "published_at": "2026-01-05T13:00:00"}).status_code
        == 422
    )
    assert client.post("/api/news", json={**NEWS, "url": "javascript:alert(1)"}).status_code == 422


def test_abnormal_return_and_availability(client):
    stock(client)
    n = news(client)
    items = []
    for symbol, base, end in [("TEST", 100, 110), ("BENCH", 200, 204)]:
        for day, p in [("2026-01-02", base), ("2026-01-05", end)]:
            items.append(
                {
                    "symbol": symbol,
                    "session": day,
                    "close": p,
                    "volume": 1000,
                    "adjusted": True,
                    "source": "テスト",
                    "historical_source": "合成テストの利用可能時刻",
                    "available_at": day + "T21:00:00Z",
                }
            )
    assert client.post("/api/prices/import", json=items).status_code == 200
    with connect() as db:
        before = actuals(db, STOCK, n, "2026-01-05T20:59:00Z")["outcomes"][0]
        after = actuals(db, STOCK, n, "2026-01-05T21:00:00Z")["outcomes"][0]
        assert before["abnormal_return"] is None
        assert after["raw_return"] == pytest.approx(10)
        assert after["benchmark_return"] == pytest.approx(2)
        assert after["abnormal_return"] == pytest.approx(8)
        assert actuals(db, STOCK, n, "2026-01-05T21:00:00Z")["outcomes"][1]["status"] == "結果待ち"
    items[0]["adjusted"] = False
    client.post("/api/prices/import", json=[items[0]])
    with connect() as db:
        assert actuals(db, STOCK, n, now())["outcomes"][0]["abnormal_return"] == pytest.approx(
            8
        )  # raw refresh is a separate series


def test_network_failure_groq_missing_and_cache(client, monkeypatch):
    n = news(client)
    assert client.post("/api/news/" + n["id"] + "/groq", json={}).status_code == 502
    assert "未設定" in client.get("/api/news/" + n["id"]).json()["groq_error"]["message"]
    calls = []

    def groq(n, s):
        calls.append(1)
        return {"result": {"summary": "テスト分析"}, "model": "mock"}

    monkeypatch.setattr(providers, "groq", groq)
    assert client.post("/api/news/" + n["id"] + "/groq", json={}).status_code == 200
    assert client.post("/api/news/" + n["id"] + "/groq", json={}).status_code == 200
    assert len(calls) == 1
    monkeypatch.setattr(
        providers, "rss", lambda p: (_ for _ in ()).throw(httpx.ConnectError("failed"))
    )
    assert client.post("/api/sync/bbc", json={}).status_code == 502


def test_mock_rss_ingestion_and_notifications(client, monkeypatch):
    stock(client)
    client.post("/api/watch", json={"kind": "stock", "target": "TEST"})
    monkeypatch.setattr(providers, "rss", lambda p: [NEWS])
    assert client.post("/api/sync/bbc", json={}).json()["count"] == 1
    assert client.post("/api/sync/bbc", json={}).status_code == 200
    s = client.get("/api/state").json()
    assert len(s["news"]) == 1 and len(s["notifications"]) == 1
    client.post("/api/notifications/read", json={})
    assert client.get("/api/state").json()["notifications"][0]["read"]


def test_groq_schema_and_allowlist(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-placeholder")
    body = {
        "summary": "概要",
        "facts": ["事実"],
        "importance": "重要",
        "economy": "推測",
        "related_stocks": [
            {"symbol": "UNKNOWN", "reason": "仮説", "direction": "不明", "horizon": "5営業日"},
            {"symbol": "TEST", "reason": "仮説", "direction": "上昇", "horizon": "5営業日"},
        ],
        "counter_factors": ["逆風"],
        "uncertainties": ["不確実"],
    }
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(body)}}]}
        )
    )
    monkeypatch.setattr(providers, "client", lambda: httpx.Client(transport=transport))
    result = providers.groq(NEWS, [STOCK])
    assert [s["symbol"] for s in result["result"]["related_stocks"]] == ["TEST"]


def test_real_demo_isolation_and_cross_origin(client):
    assert not client.get("/api/state").json()["news"]
    assert client.get("/api/state", headers={"X-Workspace": "demo"}).json()["news"] == []
    assert (
        client.post(
            "/api/workspaces/demo/initialize", json={}, headers={"X-Workspace": "demo"}
        ).status_code
        == 200
    )
    demo = client.get("/api/state", headers={"X-Workspace": "demo"}).json()
    assert demo["news"] and demo["price_count"]
    assert not client.get("/api/state").json()["news"]
    assert client.post("/api/sync/bbc", json={}, headers={"X-Workspace": "demo"}).status_code == 400
    assert (
        client.post("/api/news", json=NEWS, headers={"Origin": "https://evil.example"}).status_code
        == 403
    )
    assert (
        client.post("/api/news", content="{}", headers={"Content-Type": "text/plain"}).status_code
        == 415
    )
    assert client.get("/api/state", headers={"Host": "attacker.example"}).status_code == 403


@pytest.fixture
def trained(client, monkeypatch):
    # Real TF-IDF/Ridge training over explicit synthetic statistical fixtures.
    # This replaces only the dataset source; it does not stub training or adoption.
    from backend.tests.test_ml_evaluation import samples

    rows = samples()
    monkeypatch.setattr(ml, "dataset", lambda *args: rows)
    headers = {"X-Workspace": "demo"}
    assert (
        client.post("/api/workspaces/demo/initialize", json={}, headers=headers).status_code == 200
    )
    s = client.get("/api/state", headers=headers).json()
    with patch(
        "socket.socket.connect", side_effect=AssertionError("network attempted during local ML")
    ):
        r = client.post("/api/models/train/DEMO", json={}, headers=headers)
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["eligible"], m["report"]
    assert (
        client.post("/api/models/" + m["id"] + "/activate", json={}, headers=headers).status_code
        == 200
    )
    return s, m, headers


def test_training_temporal_purge_and_offline(client, trained):
    s, m, h = trained
    assert not (set(m["training_ids"]) & set(m["test_ids"]))
    assert not (set(m["calibration_ids"]) & set(m["test_ids"]))
    with connect("demo") as db:
        stock = get(db, "stocks", "DEMO")
        rows = ml.dataset(db, stock, now())
        byid = {r["news_id"]: r for r in rows}
        cal_start = min(ts(byid[id]["published_at"]) for id in m["calibration_ids"])
        assert all(
            max(ts(byid[id]["label_available_at"]), ts(byid[id]["target_at"])) < cal_start
            for id in m["training_ids"]
        )
        assert all(
            max(ts(byid[id]["label_available_at"]), ts(byid[id]["target_at"])) < ts(m["test_start"])
            for id in m["training_ids"] + m["calibration_ids"]
        )
    latest = s["news"][0]
    with patch("socket.socket.connect", side_effect=AssertionError("network attempted")):
        result = client.post(
            "/api/local/analyze", json={"news_id": latest["id"], "symbol": "DEMO"}, headers=h
        ).json()
    assert any(f["value"] is not None for f in result["forecasts"])
    assert "文字TF-IDF" in result["similar"]["method"]
    old = client.post(
        "/api/news",
        json={
            **NEWS,
            "title": "過去の予測を作らない合成検証",
            "published_at": "1990-01-02T13:00:00Z",
            "historical_available_at": "1990-01-02T13:00:00Z",
            "provenance_source": "明示した合成検証用の時刻",
            "symbols": ["DEMO"],
        },
        headers=h,
    ).json()
    oldresult = client.post(
        "/api/local/analyze", json={"news_id": old["id"], "symbol": "DEMO"}, headers=h
    ).json()
    assert all(f["value"] is None for f in oldresult["forecasts"])


def test_prediction_lifecycle_snapshot_models_and_learning(client, trained, monkeypatch):
    s, m, h = trained
    latest = s["news"][0]
    client.post("/api/watch", json={"kind": "stock", "target": "DEMO"}, headers=h)
    r = client.post("/api/predictions", json={"news_id": latest["id"], "symbol": "DEMO"}, headers=h)
    assert r.status_code == 200, r.text
    p = r.json()
    serialized = json.dumps(p, sort_keys=True)
    with connect("demo") as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE predictions SET data=? WHERE id=?", ("{}", p["id"]))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM predictions WHERE id=?", (p["id"],))
        # A second adopted-version fixture verifies snapshot behavior across an activation.
        newer = copy.deepcopy(get(db, "models", m["id"]))
        newer.update(
            id="fixture-new-version", reference_model=m["id"], status="candidate", eligible=True
        )
        newer["artifact"]["intercept"] = [float(v) + 1 for v in newer["artifact"]["intercept"]]
        put(db, "models", newer["id"], newer)
    assert (
        client.post("/api/models/fixture-new-version/activate", json={}, headers=h).status_code
        == 200
    )
    with connect("demo") as db:
        saved = json.loads(
            db.execute("SELECT data FROM predictions WHERE id=?", (p["id"],)).fetchone()[0]
        )
        assert json.dumps(saved, sort_keys=True) == serialized
    pending = client.get("/api/predictions", headers=h).json()["items"][0]
    assert all(c["error"] is None for c in pending["comparison"])
    end = ts(p["schedule"]["target_closes"]["20"]) + timedelta(days=1)
    monkeypatch.setattr(main, "now", lambda: end.isoformat())
    cal = calendar("XNYS", end.year)
    prices = []
    with connect("demo") as db:
        base = {
            sym: db.execute(
                "SELECT close FROM prices WHERE symbol=? AND session=?",
                (sym, p["schedule"]["baseline"]),
            ).fetchone()[0]
            for sym in ["DEMO", "DEMO_INDEX"]
        }
    for i, session in enumerate(
        cal.sessions_in_range(p["schedule"]["reaction_session"], end.date().isoformat())
    ):
        for sym in base:
            prices.append(
                {
                    "symbol": sym,
                    "session": session.date().isoformat(),
                    "close": base[sym] * (1 + (i + 1) * (0.002 if sym == "DEMO" else 0.001)),
                    "adjusted": True,
                    "source": "合成テスト",
                    "historical_source": "合成テストの利用可能時刻",
                    "available_at": cal.session_close(session).isoformat(),
                }
            )
    assert client.post("/api/prices/import", json=prices, headers=h).status_code == 200
    with connect("demo") as db:
        before_read = list(db.iterdump())
    awaiting_reconciliation = client.get("/api/predictions", headers=h).json()
    assert awaiting_reconciliation["metrics"] is None
    with connect("demo") as db:
        assert list(db.iterdump()) == before_read
    assert client.post("/api/predictions/reconcile", json={}, headers=h).status_code == 200
    result = client.get("/api/predictions", headers=h).json()
    assert result["metrics"]["count"] == 6
    assert all(
        c["status"] == "確定" and c["error"] is not None for c in result["items"][0]["comparison"]
    )
    assert result["items"][0]["model_version"] == m["id"]
    assert (
        client.post(
            "/api/learning",
            json={"news_id": latest["id"], "symbol": "DEMO", "quality": 1},
            headers=h,
        ).status_code
        == 200
    )
    first_outcomes = result["items"][0]["comparison"]
    prices[-1]["close"] *= 2
    client.post("/api/prices/import", json=[prices[-1]], headers=h)
    assert (
        client.get("/api/predictions", headers=h).json()["items"][0]["comparison"] == first_outcomes
    )
    assert (
        client.post(
            "/api/learning",
            json={
                "news_id": latest["id"],
                "symbol": "DEMO",
                "quality": 1,
                "prediction_id": p["id"],
            },
            headers=h,
        ).status_code
        == 200
    )
    with connect("demo") as db:
        approved = get(db, "learning", latest["id"] + ":DEMO")
        assert approved["prediction_id"] == p["id"]
        assert [o["abnormal_return"] for o in approved["outcome_snapshot"]["outcomes"]] == [
            o["abnormal_return"] for o in first_outcomes
        ]
    assert (
        client.post("/api/models/" + m["id"] + "/rollback", json={}, headers=h).status_code == 200
    )
    assert client.get("/api/state", headers=h).json()["active"]["DEMO"] == m["id"]


def test_training_failure_persisted_and_rejected_not_adopted(client):
    stock(client)
    r = client.post("/api/models/train/TEST", json={})
    assert r.status_code == 400
    assert client.get("/api/state").json()["training_runs"][-1]["status"] == "failed"
    with connect() as db:
        put(
            db,
            "models",
            "bad",
            {"id": "bad", "symbol": "TEST", "eligible": False, "reference_model": None},
        )
    assert client.post("/api/models/bad/activate", json={}).status_code == 400


def test_similarity_excludes_future_articles(client):
    stock(client)
    old = news(client, published_at="2026-01-01T13:00:00Z")
    current = news(client, published_at="2026-01-05T13:00:00Z")
    future = news(client, published_at="2026-01-10T13:00:00Z")
    with connect() as db:
        sims = ml.similar(db, current, now())
        assert [n["id"] for n in sims["items"]] == [old["id"]]
        assert future["id"] not in [n["id"] for n in sims["items"]]


def test_news_polarity_is_not_realized_return(client):
    assert ml.sentiment({"title": "半導体 利益拡大 受注増加", "body": ""}) == "positive"
    assert ml.sentiment({"title": "半導体 利益減少 受注低下", "body": ""}) == "negative"
    assert ml.sentiment({"title": "金融政策について発表", "body": ""}) == "unknown"
    stock(client)
    n = news(client, published_at=now())
    result = client.post("/api/local/analyze", json={"news_id": n["id"]}).json()
    assert result["symbol"] == "TEST"
    assert all(f["value"] is None for f in result["forecasts"])


def test_approved_labels_frozen_and_stock_mapping_guard(client):
    stock(client)
    n = news(
        client,
        historical_available_at=NEWS["published_at"],
        provenance_source="合成テストの履歴証拠",
    )
    cal = calendar("XNYS", 2026)
    sched = schedule(STOCK, n["published_at"])
    items = []
    for i, day in enumerate([sched["baseline"]] + list(sched["targets"].values())):
        for sym in ["TEST", "BENCH"]:
            items.append(
                {
                    "symbol": sym,
                    "session": day,
                    "close": 100 + i * (2 if sym == "TEST" else 1),
                    "adjusted": True,
                    "source": "合成テスト",
                    "historical_source": "合成テストの利用可能時刻",
                    "available_at": cal.session_close(day).isoformat(),
                }
            )
    assert client.post("/api/prices/import", json=items).status_code == 200
    assert (
        client.post(
            "/api/learning", json={"news_id": n["id"], "symbol": "TEST", "quality": 1}
        ).status_code
        == 200
    )
    with connect() as db:
        before = ml.dataset(db, STOCK, now())[0]["y"]
    items[-1]["close"] = 300
    client.post("/api/prices/import", json=[items[-1]])
    with connect() as db:
        assert ml.dataset(db, STOCK, now())[0]["y"] == before
        assert not ml.dataset(db, {**STOCK, "benchmark": "OTHER"}, now())


def test_price_provider_is_keyless_and_keeps_raw_flag(client, monkeypatch):
    stock(client)
    monkeypatch.delenv("ALPHAVANTAGE_API_KEY", raising=False)
    monkeypatch.setattr(
        providers,
        "yfinance_prices",
        lambda *args, **kwargs: [
            {
                "symbol": "TEST",
                "session": "2026-01-05",
                "close": 110,
                "volume": 1000,
                "adjusted": False,
                "source": "Yahoo test",
                "available_at": "2026-01-05T21:00:00Z",
            }
        ],
    )
    r = client.post("/api/stocks/TEST/prices", json={})
    assert r.status_code == 200 and "未調整" in r.json()["note"]
    with connect() as db:
        assert db.execute("SELECT adjusted FROM prices").fetchone()[0] == 0


def test_rss_parsing_and_xml_entity_rejection(monkeypatch):
    xml = b"<rss><channel><item><title>Example</title><link>https://www.bbc.com/story</link><description>Summary</description><pubDate>Fri, 06 Nov 2026 10:00:00 GMT</pubDate></item></channel></rss>"
    monkeypatch.setattr(providers, "fetch", lambda *args: xml)
    result = providers.rss("bbc")
    assert result[0]["title"] == "Example" and result[0]["occurred_at"] is None
    from defusedxml.common import DefusedXmlException

    monkeypatch.setattr(
        providers,
        "fetch",
        lambda *args: b'<!DOCTYPE rss [<!ENTITY x SYSTEM "file:///etc/passwd">]><rss>&x;</rss>',
    )
    with pytest.raises(DefusedXmlException):
        providers.rss("bbc")
