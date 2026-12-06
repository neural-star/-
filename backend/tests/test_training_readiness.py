"""Readiness is a preflight, not an adoption claim or a holdout inspection."""

from datetime import datetime, timedelta, timezone

import pytest

from backend.app import ml
from backend.app.db import connect, get, put
from backend.app.model_evaluation import POLICY_VERSION
from backend.app.training_readiness import readiness
from backend.tests.test_ml_evaluation import STOCK, samples


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    with connect("real") as db:
        yield db


def test_zero_data_and_budget_are_reported_without_training_or_reservation(db, monkeypatch):
    monkeypatch.setattr(ml, "dataset", lambda *args: [])
    monkeypatch.setattr(ml, "fit_regression", lambda *args: pytest.fail("must not fit"))
    result = readiness(db, STOCK, "2026-11-15T00:00:00Z")
    assert result["status"] == "data_accumulating"
    assert result["campaign"]["remaining"] == 10
    assert result["count_estimate"] is None
    assert result["adoption_eta"] is None
    assert all(check["current"] == 0 for check in result["checks"] if check["code"] != "budget")
    assert get(db, "evaluation_campaign", POLICY_VERSION) is None


def test_partition_counts_are_the_same_as_actual_training(db, monkeypatch):
    rows = samples()
    monkeypatch.setattr(ml, "dataset", lambda *args: rows)
    result = readiness(db, STOCK, "2026-11-15T00:00:00Z")
    assert result["status"] == "ready_for_training"
    assert get(db, "evaluation_campaign", POLICY_VERSION) is None
    model = ml.train(db, STOCK, "2026-11-15T00:00:00Z")
    checks = {check["code"]: check["current"] for check in result["checks"]}
    for key in ("fitting", "calibration", "test", "blocks"):
        assert checks[key] == model["counts"][key]
    assert checks["diagnostics"] == len(model["report"]["walk_forward"]["folds"])
    assert "使用済み" in " ".join(readiness(db, STOCK, "2026-11-15T00:00:00Z")["blockers"])


def test_many_dense_events_are_not_independent_calendar_blocks(db, monkeypatch):
    rows = samples()
    origin = datetime(2025, 1, 1, tzinfo=timezone.utc)
    for i, row in enumerate(rows):
        date = origin + timedelta(days=i)
        row.update(
            feature_at=date.isoformat(),
            label_available_at=(date + timedelta(days=29)).isoformat(),
            target_at=(date + timedelta(days=28)).isoformat(),
        )
    monkeypatch.setattr(ml, "dataset", lambda *args: rows)
    result = readiness(db, STOCK, "2026-11-15T00:00:00Z")
    assert next(check for check in result["checks"] if check["code"] == "blocks")["passed"] is False
    assert result["evaluation_window"]["minimum_span_sessions"] == 760
    assert result["adoption_eta"] is None


def test_count_estimate_is_only_for_observed_completion_pace_and_not_bulk_import(db, monkeypatch):
    cutoff = datetime(2026, 11, 15, tzinfo=timezone.utc)
    rows = samples()[:20]
    for i, row in enumerate(rows):
        row["label_available_at"] = (cutoff - timedelta(days=29 - i)).isoformat()
    monkeypatch.setattr(ml, "dataset", lambda *args: rows)
    result = readiness(db, STOCK, cutoff.isoformat())
    assert result["count_estimate"]["days"] == 270
    assert result["adoption_eta"] is None
    for row in rows:
        row["label_available_at"] = cutoff.isoformat()
    assert readiness(db, STOCK, cutoff.isoformat())["count_estimate"] is None


def test_exhausted_global_budget_is_read_only_and_never_reset(db, monkeypatch):
    monkeypatch.setattr(ml, "dataset", lambda *args: samples())
    put(db, "evaluation_campaign", POLICY_VERSION, {"used": 10, "limit": 10})
    result = readiness(db, STOCK, "2026-11-15T00:00:00Z")
    assert result["campaign"]["remaining"] == 0
    assert result["status"] == "data_accumulating"
    assert get(db, "evaluation_campaign", POLICY_VERSION)["used"] == 10
