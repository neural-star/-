"""Full-corpus search keeps exact temporal boundaries while reusing warm work."""

import pytest

from backend.app import classification, ml
from backend.app.db import connect, put


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NI_EMBEDDING_MODEL", raising=False)
    with connect() as db:
        yield db


def article(id, **changes):
    return {
        "id": id,
        "article_id": id,
        "title": "半導体市場 growth earnings",
        "body": "半導体の需要と市場の変化",
        "category": "半導体・AI",
        "symbols": [],
        "published_at": "2026-01-01T00:00:00Z",
        "feature_at": "2026-01-02T00:00:00Z",
        "observed_at": "2026-01-02T00:00:00Z",
        **changes,
    }


def annotate(db, news, id, stamp, category="半導体・AI"):
    item = {
        "id": id,
        "news_id": news["id"],
        "annotated_at": stamp,
        "category": category,
        "symbols": ["TEST"],
        "origin": "auto",
        "classifier_version": "rules-v2",
    }
    put(db, "classification_annotations", id, item)
    return item


def query():
    return article("query", published_at="2026-01-10T00:00:00Z")


def test_batch_annotations_match_single_resolution_and_do_not_hit_variable_limit(database):
    items = []
    for index in range(1100):
        news = article(str(index))
        put(database, "news", news["id"], news)
        items.append(news)
        if index % 3:
            annotate(database, news, "early-" + str(index), "2026-01-03T00:00:00Z")
        if index % 5:
            annotate(database, news, "future-" + str(index), "2026-02-01T00:00:00Z", "地政学")
    snapshot = classification.resolve_annotations(database, items, "2026-01-10T00:00:00Z")
    assert snapshot.valid_until.isoformat() == "2026-02-01T00:00:00+00:00"
    for news in items:
        assert snapshot.annotations[news["id"]] == classification.resolve_annotation(
            database, news, "2026-01-10T00:00:00Z"
        )


def test_forward_now_reuses_full_corpus_without_reloading_it(database, monkeypatch):
    peer = article("one")
    put(database, "news", peer["id"], peer)
    original = ml.article_candidates
    calls = []

    def candidates(*args):
        calls.append(1)
        return original(*args)

    monkeypatch.setattr(ml, "article_candidates", candidates)
    first = ml.similar(database, query(), "2026-01-11T00:00:00Z")
    statements = []
    database.set_trace_callback(statements.append)
    assert ml.similar(database, query(), "2026-01-11T00:01:00Z") == first
    database.set_trace_callback(None)
    assert len(calls) == 1
    assert len(statements) == 6  # two revision snapshots and two indexed cache reads
    assert not any(
        "news_index" in statement or "json_extract" in statement for statement in statements
    )


def test_future_version_becomes_visible_at_exact_boundary(database):
    old = article("old", article_id="one")
    put(database, "news", old["id"], old)
    boundary = "2026-01-08T00:00:00.000001Z"
    newer = article("new", article_id="one", feature_at=boundary, body="半導体市場が急成長")
    put(database, "news", newer["id"], newer)
    first = ml.similar(database, query(), "2026-01-07T00:00:00Z")
    assert [item["id"] for item in first["items"]] == ["old"]
    assert ml.similar(database, query(), "2026-01-08T00:00:00.000000Z") == first
    assert [item["id"] for item in ml.similar(database, query(), boundary)["items"]] == ["new"]


def test_future_annotation_boundary_and_reverse_time(database):
    news = article("one")
    put(database, "news", news["id"], news)
    annotate(database, news, "first", "2026-01-02T00:00:00Z")
    boundary = "2026-01-08T00:00:00.000001Z"
    annotate(database, news, "second", boundary, "地政学")
    early = ml.similar(database, query(), "2026-01-07T00:00:00Z")
    assert early["items"][0]["classification"]["id"] == "first"
    assert ml.similar(database, query(), "2026-01-08T00:00:00Z") == early
    late = ml.similar(database, query(), boundary)
    assert late["items"][0]["classification"]["id"] == "second"
    assert late["items"][0]["category"] == "地政学"
    assert ml.similar(database, query(), "2026-01-07T00:00:00Z") == early


def test_future_insertion_does_not_refit_or_change_historical_idf(database, monkeypatch):
    news = article("one")
    put(database, "news", news["id"], news)
    original = ml.TfidfVectorizer.fit_transform
    fits = []

    def fitting(self, *args, **kwargs):
        fits.append(1)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(ml.TfidfVectorizer, "fit_transform", fitting)
    early = ml.similar(database, query(), "2026-01-11T00:00:00Z")
    future = article("future", feature_at="2026-02-01T00:00:00Z", body="future " * 100)
    put(database, "news", future["id"], future)
    assert ml.similar(database, query(), "2026-01-11T00:00:01Z") == early
    assert len(fits) == 1


def test_direct_record_body_revision_invalidates_cache(database):
    news = article("one")
    put(database, "news", news["id"], news)
    first = ml.similar(database, query(), "2026-01-11T00:00:00Z")
    put(database, "news", news["id"], {**news, "body": "changed 半導体 " * 10})
    second = ml.similar(database, query(), "2026-01-11T00:00:01Z")
    assert first["items"][0]["body"] != second["items"][0]["body"]


def test_current_annotation_append_invalidates_without_using_future_data(database):
    news = article("one")
    put(database, "news", news["id"], news)
    annotate(database, news, "first", "2026-01-02T00:00:00Z")
    early = ml.similar(database, query(), "2026-01-11T00:00:00Z")
    annotate(database, news, "second", "2026-01-03T00:00:00Z", "地政学")
    late = ml.similar(database, query(), "2026-01-11T00:00:01Z")
    assert early["items"][0]["category"] == "半導体・AI"
    assert late["items"][0]["category"] == "地政学"


def test_embedding_cache_invalidates_when_local_model_files_change(database, monkeypatch, tmp_path):
    import numpy as np

    path = tmp_path / "offline-model"
    path.mkdir()
    weights = path / "model.safetensors"
    weights.write_bytes(b"first synthetic fixture")
    monkeypatch.setenv("NI_EMBEDDING_MODEL", str(path))
    encoded = []

    class Model:
        def encode(self, texts, **kwargs):
            encoded.extend(texts)
            assert kwargs["normalize_embeddings"] is True
            return np.asarray([[1.0, 0.0] for _ in texts])

    monkeypatch.setattr(ml, "semantic_model", lambda: Model())
    news = article("one")
    put(database, "news", news["id"], news)
    first = ml.similar(database, query(), "2026-01-11T00:00:00Z")
    assert len(encoded) == 2
    assert ml.similar(database, query(), "2026-01-11T00:00:01Z") == first
    assert len(encoded) == 2
    weights.write_bytes(b"replacement synthetic fixture with a different file size")
    assert ml.similar(database, query(), "2026-01-11T00:00:02Z") == first
    assert len(encoded) == 4


def test_evicted_canonical_cache_rebuilds_instead_of_returning_a_dangling_lookup(database):
    news = article("one")
    put(database, "news", news["id"], news)
    first = ml.similar(database, query(), "2026-01-11T00:00:00Z")
    database.execute("DELETE FROM cache_entries WHERE namespace='similarity'")
    assert ml.similar(database, query(), "2026-01-11T00:00:01Z") == first


def test_rule_version_change_invalidates_retrospective_annotation_lookup(database, monkeypatch):
    news = article("one")
    put(database, "news", news["id"], news)
    annotate(database, news, "future", "2026-02-01T00:00:00Z")
    first = ml.similar(database, query(), "2026-01-11T00:00:00Z")
    assert first["items"][0]["classification"]["origin"] == "rules_retrospective"
    monkeypatch.setattr(classification, "CLASSIFIER_VERSION", "rules-test-next")
    monkeypatch.setattr(ml, "CLASSIFIER_VERSION", "rules-test-next")
    second = ml.similar(database, query(), "2026-01-11T00:00:01Z")
    assert second["items"][0]["classification"]["classifier_version"] == "rules-test-next"
    assert first["items"][0]["classification"]["classifier_version"] != "rules-test-next"
