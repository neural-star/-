"""Tests of time provenance and evaluation isolation, without provider network calls."""

from datetime import datetime, timedelta, timezone

import pytest

from backend.app import ml
from backend.app.db import connect, get, put

STOCK = {
    "symbol": "EVAL",
    "name": "評価企業",
    "market": "XNYS",
    "currency": "USD",
    "benchmark": "INDEX",
    "status": "confirmed",
}


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    with connect("real") as conn:
        yield conn


def samples(constant_text=False):
    result = []
    first = datetime(1985, 1, 1, tzinfo=timezone.utc)
    for i in range(400):
        date = first + timedelta(days=i * 30)
        sign = 1 if i % 2 else -1
        result.append(
            {
                "news_id": f"sample-{i}",
                "text": "同じ記事"
                if constant_text
                else ("成長 受注増加" if sign > 0 else "減速 受注低下"),
                "category": "半導体・AI" if i % 3 else "企業決算",
                "published_at": date.isoformat(),
                "feature_at": date.isoformat(),
                "label_available_at": (date + timedelta(days=29)).isoformat(),
                "target_at": (date + timedelta(days=28)).isoformat(),
                "y": [float(sign * h) for h in range(1, 7)],
            }
        )
    return result


def test_walk_forward_is_purged_and_keeps_adoption_block_out(db, monkeypatch):
    rows = samples()
    monkeypatch.setattr(ml, "dataset", lambda *args: rows)
    model = ml.train(db, STOCK, "2024-01-01T00:00:00Z")
    assert model["eligible"]
    report = model["report"]
    assert len(report["walk_forward"]["folds"]) >= 2
    for fold in report["walk_forward"]["folds"]:
        assert ml.ts(fold["train_label_end"]) < ml.ts(fold["test_start"])
        assert not (set(fold["train_ids"]) & set(fold["test_ids"]))
        assert not (set(fold["test_ids"]) & set(model["test_ids"]))
    assert sum(v["count"] for v in report["per_category"].values()) == len(model["test_ids"])
    assert all(v["observations"] == len(model["test_ids"]) for v in report["per_horizon"].values())
    assert report["adoption_rule"]["baseline"] == "旧モデルおよび過去平均の両方"
    assert report["protocol"]["final_holdout_claim"] is False
    assert get(db, "evaluation_usage", model["evaluation_usage_id"])["model_id"] == model["id"]


def test_rejected_candidate_consumes_evaluation_period(db, monkeypatch):
    rows = samples(constant_text=True)
    monkeypatch.setattr(ml, "dataset", lambda *args: rows)
    model = ml.train(db, STOCK, "2024-01-01T00:00:00Z")
    assert model["status"] == "rejected"
    with pytest.raises(ValueError, match="不採用候補"):
        ml.train(db, STOCK, "2024-02-01T00:00:00Z")
    # Changing article identifiers does not make an already viewed time range untouched.
    replacement = [{**r, "news_id": "new-" + r["news_id"]} for r in rows]
    monkeypatch.setattr(ml, "dataset", lambda *args: replacement)
    with pytest.raises(ValueError, match="使用済み"):
        ml.train(db, STOCK, "2024-02-01T00:00:00Z")


def test_historical_text_cannot_use_later_acquisition_as_past_information(db):
    article = {
        "id": "history",
        "title": "半導体 AI 受注増加",
        "body": "記事本文",
        "published_at": "2026-01-05T12:00:00Z",
        "created_at": "2026-03-01T00:00:00Z",
        "symbols": ["EVAL"],
    }
    event = {
        "schedule": {"target_closes": {"1": "2026-01-05T21:00:00Z", "20": "2026-02-02T21:00:00Z"}},
        "outcomes": [
            {"status": "確定", "available_at": "2026-02-02T21:00:00Z", "abnormal_return": float(i)}
            for i in range(6)
        ],
    }
    put(db, "news", article["id"], article)
    put(
        db,
        "learning",
        "review",
        {"news_id": article["id"], "symbol": "EVAL", "quality": 1, "outcome_snapshot": event},
    )
    assert ml.dataset(db, STOCK, "2026-04-01T00:00:00Z") == []
    # Claimed evidence predating the first target permits time-consistent historical training.
    article["feature_at"] = "2026-01-05T13:00:00Z"
    put(db, "news", article["id"], article)
    data = ml.dataset(db, STOCK, "2026-04-01T00:00:00Z")
    assert len(data) == 1 and data[0]["feature_at"] == "2026-01-05T13:00:00+00:00"
    # Evidence arriving after day 1 cannot train a six-output model, even before day 20.
    article["feature_at"] = "2026-01-06T13:00:00Z"
    put(db, "news", article["id"], article)
    assert ml.dataset(db, STOCK, "2026-04-01T00:00:00Z") == []


def test_short_ticker_must_match_a_token():
    stock = {**STOCK, "symbol": "A", "name": "Agilent"}
    assert not ml.related({"title": "Rates are rising", "body": ""}, [stock])
    assert ml.related({"title": "A earnings rise", "body": ""}, [stock]) == []
    assert ml.related({"title": "$A earnings rise", "body": ""}, [stock]) == ["A"]
    assert ml.related({"title": "Agilent earnings rise", "body": ""}, [stock]) == ["A"]


def test_legacy_rejected_models_also_reserve_their_evaluation(db):
    rows = samples()[-24:]
    put(
        db,
        "models",
        "legacy-rejected",
        {
            "id": "legacy-rejected",
            "symbol": "EVAL",
            "status": "rejected",
            "test_start": rows[0]["feature_at"],
            "data_end": rows[-1]["label_available_at"],
            "test_ids": [r["news_id"] for r in rows],
        },
    )
    with pytest.raises(ValueError, match="使用済み"):
        ml.check_unused_evaluation(db, STOCK, rows)


def test_article_versions_are_one_training_sample_and_late_revision_is_excluded(db):
    event = {
        "schedule": {"target_closes": {"1": "2026-01-05T21:00:00Z", "20": "2026-02-02T21:00:00Z"}},
        "outcomes": [
            {"status": "確定", "available_at": "2026-02-02T21:00:00Z", "abnormal_return": float(i)}
            for i in range(6)
        ],
    }
    for version, available in [
        ("v1", "2026-01-05T13:00:00Z"),
        ("v2", "2026-01-05T14:00:00Z"),
        ("v3", "2026-01-06T14:00:00Z"),
    ]:
        article = {
            "id": version,
            "article_id": "same-article",
            "title": "半導体 AI " + version,
            "body": "本文",
            "url": "https://example.com/story",
            "published_at": "2026-01-05T12:00:00Z",
            "feature_at": available,
            "symbols": ["EVAL"],
        }
        put(db, "news", version, article)
        put(
            db,
            "learning",
            version,
            {"news_id": version, "symbol": "EVAL", "quality": 1, "outcome_snapshot": event},
        )
    rows = ml.dataset(db, STOCK, "2026-04-01T00:00:00Z")
    assert len(rows) == 1 and rows[0]["news_id"] == "v2"
    assert (
        ml.article_identity(
            {
                "id": "legacy",
                "article_id": "https://example.com/story",
                "url": "https://example.com/story",
            }
        )
        == rows[0]["article_id"]
    )


def test_revised_article_cannot_evade_used_evaluation(db, monkeypatch):
    rows = [{**r, "article_id": "article-" + r["news_id"]} for r in samples()]
    monkeypatch.setattr(ml, "dataset", lambda *args: rows)
    ml.train(db, STOCK, "2024-01-01T00:00:00Z")
    changed = []
    for row in rows[-24:]:
        shifted = {**row, "news_id": row["news_id"] + "-revision"}
        for field in ["published_at", "feature_at", "label_available_at", "target_at"]:
            shifted[field] = (ml.ts(row[field]) + timedelta(days=1500)).isoformat()
        changed.append(shifted)
    # No time overlap and different version IDs, but the underlying article is already exposed.
    with pytest.raises(ValueError, match="使用済み"):
        ml.check_unused_evaluation(db, STOCK, changed)


def test_analysis_uses_exact_text_availability_not_old_headline_date(db, monkeypatch):
    monkeypatch.setattr(ml, "dataset", lambda *args: samples())
    model = ml.train(db, STOCK, "2024-01-01T00:00:00Z")
    put(db, "active", "EVAL", model["id"])
    article = {
        "id": "updated-story",
        "title": "半導体 AI 成長",
        "body": "本文",
        "published_at": "2020-01-01T12:00:00Z",
        "feature_at": "2023-01-01T12:00:00Z",
    }
    monkeypatch.setattr(
        ml,
        "actuals",
        lambda *args: {
            "schedule": {"target_closes": {str(h): "2025-01-01T21:00:00Z" for h in ml.HORIZONS}}
        },
    )
    monkeypatch.setattr(ml, "similar", lambda *args: {"method": "test", "items": []})
    result = ml.analyze(db, article, STOCK, "2024-01-01T00:00:00Z")
    assert any(f["value"] is not None for f in result["forecasts"])
    future_text = {**article, "feature_at": "2025-01-01T12:00:00Z"}
    result = ml.analyze(db, future_text, STOCK, "2024-01-01T00:00:00Z")
    assert all(f["value"] is None for f in result["forecasts"])
