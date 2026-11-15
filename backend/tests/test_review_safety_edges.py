"""Independent invariants for the November preflight and temporal split changes."""

from datetime import datetime, timedelta, timezone

from backend.app import ml, model_evaluation
from backend.app.db import connect
from backend.app.training_readiness import readiness
from backend.tests.test_ml_evaluation import STOCK, samples


def test_readiness_works_on_query_only_database_without_reserving_holdout(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(ml, "dataset", lambda *args: samples())

    def forbidden(*args, **kwargs):
        raise AssertionError("preflight must not fit or reserve holdout")

    monkeypatch.setattr(model_evaluation, "reserve_attempt", forbidden)
    monkeypatch.setattr(ml, "fit_regression", forbidden)
    with connect() as db:
        db.execute("PRAGMA query_only=ON")
        before = db.total_changes
        result = readiness(db, STOCK, "2026-11-15T00:00:00Z")
        assert result["status"] == "ready_for_training"
        assert result["adoption_eta"] is None
        assert db.total_changes == before


def test_shared_splits_purge_all_labels_crossing_the_next_feature_boundary():
    first = datetime(2025, 1, 1, tzinfo=timezone.utc)
    rows = [
        {
            "news_id": str(index),
            "feature_at": (first + timedelta(days=index)).isoformat(),
            "label_available_at": (first + timedelta(days=index + 7)).isoformat(),
            "target_at": (first + timedelta(days=index + 6)).isoformat(),
        }
        for index in range(100)
    ]
    fitting, calibration, test, development = ml.training_partition(rows)
    test_boundary = min(ml.ts(row["feature_at"]) for row in test)
    calibration_boundary = min(ml.ts(row["feature_at"]) for row in calibration)
    assert all(ml.label_end(row) < test_boundary for row in development)
    assert all(ml.label_end(row) < calibration_boundary for row in fitting)
    assert not ({row["news_id"] for row in fitting} & {row["news_id"] for row in calibration})
    assert not ({row["news_id"] for row in development} & {row["news_id"] for row in test})
    # The formerly adjacent training rows ending on/after the boundary are removed.
    assert len(development) < int(len(rows) * 0.8)
    for train, validation in ml.diagnostic_partitions(rows):
        boundary = min(ml.ts(row["feature_at"]) for row in validation)
        assert all(ml.label_end(row) < boundary for row in train)
