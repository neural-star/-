"""Timeline normal/failure/boundary tests with isolated synthetic evidence."""

from unittest.mock import patch

import numpy as np
import pytest

from backend.app import event_studies, ml
from backend.app.db import connect, put
from backend.app.errors import DomainError
from backend.app.market import HORIZONS

STOCK = {
    "symbol": "TEST",
    "market": "XNYS",
    "currency": "USD",
    "benchmark": "BENCH",
    "status": "confirmed",
}


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    with connect("real") as conn:
        put(conn, "stocks", "TEST", STOCK)
        yield conn


def article(db, id, *, published="2026-01-05T13:00:00Z", category="企業決算", title="利益拡大"):
    news = {
        "id": id,
        "article_id": id,
        "title": title,
        "body": "本文",
        "symbols": ["TEST"],
        "category": category,
        "published_at": published,
        "feature_at": published,
    }
    put(db, "news", id, news)
    return news


def event(day="2026-01-05", value=1.0, status="確定"):
    return {
        "schedule": {"reaction_session": day},
        "outcomes": [
            {
                "horizon": h,
                "status": status,
                "abnormal_return": value * h if status == "確定" else None,
                "raw_return": 2 * value * h if status == "確定" else None,
                "benchmark_return": value * h if status == "確定" else None,
            }
            for h in HORIZONS
        ],
    }


def test_timeline_empty_pending_and_one_event_are_explicit(db):
    assert all(
        item["count"] == 0 and item["mean_ci"] is None
        for item in event_studies.timeline(db, STOCK, "2026-03-01T00:00:00Z")["items"]
    )
    article(db, "one")
    with patch.object(event_studies, "actuals", return_value=event(status="結果待ち")):
        result = event_studies.timeline(db, STOCK, "2026-03-01T00:00:00Z")
    assert result["event_count"] == 1
    assert all(item["count"] == 0 for item in result["items"])
    # The next stub represents new input evidence, rather than a clock-only read.
    db.execute("DELETE FROM cache_entries WHERE namespace='timeline'")
    with patch.object(event_studies, "actuals", return_value=event()):
        result = event_studies.timeline(db, STOCK, "2026-03-01T00:00:00Z")
    first = result["items"][0]
    assert first["count"] == 1 and first["mean"] == 1.0
    assert first["raw_return_mean"] == 2.0
    assert first["benchmark_return_mean"] == 1.0
    assert first["mean_ci"] is None and first["std"] is None
    assert first["positive_fraction"] is None
    assert "参考" in first["status"]


def test_same_reaction_day_deduplicated_before_category_direction_filters(db):
    article(db, "early", title="利益拡大", category="企業決算")
    article(db, "late", published="2026-01-05T14:00:00Z", title="戦争", category="地政学")
    with patch.object(event_studies, "actuals", return_value=event()):
        all_result = event_studies.timeline(db, STOCK, "2026-03-01T00:00:00Z")
        filtered = event_studies.timeline(db, STOCK, "2026-03-01T00:00:00Z", category="地政学")
    assert all_result["article_count"] == 2 and all_result["event_count"] == 1
    assert all_result["items"][0]["article_count"] == 2
    assert filtered["event_count"] == 0
    assert all_result["excluded_duplicate_articles"] == 1


def test_timeline_excludes_future_news_and_has_direction_validation(db):
    article(db, "future", published="2027-01-01T00:00:00Z")
    assert event_studies.timeline(db, STOCK, "2026-03-01T00:00:00Z")["event_count"] == 0
    with pytest.raises(DomainError):
        event_studies.timeline(db, STOCK, "2026-03-01T00:00:00Z", direction="invented")


def test_cache_reuses_only_completed_research_outcomes_and_respects_asof(db):
    news = article(db, "cache")
    with patch.object(event_studies, "actuals", return_value=event()) as compute:
        first = event_studies.research_actuals(db, STOCK, news, "2026-03-01T00:00:00Z")
        assert event_studies.research_actuals(db, STOCK, news, "2026-03-02T00:00:00Z") == first
        assert compute.call_count == 1
        event_studies.research_actuals(db, STOCK, news, "2026-02-01T00:00:00Z")
        assert compute.call_count == 2
        db.execute(
            "INSERT INTO prices VALUES('TEST','2026-01-05',100,NULL,1,'synthetic','2026-01-05T21:00:00Z')"
        )
        event_studies.research_actuals(db, STOCK, news, "2026-03-02T00:00:00Z")
        assert compute.call_count == 3


def test_reference_mean_ci_distinguishes_sample_spread_and_effective_blocks():
    rows = []
    for index in range(40):
        stamp = (np.datetime64("1985-01-01") + np.timedelta64(index * 80, "D")).astype(
            str
        ) + "T00:00:00Z"
        rows.append({"feature_at": stamp, "y": [float(index % 3)] * 6})
    stats = event_studies.summarize_rows(rows, "XNYS")
    assert all(item["block_count"] >= 20 for item in stats)
    assert all(item["confidence_level"] == 0.95 and item["mean_ci"] is not None for item in stats)
    assert stats[0]["p10"] == 0.0
    assert stats[0]["mean_ci"]["lower_bound"] > stats[0]["p10"]
    clustered = [{**row, "feature_at": "2026-01-05T13:00:00Z"} for row in rows]
    assert all(item["mean_ci"] is None for item in event_studies.summarize_rows(clustered, "XNYS"))


def test_pooled_reference_uses_past_quality_approved_same_market_only(db, monkeypatch):
    other = {**STOCK, "symbol": "OTHER"}
    foreign = {**STOCK, "symbol": "FOREIGN", "market": "XTKS", "currency": "JPY"}
    put(db, "stocks", "OTHER", other)
    put(db, "stocks", "FOREIGN", foreign)
    news = article(db, "now", published="2026-03-01T00:00:00Z")
    previous = {
        "category": "企業決算",
        "feature_at": "2025-01-01T00:00:00Z",
        "target_at": "2025-02-01T00:00:00Z",
        "label_available_at": "2025-02-02T00:00:00Z",
        "y": [1.0] * 6,
    }
    calls = []

    def dataset(db, stock, cutoff):
        calls.append(stock["symbol"])
        return [previous]

    monkeypatch.setattr(ml, "dataset", dataset)
    result = ml.historical_reference(db, news, STOCK, "2026-03-01T01:00:00Z", category="企業決算")
    assert result["status"] == "reference_only" and result["count"] == 2
    assert result["symbol_count"] == 2 and result["target_count"] == 1
    assert calls == ["TEST", "OTHER"]
    assert result["items"][0]["mean_ci"] is None


def test_timeline_cache_expires_on_clock_and_input_revisions(db):
    article(db, "clock")
    with patch.object(
        event_studies, "_calculate_timeline", return_value={"items": [], "asof": "original"}
    ) as compute:
        event_studies.timeline(db, STOCK, "2026-01-05T20:59:00Z")
        event_studies.timeline(db, STOCK, "2026-01-05T20:59:30Z")
        assert compute.call_count == 1
        event_studies.timeline(db, STOCK, "2026-01-05T21:00:00Z")
        assert compute.call_count == 2
        article(db, "incoming")
        event_studies.timeline(db, STOCK, "2026-01-05T21:00:01Z")
        assert compute.call_count == 3
        db.execute(
            "INSERT INTO prices VALUES('TEST','2026-01-05',100,NULL,1,'synthetic','2026-01-05T21:00:00Z')"
        )
        event_studies.timeline(db, STOCK, "2026-01-05T21:00:02Z")
        assert compute.call_count == 4
        event_studies.timeline(db, STOCK, "2026-01-05T19:00:00Z")
        assert compute.call_count == 5


def test_timeline_cache_expires_for_future_news_and_price_availability(db):
    article(db, "future-visible", published="2026-01-05T20:30:00Z")
    db.execute(
        "INSERT INTO prices VALUES('TEST','2026-01-02',100,NULL,1,'synthetic','2026-01-05T20:15:00Z')"
    )
    with patch.object(event_studies, "_calculate_timeline", return_value={"items": []}) as compute:
        event_studies.timeline(db, STOCK, "2026-01-05T20:00:00Z")
        event_studies.timeline(db, STOCK, "2026-01-05T20:14:00Z")
        assert compute.call_count == 1
        event_studies.timeline(db, STOCK, "2026-01-05T20:15:00Z")
        assert compute.call_count == 2
        event_studies.timeline(db, STOCK, "2026-01-05T20:30:00Z")
        assert compute.call_count == 3


def test_completed_research_cache_expires_before_a_stored_future_price(db):
    news = article(db, "future-revision")
    db.execute(
        "INSERT INTO prices VALUES('TEST','2026-01-05',100,NULL,1,'synthetic','2026-03-02T15:00:00Z')"
    )
    with patch.object(event_studies, "actuals", return_value=event()) as compute:
        event_studies.research_actuals(db, STOCK, news, "2026-03-02T14:00:00Z")
        event_studies.research_actuals(db, STOCK, news, "2026-03-02T14:59:00Z")
        assert compute.call_count == 1
        event_studies.research_actuals(db, STOCK, news, "2026-03-02T15:00:00Z")
        assert compute.call_count == 2
