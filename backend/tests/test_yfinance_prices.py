"""Provider fixtures are synthetic; live Yahoo requests are opt-in only."""

from datetime import datetime, timezone
from types import MappingProxyType

import pandas as pd
import pytest
import yfinance as yf
from fastapi.testclient import TestClient

from backend.app import providers, services
from backend.app.errors import DomainError
from backend.app.main import app
from backend.app.yahoo_prices import fetch, provider_symbol
from backend.tests.test_app import STOCK


def sample(adjusted=True):
    columns = {"Close": [100.0, 120.0], "Volume": [1000, 2000]}
    if adjusted:
        columns["Adj Close"] = [90.0, 110.0]
    return pd.DataFrame(
        columns, index=pd.DatetimeIndex(["2026-01-05", "2026-01-06"], tz="America/New_York")
    )


def fake_ticker(monkeypatch, frame, currency="USD"):
    calls = []

    class Ticker:
        history_metadata = MappingProxyType({"currency": currency})

        def history(self, **kwargs):
            calls.append(kwargs)
            return frame

    monkeypatch.setattr(yf, "Ticker", lambda *args, **kwargs: Ticker())
    return calls


def test_explicit_adjusted_series_is_keyless_and_available_only_now(monkeypatch, tmp_path):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("ALPHAVANTAGE_API_KEY", raising=False)
    calls = fake_ticker(monkeypatch, sample())
    started = datetime.now(timezone.utc)
    rows = fetch("TEST", expected_currency="USD")
    assert [row["close"] for row in rows] == [90, 110]
    assert all(row["adjusted"] for row in rows)
    assert all(datetime.fromisoformat(row["available_at"]) >= started for row in rows)
    assert all("yfinance" in row["source"] and "Adj Close" in row["source"] for row in rows)
    assert calls[0]["auto_adjust"] is False and calls[0]["repair"] is False
    assert calls[0]["period"] == "2y" and calls[0]["timeout"] == 20


def test_missing_adjusted_never_relabels_raw(monkeypatch, tmp_path):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    fake_ticker(monkeypatch, sample(adjusted=False))
    rows = fetch("TEST", expected_currency="USD")
    assert all(not row["adjusted"] for row in rows)
    assert rows[0]["close"] == 100


@pytest.mark.parametrize("currency", [None, "GBP", "GBp"])
def test_currency_missing_or_mismatched_fails_closed(monkeypatch, tmp_path, currency):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    fake_ticker(monkeypatch, sample(), currency=currency)
    with pytest.raises(DomainError) as caught:
        fetch("TEST", expected_currency="USD")
    assert caught.value.code == "price_currency_mismatch"


def test_bad_points_are_skipped_and_bad_adjusted_falls_back_to_raw(monkeypatch, tmp_path):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    frame = sample()
    frame.iloc[0, frame.columns.get_loc("Adj Close")] = float("nan")
    frame.iloc[1, frame.columns.get_loc("Adj Close")] = float("inf")
    frame.iloc[1, frame.columns.get_loc("Close")] = -1
    fake_ticker(monkeypatch, frame)
    rows = fetch("TEST", expected_currency="USD")
    assert len(rows) == 1 and rows[0]["adjusted"] is False


def test_empty_and_missing_timezone_are_not_success(monkeypatch, tmp_path):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    fake_ticker(monkeypatch, pd.DataFrame())
    with pytest.raises(DomainError, match="価格がありません"):
        fetch("TEST")
    frame = sample()
    frame.index = frame.index.tz_localize(None)
    fake_ticker(monkeypatch, frame)
    with pytest.raises(DomainError, match="タイムゾーン"):
        fetch("TEST")


@pytest.mark.parametrize("symbol", ["https://127.0.0.1", "a/b", "foo?secret=1", "TEST\n", "a" * 31])
def test_url_like_tickers_never_reach_library(monkeypatch, symbol):
    monkeypatch.setattr(yf, "Ticker", lambda *args, **kwargs: pytest.fail("network"))
    with pytest.raises(DomainError):
        fetch(symbol)


def test_market_alias_resolution():
    assert provider_symbol({"symbol": "7203", "market": "XTKS"}) == "7203.T"
    assert provider_symbol({"symbol": "130A", "market": "XTKS"}) == "130A.T"
    assert (
        provider_symbol(
            {"symbol": "TRACE:XNYS", "market": "XNYS", "price_provider_symbol": "TRACE"}
        )
        == "TRACE"
    )


def test_partial_day_is_excluded_and_benchmark_does_not_need_fake_sbi_status(monkeypatch, tmp_path):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(services, "now", lambda: "2026-11-28T00:00:00Z")
    seen = []

    def provider(symbol, **kwargs):
        seen.append(symbol)
        return [
            {
                "symbol": symbol,
                "session": "2026-11-27",
                "close": 100,
                "adjusted": True,
                "source": "synthetic Yahoo",
                "available_at": "2026-11-27T17:59:00Z",
            },
            {
                "symbol": symbol,
                "session": "2026-11-27",
                "close": 101,
                "adjusted": True,
                "source": "synthetic Yahoo",
                "available_at": "2026-11-27T18:01:00Z",
            },
        ]

    monkeypatch.setattr(providers, "yfinance_prices", provider)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        assert client.post("/api/stocks/import", json=[STOCK]).status_code == 200
        response = client.post("/api/stocks/TEST/benchmark/prices", json={})
        assert response.status_code == 200, response.text
        assert response.json()["count"] == 1 and response.json()["skipped_count"] == 1
        assert seen == [STOCK["benchmark"]]
        assert response.json()["adjusted_count"] == 1
        demo = client.post(
            "/api/stocks/TEST/benchmark/prices", json={}, headers={"X-Workspace": "demo"}
        )
        assert demo.status_code == 400
        assert len(seen) == 1


@pytest.mark.parametrize("source", ["", "  ", "\n"])
def test_confirmed_status_requires_nonblank_verification_source(source):
    from backend.app.schemas import StockIn

    with pytest.raises(ValueError):
        StockIn.model_validate({**STOCK, "verification_source": source})
