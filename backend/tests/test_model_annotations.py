"""Derived labels participate in training and cache identity without future labels."""

from backend.app import classification, ml
from backend.app.db import connect, put
from backend.app.market import HORIZONS

STOCK = {
    "symbol": "TEST",
    "name": "Test Incorporated",
    "market": "XNYS",
    "currency": "USD",
    "benchmark": "BENCH",
    "status": "confirmed",
}


def article():
    return {
        "id": "rss-version",
        "article_id": "rss-article",
        "title": "Test Incorporated announces AI chip growth",
        "body": "New semiconductor demand",
        "category": "未分類",
        "symbols": [],
        "published_at": "2026-01-05T13:00:00Z",
        "feature_at": "2026-01-05T13:00:00Z",
    }


def approve(db, news, annotation):
    event = {
        "schedule": {
            "reaction_session": "2026-01-05",
            "target_closes": {"1": "2026-01-05T21:00:00Z", "20": "2026-02-02T21:00:00Z"},
        },
        "outcomes": [
            {
                "horizon": horizon,
                "status": "確定",
                "available_at": "2026-02-02T21:00:00Z",
                "abnormal_return": float(horizon),
            }
            for horizon in HORIZONS
        ],
    }
    put(
        db,
        "learning",
        "approved",
        {
            "news_id": news["id"],
            "symbol": "TEST",
            "quality": 1,
            "approved_at": "2026-03-02T00:00:00Z",
            "classification_snapshot": annotation,
            "outcome_snapshot": event,
        },
    )


def test_rss_derived_symbols_are_used_before_training_membership_filter(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(classification, "now", lambda: "2026-01-05T13:00:01Z")
    with connect() as db:
        put(db, "stocks", "TEST", STOCK)
        news = article()
        put(db, "news", news["id"], news)
        annotation = classification.annotate_news(db, news, origin="auto")
        approve(db, news, annotation)
        rows = ml.dataset(db, STOCK, "2026-04-01T00:00:00Z")
        assert len(rows) == 1
        assert rows[0]["category"] == "半導体・AI"
        assert rows[0]["classification"]["symbols"] == ["TEST"]
        assert ml.ts(rows[0]["feature_at"]) == ml.ts(annotation["annotated_at"])
        assert news["symbols"] == []  # Original version is never rewritten.


def test_late_manual_training_label_cannot_change_event_time_category(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(classification, "now", lambda: "2026-03-01T00:00:00Z")
    with connect() as db:
        put(db, "stocks", "TEST", STOCK)
        news = article()
        put(db, "news", news["id"], news)
        late = classification.annotate_news(db, {**news, "category": "地政学"})
        approve(db, news, late)
        rows = ml.dataset(db, STOCK, "2026-04-01T00:00:00Z")
        assert len(rows) == 1
        assert rows[0]["category"] == "半導体・AI"
        assert rows[0]["classification"]["origin"] == "rules_retrospective"


def test_similarity_cache_uses_asof_annotation_identity(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NI_EMBEDDING_MODEL", raising=False)
    with connect() as db:
        put(db, "stocks", "TEST", STOCK)
        news = article()
        put(db, "news", news["id"], news)
        monkeypatch.setattr(classification, "now", lambda: "2026-01-05T13:00:01Z")
        first = classification.annotate_news(db, news, origin="auto")
        query = {
            **news,
            "id": "query",
            "article_id": "query",
            "published_at": "2026-01-10T13:00:00Z",
        }
        early = ml.similar(db, query, "2026-02-01T00:00:00Z")
        assert early["items"][0]["symbols"] == ["TEST"]
        assert early["items"][0]["classification"]["id"] == first["id"]
        monkeypatch.setattr(classification, "now", lambda: "2026-03-01T00:00:00Z")
        second = classification.annotate_news(db, {**news, "category": "地政学"})
        assert ml.similar(db, query, "2026-02-01T00:00:00Z") == early
        later = ml.similar(db, query, "2026-03-02T00:00:00Z")
        assert later["items"][0]["category"] == "地政学"
        assert later["items"][0]["classification"]["id"] == second["id"]


def test_replacing_local_model_files_reloads_in_memory_model(tmp_path, monkeypatch):
    from types import SimpleNamespace

    model_path = tmp_path / "model"
    model_path.mkdir()
    weights = model_path / "model.safetensors"
    weights.write_bytes(b"first fixture")
    monkeypatch.setenv("NI_EMBEDDING_MODEL", str(model_path))
    loads = []

    def loader(path, **kwargs):
        assert kwargs == {"device": "cpu", "local_files_only": True, "trust_remote_code": False}
        loaded = SimpleNamespace(weights=weights.read_bytes())
        loads.append(loaded)
        return loaded

    monkeypatch.setattr(
        ml.importlib, "import_module", lambda _: SimpleNamespace(SentenceTransformer=loader)
    )
    first = ml.semantic_model()
    assert ml.semantic_model() is first
    weights.write_bytes(b"replacement fixture of different size")
    second = ml.semantic_model()
    assert second is not first
    assert len(loads) == 2
    assert second.weights == weights.read_bytes()
