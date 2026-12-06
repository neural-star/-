"""Router extraction preserves request validation and transaction/clock behavior."""

import sqlite3
import threading
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from backend.app import api_dependencies, main
from backend.app.db import all_records, connect, get
from backend.tests.test_app import STOCK


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    return TestClient(main.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))


def test_invalid_workspace_never_opens_route_database(client, monkeypatch):
    monkeypatch.setattr(
        api_dependencies, "connect", lambda mode: pytest.fail("invalid workspace opened DB")
    )
    response = client.get("/api/news/search", headers={"X-Workspace": "../real"})
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_input"
    response = client.post("/api/stocks/import", json=[STOCK], headers={"X-Workspace": "invalid"})
    assert response.status_code == 400


def test_stock_batch_failure_rolls_back_all_items_and_closes_connection(client, monkeypatch):
    assert client.post("/api/stocks/import", json=[STOCK]).status_code == 200
    opened = []
    closed_on_own_thread = []

    @contextmanager
    def track(mode):
        try:
            with connect(mode) as db:
                opened.append((db, threading.get_ident()))
                yield db
        finally:
            # Inspect the closed connection on the worker that created it.
            assert threading.get_ident() == opened[-1][1]
            with pytest.raises(sqlite3.ProgrammingError, match="closed"):
                opened[-1][0].execute("SELECT 1")
            closed_on_own_thread.append(True)

    monkeypatch.setattr(api_dependencies, "connect", track)
    second = {**STOCK, "symbol": "SECOND"}
    incompatible = {**STOCK, "market": "XTKS", "currency": "JPY"}
    response = client.post("/api/stocks/import", json=[second, incompatible])
    assert response.status_code == 400
    assert len(opened) == 1
    assert closed_on_own_thread == [True]
    with connect() as db:
        assert get(db, "stocks", "SECOND") is None
        assert get(db, "stocks", "TEST")["market"] == "XNYS"
        assert len(all_records(db, "stock_audit")) == 1


def test_clock_override_is_used_after_router_extraction(client, monkeypatch):
    instant = "2026-11-05T18:00:00+00:00"
    monkeypatch.setattr(main, "now", lambda: instant)
    response = client.post(
        "/api/news",
        json={
            "title": "Route clock regression",
            "source": "Synthetic fixture",
            "body": "No external I/O",
            "published_at": "2026-11-05T17:00:00+00:00",
        },
        headers={"X-Workspace": "demo"},
    )
    assert response.status_code == 200
    assert response.json()["observed_at"] == instant
    id = response.json()["id"]
    with connect("demo") as db:
        assert get(db, "news", id)["observed_at"] == instant
    with connect("real") as db:
        assert get(db, "news", id) is None


def test_extracted_routes_preserve_generated_operation_ids():
    expected = {
        ("/api/news", "post"): "create_news_api_news_post",
        ("/api/news/search", "get"): "search_news_api_news_search_get",
        ("/api/news/{id}", "get"): "news_detail_api_news__id__get",
        ("/api/news/{id}/groq", "post"): "groq_analysis_api_news__id__groq_post",
        ("/api/stocks/import", "post"): "import_stocks_api_stocks_import_post",
        ("/api/prices/import", "post"): "import_prices_api_prices_import_post",
        ("/api/stocks/{symbol}/prices", "post"): "fetch_prices_api_stocks__symbol__prices_post",
    }
    paths = main.app.openapi()["paths"]
    for (path, method), operation_id in expected.items():
        assert paths[path][method]["operationId"] == operation_id
