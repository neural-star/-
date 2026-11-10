"""Synthetic protocol tests; results do not measure real financial performance."""

import copy
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import numpy as np
import pytest

from backend.app import ml
from backend.app import model_evaluation as evaluation
from backend.app.db import connect, get, put
from backend.app.errors import DomainError

STOCK = {"symbol": "SIM", "market": "XNYS", "currency": "USD", "benchmark": "INDEX"}


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    with connect("real") as conn:
        yield conn


def sample_rows(*, count=400, signal=True, seed=20261110):
    rng = np.random.default_rng(seed)
    first = datetime(1985, 1, 1, tzinfo=timezone.utc)
    rows = []
    for index in range(count):
        stamp = first + timedelta(days=index * 30)
        sign = 1 if index % 2 else -1
        noise = rng.standard_t(4, 20) * 1.5
        cumulative = np.cumsum(noise)[np.asarray(ml.HORIZONS) - 1]
        y = sign * np.asarray(ml.HORIZONS) + cumulative * 0.05 if signal else cumulative
        rows.append(
            {
                "news_id": f"event-{index}",
                "article_id": f"article-{index}",
                "text": "成長 受注増加 AI" if sign > 0 else "減速 受注低下 AI",
                "category": "半導体・AI",
                "published_at": stamp.isoformat(),
                "feature_at": stamp.isoformat(),
                "label_available_at": (stamp + timedelta(days=29)).isoformat(),
                "target_at": (stamp + timedelta(days=28)).isoformat(),
                "y": y.tolist(),
            }
        )
    return rows


def test_synthetic_signal_is_detectable_and_artifact_is_not_refitted(db):
    rows = sample_rows()
    with (
        patch.object(ml, "dataset", return_value=rows),
        patch("socket.socket.connect", side_effect=AssertionError("external access")),
    ):
        model = ml.train(db, STOCK, "2024-01-01T00:00:00Z")
    assert model["eligible"], model["report"]["gate"]
    assert len(model["training_ids"]) < len(rows)
    assert not model["report"]["protocol"]["refit_after_evaluation"]
    assert model["report"]["protocol"]["calibration_count"] >= 30
    assert model["counts"]["blocks"] >= 20
    assert all(
        value["lower_bound"] > 0 for value in model["report"]["gate"]["comparisons"].values()
    )
    assert get(db, "evaluation_campaign", evaluation.POLICY_VERSION)["used"] == 1


def test_calibration_never_clamps_unsupported_small_sample_quantile():
    assert evaluation.calibration_radius(np.ones((3, 6))) is None
    assert evaluation.calibration_radius(np.ones((29, 6))) is None
    assert evaluation.calibration_radius(np.ones((30, 6))).tolist() == [1.0] * 6
    assert evaluation.calibration_radius(np.ones((30, 6)), nominal=0.999) is None


def test_folds_and_horizon_guard_are_binding():
    rows = sample_rows(count=100)
    y = np.asarray([r["y"] for r in rows])
    candidate = y * 0.05
    baseline = np.zeros_like(y)
    good_folds = {"folds": [{"normalized_candidate": 0.1, "normalized_past_mean": 1.0}] * 3}
    attempt = {"alpha": evaluation.ATTEMPT_ALPHA}
    groups = list(range(len(y)))
    passed = evaluation.gate(
        y, candidate, {"past_mean": baseline}, np.ones(6), groups, good_folds, 0.02, attempt
    )
    assert passed["status"] == "eligible"
    bad_folds = {"folds": [{"normalized_candidate": 1.2, "normalized_past_mean": 1.0}] * 3}
    failed = evaluation.gate(
        y, candidate, {"past_mean": baseline}, np.ones(6), groups, bad_folds, 0.02, attempt
    )
    assert failed["status"] == "rejected"
    candidate[:, 0] = y[:, 0] * -2
    failed = evaluation.gate(
        y, candidate, {"past_mean": baseline}, np.ones(6), groups, good_folds, 0.02, attempt
    )
    assert not failed["comparisons"]["past_mean"]["horizon_guard"][0]
    assert failed["status"] == "rejected"


def test_insufficient_blocks_do_not_consume_holdout_or_budget(db):
    rows = sample_rows()
    first = datetime(2020, 1, 1, tzinfo=timezone.utc)
    for index, row in enumerate(rows):
        stamp = first + timedelta(days=index * 3)
        row.update(
            feature_at=stamp.isoformat(),
            published_at=stamp.isoformat(),
            target_at=(stamp + timedelta(days=28)).isoformat(),
            label_available_at=(stamp + timedelta(days=29)).isoformat(),
        )
    with patch.object(ml, "dataset", return_value=rows):
        model = ml.train(db, STOCK, "2024-01-01T00:00:00Z")
    assert model["status"] == "insufficient_evidence"
    assert not model["holdout_inspected"]
    assert get(db, "evaluation_campaign", evaluation.POLICY_VERSION) is None
    assert model["report"]["candidate"]["observations"] == 0


def test_global_campaign_is_durable_cross_symbol_and_never_auto_resets(db):
    for index in range(evaluation.CAMPAIGN_LIMIT):
        attempt = evaluation.reserve_attempt(
            db, f"model-{index}", f"symbol-{index}", "2024-01-01T00:00:00Z"
        )
        assert attempt["number"] == index + 1
    assert evaluation.reserve_attempt(db, "extra", "new-symbol", "2025-01-01T00:00:00Z") is None
    put(db, "settings", "main", {"minimum": 500})
    put(db, "active", "SIM", "old-version")
    assert (
        evaluation.reserve_attempt(db, "after-settings-rollback", "SIM", "2026-01-01T00:00:00Z")
        is None
    )


def test_failed_scoring_preserves_reserved_attempt_and_evaluation(db):
    rows = sample_rows()
    with (
        patch.object(ml, "dataset", return_value=rows),
        patch.object(evaluation, "gate", side_effect=RuntimeError("interrupted")),
    ):
        with pytest.raises(RuntimeError):
            ml.train(db, STOCK, "2024-01-01T00:00:00Z")
    db.rollback()
    campaign = get(db, "evaluation_campaign", evaluation.POLICY_VERSION)
    assert campaign["used"] == 1
    with pytest.raises(DomainError, match="使用済み"):
        ml.check_unused_evaluation(db, STOCK, rows[-80:])


def test_small_reproducible_null_and_signal_experiment(db):
    # Ten independent synthetic datasets per condition, not a calibrated proof
    # of the nominal .5% tail or a measure of financial forecasting accuracy.
    results = {"noise": 0, "signal": 0}
    for condition in results:
        for seed in range(10):
            db.execute(
                "DELETE FROM records WHERE kind IN ('models','evaluation_campaign','evaluation_attempts','evaluation_usage')"
            )
            rows = sample_rows(signal=condition == "signal", seed=seed)
            with patch.object(ml, "dataset", return_value=rows):
                model = ml.train(db, STOCK, "2024-01-01T00:00:00Z")
            results[condition] += int(model["eligible"])
    assert results == {"noise": 0, "signal": 10}


def test_bootstrap_resolution_is_checked_and_seed_is_reproducible():
    with pytest.raises(DomainError):
        evaluation.bootstrap_mean_interval(np.arange(20), alpha=0.000001)
    first = evaluation.bootstrap_mean_interval(np.arange(20), seed=42)
    assert first == evaluation.bootstrap_mean_interval(np.arange(20), seed=42)


def test_legacy_active_model_is_reference_only_and_not_silently_reinterpreted(db, monkeypatch):
    rows = sample_rows()
    with patch.object(ml, "dataset", return_value=rows):
        model = ml.train(db, STOCK, "2024-01-01T00:00:00Z")
    legacy = copy.deepcopy(model)
    legacy.pop("policy_version")
    put(db, "models", model["id"], legacy)
    put(db, "active", "SIM", model["id"])
    news = {
        "id": "new",
        "title": "AI 成長",
        "body": "本文",
        "symbols": ["SIM"],
        "published_at": "2023-01-01T00:00:00Z",
        "feature_at": "2023-01-01T00:00:00Z",
    }
    monkeypatch.setattr(ml, "similar", lambda *args: {"items": [], "method": "test"})
    result = ml.analyze(db, news, STOCK, "2023-01-01T01:00:00Z")
    assert all(row["value"] is None for row in result["forecasts"])
    assert "旧版" in result["reason"]
