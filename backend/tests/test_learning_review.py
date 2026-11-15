"""Review discovery uses synthetic local evidence, not independent market labels."""

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from backend.app import learning_review as review
from backend.app import providers, services
from backend.app.db import connect, get, put
from backend.app.errors import DomainError
from backend.app.market import schedule
from backend.app.schemas import NewsIn, PriceIn
from backend.app.security import LocalAccessMiddleware
from backend.tests.test_app import STOCK

STAMP = "2026-03-01T00:00:00Z"


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(review, "now", lambda: STAMP)
    monkeypatch.setattr(providers, "client", lambda: pytest.fail("external request forbidden"))
    app = FastAPI()
    app.include_router(review.router)
    app.add_middleware(LocalAccessMiddleware)

    @app.exception_handler(DomainError)
    def handle_error(request, error):
        return JSONResponse({"detail": error.message}, status_code=error.status_code)

    with connect() as db:
        put(db, "stocks", STOCK["symbol"], STOCK)
        news = services.add_news(
            db,
            NewsIn.model_validate(
                {
                    "title": "TEST earnings report",
                    "body": "TEST earnings increase",
                    "source": "合成検証記事",
                    "url": "https://example.test/article",
                    "published_at": "2026-01-05T13:00:00Z",
                    "symbols": ["TEST"],
                    "historical_available_at": "2026-01-05T13:00:00Z",
                    "provenance_source": "合成検証用の入手根拠・独立した正解データではない",
                }
            ),
            stamp=STAMP,
        )
        sched = schedule(STOCK, news["published_at"])
        days = {sched["baseline"], *sched["targets"].values()}
        prices = []
        from backend.app.market import calendar

        for index, day in enumerate(sorted(days)):
            cal = calendar("XNYS", 2026)
            for symbol in ("TEST", STOCK["benchmark"]):
                prices.append(
                    PriceIn.model_validate(
                        {
                            "symbol": symbol,
                            "session": day,
                            "close": 100 + index,
                            "adjusted": True,
                            "source": "合成価格",
                            "historical_source": "合成時点根拠",
                            "available_at": cal.session_close(day).isoformat(),
                        }
                    )
                )
        services.add_prices(db, prices, stamp=STAMP)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    return client, news


def scan(client):
    response = client.post("/api/learning-review/scan", json={})
    assert response.status_code == 200, response.text
    return client.get("/api/learning-review").json()["items"][0]


def decision(client, candidate, **body):
    return client.post("/api/learning-review/" + candidate["id"] + "/decision", json=body)


def test_discovery_is_opt_in_and_never_assigns_quality_or_training_rows(setup):
    client, _ = setup
    assert client.get("/api/learning-review").json()["total"] == 0
    candidate = scan(client)
    assert candidate["status"] == "ready"
    assert candidate["outcomes_complete_count"] == 6
    assert all(check["passed"] for check in candidate["checks"])
    assert candidate["human_checks"] and "quality" not in candidate
    assert "snapshot" not in candidate and "classification" not in candidate
    with connect() as db:
        assert not db.execute("SELECT 1 FROM records WHERE kind='learning'").fetchone()
    again = scan(client)
    assert again["id"] == candidate["id"]
    assert client.get("/api/learning-review").json()["total"] == 1


@pytest.mark.parametrize(
    "body",
    [
        {"decision": "approve"},
        {"decision": "approve", "quality": 1},
        {"decision": "approve", "attest": True},
    ],
)
def test_approval_requires_human_attestation_and_explicit_quality(setup, body):
    client, _ = setup
    candidate = scan(client)
    assert decision(client, candidate, **body).status_code == 400
    with connect() as db:
        assert get(db, "learning", candidate["id"]) is None


def test_approval_freezes_actuals_and_classification_without_overwrite(setup):
    client, _ = setup
    candidate = scan(client)
    approved = decision(
        client, candidate, decision="approve", attest=True, quality=0.9, note="合成検証上の手動確認"
    )
    assert approved.status_code == 200
    assert approved.json()["quality_source"] == "human_attested"
    with connect() as db:
        frozen = get(db, "learning", candidate["id"])
        assert frozen["quality"] == 0.9 and frozen["review_source"] == "explicit_human_review"
        assert len(frozen["outcome_snapshot"]["outcomes"]) == 6
        assert frozen["classification_snapshot"]["origin"] == "rules_retrospective"
    scan(client)
    assert (
        decision(client, candidate, decision="approve", attest=True, quality=1).status_code == 400
    )
    assert decision(client, candidate, decision="exclude").status_code == 400
    with connect() as db:
        assert get(db, "learning", candidate["id"]) == frozen


def test_exclusions_survive_scan_and_reset_needs_new_approval(setup):
    client, _ = setup
    candidate = scan(client)
    assert (
        decision(client, candidate, decision="exclude", note="関連性を確認できなかった").json()[
            "status"
        ]
        == "excluded"
    )
    assert scan(client)["status"] == "excluded"
    assert decision(client, candidate, decision="reset").json()["status"] == "ready"
    with connect() as db:
        assert get(db, "learning", candidate["id"]) is None
        assert (
            db.execute(
                "SELECT count(*) FROM records WHERE kind='learning_review_audit'"
            ).fetchone()[0]
            == 2
        )


def test_approval_rechecks_expired_stock(setup):
    client, _ = setup
    candidate = scan(client)
    with connect() as db:
        put(db, "stocks", "TEST", {**STOCK, "verification_expires_at": "2026-02-01T00:00:00Z"})
    assert (
        decision(client, candidate, decision="approve", attest=True, quality=1).status_code == 400
    )
    refreshed = scan(client)
    assert refreshed["status"] == "blocked"
    assert any(
        item["code"] == "sbi_confirmed" and not item["passed"] for item in refreshed["checks"]
    )


def test_later_article_revision_blocks_old_candidate(setup):
    client, old = setup
    candidate = scan(client)
    with connect() as db:
        value = {key: old[key] for key in NewsIn.model_fields if key in old}
        services.add_news(db, {**value, "body": "変更された後日の本文"}, stamp=STAMP)
    assert (
        decision(client, candidate, decision="approve", attest=True, quality=1).status_code == 400
    )


def test_missing_prices_and_late_feature_time_are_machine_failures(setup):
    client, news = setup
    with connect() as db:
        # Immutable evidence must never be deleted to emulate missing prices.
        # Evaluate a different benchmark so no old version can supply its labels.
        put(db, "stocks", "TEST", {**STOCK, "benchmark": "MISSING"})
    candidate = scan(client)
    assert candidate["status"] == "blocked" and candidate["outcomes_complete_count"] == 0
    with connect() as db:
        late = {**news, "feature_at": "2026-01-06T00:00:00Z"}
        result = review.evaluate(db, late, STOCK, STAMP)
        assert any(
            item["code"] == "feature_before_response" and not item["passed"]
            for item in result["checks"]
        )


def test_unverified_legacy_provenance_is_not_scored_as_quality(setup):
    _, news = setup
    with connect() as db:
        candidate = review.evaluate(
            db, {**news, "provenance_status": "legacy_unverified"}, STOCK, STAMP
        )
    assert candidate["status"] == "blocked"
    assert "quality" not in candidate
    assert any(item["code"] == "provenance" and not item["passed"] for item in candidate["checks"])


def test_scan_paging_and_page_filters_are_readonly(setup):
    client, _ = setup
    assert (
        client.post("/api/learning-review/scan", json={"limit": 1, "offset": 100}).json()[
            "processed_news"
        ]
        == 0
    )
    candidate = scan(client)
    assert client.get("/api/learning-review?status=ready&limit=1").json()["total"] == 1
    assert client.get("/api/learning-review?status=excluded").json()["total"] == 0
    assert client.get("/api/learning-review?status=ready&symbol=TEST").json()["total"] == 1
    assert client.get("/api/learning-review?symbol=OTHER").json()["total"] == 0
    assert client.get("/api/learning-review?offset=1").json()["items"] == []
    assert (
        client.post(
            "/api/learning-review/scan", json={}, headers={"Origin": "https://evil.example"}
        ).status_code
        == 403
    )
    assert decision(client, candidate, decision="exclude").status_code == 200


def test_excluded_candidate_requires_explicit_reset_before_approval(setup):
    client, _ = setup
    candidate = scan(client)
    assert decision(client, candidate, decision="exclude").status_code == 200
    assert (
        decision(client, candidate, decision="approve", attest=True, quality=1).status_code == 400
    )


def test_get_queue_does_not_write_after_evidence_changes(setup):
    client, _ = setup
    candidate = scan(client)
    with connect() as db:
        put(db, "stocks", "TEST", {**STOCK, "status": "unverified"})
        before = get(db, "learning_review", candidate["id"])
    assert client.get("/api/learning-review").json()["items"][0]["status"] == "ready"
    with connect() as db:
        assert get(db, "learning_review", candidate["id"])["status"] == "ready"
        assert get(db, "learning_review", candidate["id"]) == before
    assert (
        decision(client, candidate, decision="approve", attest=True, quality=1).status_code == 400
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"verification_source": "  "},
        {"verified_at": None},
        {"verified_at": "2026-04-01T00:00:00Z"},
    ],
)
def test_sbi_status_label_alone_is_not_objective_confirmation(setup, changes):
    _, news = setup
    with connect() as db:
        result = review.evaluate(db, news, {**STOCK, **changes}, STAMP)
    assert result["status"] == "blocked"
    assert any(item["code"] == "sbi_confirmed" and not item["passed"] for item in result["checks"])


def add_manual_category(news, stamp, *, id="manual-check", category="地政学"):
    with connect() as db:
        put(
            db,
            "classification_annotations",
            id,
            {
                "id": id,
                "news_id": news["id"],
                "annotated_at": stamp,
                "category": category,
                "symbols": ["TEST"],
                "origin": "manual",
                "classifier_version": "rules-v2",
            },
        )


def test_classification_before_first_close_advances_feature_and_matches_dataset(setup):
    from backend.app import ml

    client, news = setup
    instant = "2026-01-05T13:00:01Z"
    add_manual_category(news, instant)
    candidate = scan(client)
    assert candidate["category"] == "地政学"
    assert ml.ts(candidate["feature_at"]) == ml.ts(instant)
    assert candidate["status"] == "ready"
    assert (
        decision(client, candidate, decision="approve", attest=True, quality=1).status_code == 200
    )
    with connect() as db:
        frozen = get(db, "learning", candidate["id"])
        assert frozen["classification_snapshot"]["category"] == "地政学"
        data = ml.dataset(db, STOCK, "2026-03-01T00:00:01Z")
        assert len(data) == 1
        assert data[0]["category"] == candidate["category"]
        assert ml.ts(data[0]["feature_at"]) == ml.ts(candidate["feature_at"])


@pytest.mark.parametrize(
    "instant", ["2026-01-05T21:00:00Z", "2026-01-05T21:00:00.000001Z", "2026-04-01T00:00:00Z"]
)
def test_late_and_future_classifications_do_not_relabel_historical_review(setup, instant):
    from backend.app import ml

    client, news = setup
    add_manual_category(news, instant)
    candidate = scan(client)
    assert candidate["category"] == "企業決算"
    assert ml.ts(candidate["feature_at"]) == ml.ts(news["feature_at"])


def test_later_annotation_does_not_hide_valid_preclose_classification(setup):
    from backend.app import ml

    client, news = setup
    add_manual_category(news, "2026-01-05T13:00:01Z")
    add_manual_category(news, "2026-01-06T13:00:00Z", id="after-close", category="規制・法律")
    candidate = scan(client)
    assert candidate["category"] == "地政学"
    assert ml.ts(candidate["feature_at"]) == ml.ts("2026-01-05T13:00:01Z")
    assert (
        decision(client, candidate, decision="approve", attest=True, quality=1).status_code == 200
    )
    with connect() as db:
        rows = ml.dataset(db, STOCK, "2026-03-01T00:00:01Z")
    assert len(rows) == 1 and rows[0]["category"] == "地政学"


def test_valid_frozen_classification_survives_newer_preclose_annotation(setup):
    from backend.app import ml

    client, news = setup
    add_manual_category(news, "2026-01-05T13:00:01Z")
    candidate = scan(client)
    assert (
        decision(client, candidate, decision="approve", attest=True, quality=1).status_code == 200
    )
    with connect() as db:
        frozen = get(db, "learning", candidate["id"])
    add_manual_category(news, "2026-01-05T13:30:00Z", id="new-before-close", category="規制・法律")
    with connect() as db:
        rows = ml.dataset(db, STOCK, "2026-03-01T00:00:01Z")
        latest = review.evaluate(db, news, STOCK, STAMP)
        assert get(db, "learning", candidate["id"]) == frozen
    assert rows[0]["category"] == latest["category"] == "地政学"
    assert rows[0]["classification"] == frozen["classification_snapshot"]
    assert ml.ts(rows[0]["feature_at"]) == ml.ts("2026-01-05T13:00:01Z")


@pytest.mark.parametrize(
    "annotated_at", ["2026-01-05T21:00:00Z", "2026-04-01T00:00:00Z", "invalid timestamp"]
)
def test_invalid_frozen_timestamp_falls_back_without_mutating_snapshot(setup, annotated_at):
    from backend.app import ml

    _, news = setup
    add_manual_category(news, "2026-01-05T13:00:01Z")
    snapshot = {"category": "規制・法律", "symbols": ["TEST"], "annotated_at": annotated_at}
    before = dict(snapshot)
    with connect() as db:
        db.execute("PRAGMA query_only=ON")
        annotation, available = ml.learning_annotation(
            db, news, news["feature_at"], "2026-01-05T21:00:00Z", STAMP, snapshot=snapshot
        )
    assert annotation["category"] == "地政学"
    assert available == ml.ts("2026-01-05T13:00:01Z")
    assert snapshot == before
