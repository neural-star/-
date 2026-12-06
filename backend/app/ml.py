"""CPU-only local inference/training. This module performs no HTTP requests.
Artifacts are JSON coefficients/vocabulary, never externally supplied pickle files.
"""

import hashlib
import importlib
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import Ridge

from . import model_evaluation as evaluation
from .cache import cached_value, fingerprint, revision_token, store_cached
from .classification import (
    CATEGORIES as CATEGORIES,
)
from .classification import (
    CLASSIFIER_VERSION,
    resolve_annotation,
    resolve_annotations,
    retrospective_annotation,
)
from .classification import (
    classify as classify,
)
from .classification import (
    related as related,
)
from .classification import (
    sentiment as sentiment,
)
from .db import all_records, get, put, settings, uid
from .errors import DomainError
from .market import HORIZONS, actuals, ts
from .repository import article_candidates, next_article_availability


def content(news):
    return news["title"] + "\n" + news.get("body", "")


def stock_signature(stock):
    return [stock["symbol"], stock["market"], stock["currency"], stock["benchmark"]]


def feature_time(news):
    """Earliest evidenced time this exact text could have been used, never its headline date alone."""
    value = news.get("feature_at") or news.get("observed_at") or news.get("created_at")
    return max(ts(news["published_at"]), ts(value)) if value else None


def article_identity(news):
    # Older migrated articles used raw URLs while new records use hashed IDs.
    # Canonicalizing URL identity here keeps revisions together across that upgrade.
    if news.get("url"):
        return hashlib.sha256(news["url"].split("#")[0].encode()).hexdigest()
    return news.get("article_id") or news["id"]


_SEMANTIC = {}


def semantic_model():
    path = os.environ.get("NI_EMBEDDING_MODEL", "")
    if not path:
        return None
    p = Path(path).resolve()
    if not p.is_dir():
        raise DomainError("ローカル埋め込みモデルのディレクトリがありません")
    key = (str(p), _model_digest(None))
    if key not in _SEMANTIC:
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        try:
            SentenceTransformer = importlib.import_module(
                "sentence_transformers"
            ).SentenceTransformer
        except ImportError as e:
            raise DomainError("uv sync --locked --extra semantic の実行が必要です") from e
        loaded = SentenceTransformer(
            str(p), device="cpu", local_files_only=True, trust_remote_code=False
        )
        # Replacing model files in the same directory must invalidate the
        # in-memory model as well as its persisted vector cache.
        _SEMANTIC.clear()
        _SEMANTIC[key] = loaded
    return _SEMANTIC[key]


def _model_digest(model):
    """Hash local model contents once per changed file inventory, never a remote ID."""
    path = os.environ.get("NI_EMBEDDING_MODEL")
    if not path:
        return fingerprint(type(model).__module__, type(model).__qualname__)
    root = Path(path).resolve()
    files = sorted(p for p in root.rglob("*") if p.is_file())
    signature = tuple(
        (str(p.relative_to(root)), p.stat().st_size, p.stat().st_mtime_ns) for p in files
    )
    key = (str(root), signature)
    if key not in _MODEL_DIGESTS:
        digest = hashlib.sha256()
        for file in files:
            digest.update(str(file.relative_to(root)).encode())
            with file.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
        _MODEL_DIGESTS.clear()
        _MODEL_DIGESTS[key] = digest.hexdigest()
    return _MODEL_DIGESTS[key]


_MODEL_DIGESTS = {}


def similar(db, news, asof):
    cutoff = ts(asof)
    model_id = (
        _model_digest(None)
        if os.environ.get("NI_EMBEDDING_MODEL")
        else "char-tfidf-query-corpus-v2"
    )
    revisions = (revision_token(db, "news"), revision_token(db, "classification_annotations"))
    # A forward-moving now can reuse the exact same visible corpus. Do not round
    # time: a future article or annotation can become available one microsecond
    # later. Revision counters catch inserts/edits between calls.
    lookup_key = fingerprint("similarity-window-v1", CLASSIFIER_VERSION, model_id, news, revisions)
    lookup = cached_value(db, "similarity_lookup", lookup_key)
    if (
        lookup
        and ts(lookup["valid_from"]) <= cutoff
        and (lookup["valid_until"] is None or cutoff < ts(lookup["valid_until"]))
    ):
        cached = cached_value(db, "similarity", lookup["key"])
        if cached is not None and revisions == (
            revision_token(db, "news"),
            revision_token(db, "classification_annotations"),
        ):
            return cached
    peers = article_candidates(db, news["published_at"], asof, article_identity(news))
    peers = [
        peer
        for peer in peers
        if peer["id"] != news["id"]
        and (available := feature_time(peer)) is not None
        and available <= cutoff
    ]
    if not peers:
        return {"method": "未計算", "items": []}
    annotations = resolve_annotations(db, [news, *peers], asof)
    peers = [
        {
            **peer,
            "category": annotations.annotations[peer["id"]]["category"],
            "symbols": annotations.annotations[peer["id"]]["symbols"],
            "classification": annotations.annotations[peer["id"]],
        }
        for peer in peers
    ]
    texts = [content(news)] + [content(peer) for peer in peers]
    query_annotation = annotations.annotations[news["id"]]
    # Canonical cache still fingerprints the complete eligible corpus. An
    # unrelated future insertion invalidates the fast lookup conservatively,
    # but never changes historical IDF or forces another fit for the same corpus.
    key = fingerprint(
        model_id,
        texts,
        [peer["id"] for peer in peers],
        news["id"],
        [peer["classification"] for peer in peers],
        query_annotation,
        "asof-resolved-annotations-v1",
    )
    next_article = next_article_availability(db, news["published_at"], asof)
    boundaries = [
        value
        for value in [
            annotations.valid_until,
            datetime.fromtimestamp(next_article, timezone.utc)
            if next_article is not None
            else None,
        ]
        if value is not None
    ]
    valid_until = min(boundaries).isoformat() if boundaries else None
    store_cached(
        db,
        "similarity_lookup",
        lookup_key,
        {"key": key, "valid_from": cutoff.isoformat(), "valid_until": valid_until},
        maximum=200,
    )
    cached = cached_value(db, "similarity", key)
    if cached is not None:
        return cached
    model = semantic_model()
    if model:
        rows = [news, *peers]
        vectors = [None] * len(rows)
        missing, keys = [], []
        for index, row in enumerate(rows):
            vector_key = fingerprint(model_id, row["id"], content(row), "content-v1")
            vector = cached_value(db, "embedding", vector_key)
            if vector is None:
                missing.append(index)
                keys.append(vector_key)
            else:
                vectors[index] = vector
        for offset in range(0, len(missing), 64):
            indexes = missing[offset : offset + 64]
            encoded = model.encode(
                [texts[i] for i in indexes], normalize_embeddings=True, show_progress_bar=False
            )
            for index, vector_key, vector in zip(
                indexes, keys[offset : offset + 64], encoded, strict=True
            ):
                value = np.asarray(vector, dtype=float).tolist()
                vectors[index] = value
                store_cached(db, "embedding", vector_key, value)
        matrix = np.asarray(vectors, dtype=float)
        scores = matrix[1:] @ matrix[0]
        method = "ローカル多言語埋め込み・コサイン類似度"
    else:
        sparse_vectors = csr_matrix(
            TfidfVectorizer(analyzer="char", ngram_range=(2, 4), max_features=12000).fit_transform(
                texts
            )
        )
        scores = (sparse_vectors[1:] @ sparse_vectors[0].T).toarray().ravel()
        method = "文字TF-IDF（語句の近さ。意味検索モデル未導入）"
    order = np.argsort(-scores, kind="stable")[:8]
    result = {
        "method": method,
        "items": [
            {**peers[i], "similarity": round(float(scores[i]), 4)} for i in order if scores[i] > 0
        ],
    }
    store_cached(db, "similarity", key, result, maximum=200)
    return result


def learning_annotation(db, news, feature_at, first_close, cutoff, snapshot=None):
    """Use only pre-response annotations, preferring a valid frozen approval.

    Stored annotation timestamps have datetime/microsecond precision. Resolve
    strictly before the first response close and no later than the caller's
    cutoff, so a later annotation cannot hide an earlier usable classification.
    """
    feature = ts(feature_at)
    close = ts(first_close)
    limit = min(ts(cutoff), close - timedelta(microseconds=1))
    annotation = None
    if (
        isinstance(snapshot, dict)
        and isinstance(snapshot.get("category"), str)
        and isinstance(snapshot.get("symbols"), list)
    ):
        try:
            observed = snapshot.get("annotated_at")
            effective = max(feature, ts(observed)) if observed is not None else feature
            if effective <= ts(cutoff) and effective < close:
                annotation = snapshot
        except (TypeError, ValueError):
            pass
    if annotation is None:
        annotation = resolve_annotation(db, news, asof=limit.isoformat())
        observed = annotation.get("annotated_at")
        if observed and ts(observed) > limit:
            # Legacy fallback metadata can carry a later creation time despite
            # an explicitly evidenced earlier article feature time. That is not
            # an available annotation; derive frozen rules from the known text.
            annotation = retrospective_annotation(news)
    observed = annotation.get("annotated_at")
    effective = max(feature, ts(observed)) if observed else feature
    return annotation, effective


def dataset(db, stock, cutoff):
    representatives = {}
    approved = {
        r["news_id"]: r
        for r in all_records(db, "learning")
        if r["symbol"] == stock["symbol"]
        and r["quality"] >= settings(db)["quality"]
        and r.get("stock_signature", stock_signature(stock)) == stock_signature(stock)
        and (not r.get("approved_at") or ts(r["approved_at"]) <= ts(cutoff))
    }
    for news in all_records(db, "news"):
        if news["id"] not in approved:
            continue
        available = feature_time(news)
        if available is None or available >= ts(cutoff):
            continue
        event = approved[news["id"]].get("outcome_snapshot") or actuals(db, stock, news, cutoff)
        annotation, available = learning_annotation(
            db,
            news,
            available,
            event["schedule"]["target_closes"]["1"],
            cutoff,
            snapshot=approved[news["id"]].get("classification_snapshot"),
        )
        if annotation.get("origin") == "rules_retrospective":
            annotation = {
                **annotation,
                "symbols": sorted(set(news.get("symbols", [])) | set(related(news, [stock]))),
            }
        if stock["symbol"] not in annotation["symbols"] or available >= ts(cutoff):
            continue
        if available >= ts(event["schedule"]["target_closes"]["1"]):
            continue
        if all(
            x["status"] == "確定" and ts(x["available_at"]) <= ts(cutoff) for x in event["outcomes"]
        ):
            article_id = article_identity(news)
            reaction = event["schedule"].get("reaction_session", available.date().isoformat())
            row = {
                "news_id": news["id"],
                "article_id": article_id,
                "text": content(news),
                "category": annotation["category"],
                "classification": annotation,
                "event_id": stock["symbol"] + ":" + reaction,
                "published_at": news["published_at"],
                "feature_at": available.isoformat(),
                "label_available_at": max(
                    ts(x["available_at"]) for x in event["outcomes"]
                ).isoformat(),
                "target_at": event["schedule"]["target_closes"]["20"],
                "y": [x["abnormal_return"] for x in event["outcomes"]],
            }
            previous = representatives.get(article_id)
            if previous is None or (ts(row["feature_at"]), row["news_id"]) > (
                ts(previous["feature_at"]),
                previous["news_id"],
            ):
                representatives[article_id] = row
    # Multiple publishers share one daily-close response. Select the earliest
    # available representative deterministically instead of multiplying labels.
    events = {}
    for row in sorted(representatives.values(), key=lambda r: (ts(r["feature_at"]), r["news_id"])):
        if row["event_id"] not in events:
            events[row["event_id"]] = {**row, "source_article_ids": [row["article_id"]]}
        else:
            events[row["event_id"]]["source_article_ids"].append(row["article_id"])
    return list(events.values())


def metrics(y, predicted, lower=None, upper=None):
    y, predicted = np.asarray(y), np.asarray(predicted)
    err = y - predicted
    return {
        "count": len(y),
        "observations": int(y.size),
        "mae": float(np.mean(np.abs(err))),
        "mse": float(np.mean(err**2)),
        "rmse": float(np.sqrt(np.mean(err**2))),
        "direction_accuracy": float(np.mean(np.sign(y) == np.sign(predicted))),
        "coverage": float(np.mean((y >= lower) & (y <= upper))) if lower is not None else None,
    }


def vectorizer(artifact):
    v = TfidfVectorizer(analyzer="char", ngram_range=(2, 4), vocabulary=artifact["vocabulary"])
    # Fit only to initialize internal transformer, then restore the training-only IDF.
    v.fit(["初期化 dummy"])
    v.idf_ = np.asarray(artifact["idf"])
    return v


def predict_artifact(artifact, texts):
    x = vectorizer(artifact).transform(texts)
    return np.asarray(x @ np.asarray(artifact["coef"]).T) + np.asarray(artifact["intercept"])


def fit_regression(rows):
    v = TfidfVectorizer(analyzer="char", ngram_range=(2, 4), max_features=6000)
    x = csr_matrix(v.fit_transform([r["text"] for r in rows]))
    y = np.asarray([r["y"] for r in rows])
    ridge = Ridge(alpha=2.0, solver="lsqr").fit(x, y)
    return v, x, y, ridge


def label_end(row):
    return max(ts(row["label_available_at"]), ts(row["target_at"]))


def training_partition(rows):
    """Pure split used by both training and the read-only readiness report."""
    split = int(len(rows) * 0.8)
    test = rows[split:]
    if not test:
        return [], [], [], []
    boundary = min(ts(r["feature_at"]) for r in test)
    development = [r for r in rows[:split] if label_end(r) < boundary]
    cal_start = max(1, int(len(development) * 0.8))
    calibration = development[cal_start:]
    if not calibration:
        return [], [], test, development
    cal_boundary = min(ts(r["feature_at"]) for r in calibration)
    fitting = [r for r in development[:cal_start] if label_end(r) < cal_boundary]
    return fitting, calibration, test, development


def diagnostic_partitions(rows):
    """Predeclared development windows; no scoring or holdout inspection."""
    result = []
    for start, end in [(0.4, 0.6), (0.6, 0.8), (0.8, 1.0)]:
        test = rows[int(len(rows) * start) : int(len(rows) * end)]
        if len(test) < 10:
            continue
        boundary = ts(test[0]["feature_at"])
        fitting = [r for r in rows[: int(len(rows) * start)] if label_end(r) < boundary]
        if len(fitting) >= 30:
            result.append((fitting, test))
    return result


def walk_forward(rows):
    """Fixed-model diagnostics on development data only; never used to tune against the holdout."""
    folds = []
    for fitting, test in diagnostic_partitions(rows):
        boundary = ts(test[0]["feature_at"])
        v, _, y, model = fit_regression(fitting)
        actual = np.asarray([r["y"] for r in test])
        predicted = model.predict(v.transform([r["text"] for r in test]))
        mean = np.tile(y.mean(axis=0), (len(test), 1))
        scale = evaluation.horizon_scale(y)
        folds.append(
            {
                "train_count": len(fitting),
                "test_count": len(test),
                "train_ids": [r["news_id"] for r in fitting],
                "test_ids": [r["news_id"] for r in test],
                "train_label_end": max(label_end(r) for r in fitting).isoformat(),
                "test_start": boundary.isoformat(),
                "test_end": max(label_end(r) for r in test).isoformat(),
                "candidate": metrics(actual, predicted),
                "past_mean": metrics(actual, mean),
                "normalized_candidate": float(
                    evaluation.normalized_loss(actual, predicted, scale).mean()
                ),
                "normalized_past_mean": float(
                    evaluation.normalized_loss(actual, mean, scale).mean()
                ),
            }
        )
    return {
        "folds": folds,
        "status": "診断済み" if len(folds) == 3 else "3期間の診断データ不足",
        "purpose": "開発期間の固定モデル診断。最終的な実市場性能の証明ではありません。",
    }


def check_unused_evaluation(db, stock, test):
    start = min(ts(r["feature_at"]) for r in test)
    end = max(label_end(r) for r in test)
    ids = {r["news_id"] for r in test}
    article_ids = {r.get("article_id", r["news_id"]) for r in test}
    known_articles = {n["id"]: article_identity(n) for n in all_records(db, "news")}
    usages = all_records(db, "evaluation_usage")
    # Older installed versions have models but no evaluation ledger; their inspected
    # test blocks must not become 'untouched' merely because the app was upgraded.
    for model in all_records(db, "models"):
        if (
            model.get("holdout_inspected", True)
            and not model.get("evaluation_usage_id")
            and model.get("test_start")
            and model.get("data_end")
        ):
            usages.append(
                {
                    "symbol": model["symbol"],
                    "start": model["test_start"],
                    "end": model["data_end"],
                    "news_ids": model.get("test_ids", []),
                    "article_ids": model.get("test_article_ids", []),
                }
            )
    for usage in usages:
        if usage["symbol"] != stock["symbol"]:
            continue
        overlap = start <= ts(usage["end"]) and end >= ts(usage["start"])
        used_articles = set(usage.get("article_ids", [])) | {
            known_articles.get(n, n) for n in usage["news_ids"]
        }
        if (
            overlap
            or ids.intersection(usage["news_ids"])
            or article_ids.intersection(used_articles)
        ):
            raise DomainError(
                "評価期間は過去の候補評価で使用済みです。不採用候補も含め、新しい未使用の期間が必要です"
            )
    return start, end


def train(db, stock, cutoff):
    cfg = settings(db)
    rows = dataset(db, stock, cutoff)
    minimum = max(evaluation.TRAIN_MINIMUM, cfg["minimum"])
    if len(rows) < minimum:
        raise DomainError(
            f"データ不足: 時点証拠と全期間実績を満たす完了イベント{len(rows)}件 / 最低{minimum}件（同じ銘柄・反応営業日の記事は1件）"
        )
    fitting, calibration, test, train_rows = training_partition(rows)
    boundary = min(ts(r["feature_at"]) for r in test)
    if not calibration:
        raise DomainError("時間分離後の区間校正データが不足しています")
    if (
        len(fitting) < evaluation.FIT_MINIMUM
        or len(calibration) < evaluation.CALIBRATION_MINIMUM
        or len(test) < evaluation.TEST_MINIMUM
    ):
        raise DomainError(
            f"時間分離・パージ後のデータ不足: 学習{len(fitting)}/{evaluation.FIT_MINIMUM}、校正{len(calibration)}/{evaluation.CALIBRATION_MINIMUM}、評価{len(test)}/{evaluation.TEST_MINIMUM}"
        )
    diagnostics = walk_forward(train_rows)
    groups = evaluation.block_ids(test, stock["market"])
    blocks = len(set(groups))
    active_id = get(db, "active", stock["symbol"])
    active = get(db, "models", active_id) if active_id else None
    if active and ts(active["data_end"]) >= boundary:
        raise DomainError(
            "既存モデルの学習範囲と評価期間が重複します。新しい未使用の評価期間が必要です"
        )
    v, x, y, ridge = fit_regression(fitting)
    ycal = np.array([r["y"] for r in calibration])
    errors = np.abs(ycal - ridge.predict(v.transform([r["text"] for r in calibration])))
    radius = evaluation.calibration_radius(errors)
    scale = evaluation.horizon_scale(y)
    model_id = "local-" + uid()[:12]
    empty = {
        "count": 0,
        "observations": 0,
        "mae": None,
        "mse": None,
        "rmse": None,
        "direction_accuracy": None,
        "coverage": None,
    }
    report = {key: dict(empty) for key in ("candidate", "past_mean", "nearest_news", "previous")}
    report.update(per_horizon={}, per_category={}, walk_forward=diagnostics)
    reasons = []
    if len(diagnostics["folds"]) != 3:
        reasons.append("学習30件・評価10件を満たす開発診断が3分割必要です")
    if blocks < evaluation.MIN_BLOCKS:
        reasons.append(
            f"評価の40取引営業日ブロック不足: {blocks}/{evaluation.MIN_BLOCKS}。記事数だけでは採用できません"
        )
    gate = {
        "status": "insufficient_evidence",
        "reasons": reasons,
        "block_count": blocks,
        "comparisons": {},
    }
    attempt = None
    usage_id = None
    if not reasons:
        # Serialize the global campaign across symbols. Persist the reservation
        # BEFORE scoring the holdout: an interrupted attempt remains consumed.
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        evaluation_start, evaluation_end = check_unused_evaluation(db, stock, test)
        attempt = evaluation.reserve_attempt(db, model_id, stock["symbol"], cutoff)
        if attempt is None:
            gate.update(
                status="budget_exhausted",
                reasons=["10候補の採用評価予算を使い切りました。自動的な追加評価は行いません"],
            )
        else:
            usage_id = uid()
            usage = {
                "id": usage_id,
                "symbol": stock["symbol"],
                "model_id": model_id,
                "start": evaluation_start.isoformat(),
                "end": evaluation_end.isoformat(),
                "news_ids": [r["news_id"] for r in test],
                "article_ids": sorted(
                    {
                        a
                        for r in test
                        for a in r.get("source_article_ids", [r.get("article_id", r["news_id"])])
                    }
                ),
                "evaluated_at": cutoff,
                "status": "reserved",
                "policy_version": evaluation.POLICY_VERSION,
            }
            put(db, "evaluation_usage", usage_id, usage)
            db.commit()
            ytest = np.asarray([r["y"] for r in test])
            testx = csr_matrix(v.transform([r["text"] for r in test]))
            proposed = ridge.predict(testx)
            mean = np.tile(y.mean(axis=0), (len(test), 1))
            nearest = y[np.argmax((testx @ x.T).toarray(), axis=1)]
            reference = (
                predict_artifact(active["artifact"], [r["text"] for r in test]) if active else mean
            )
            baselines = {"past_mean": mean}
            if active:
                baselines["previous"] = reference
            gate = evaluation.gate(
                ytest, proposed, baselines, scale, groups, diagnostics, cfg["improvement"], attempt
            )
            lower = proposed - radius if radius is not None else None
            upper = proposed + radius if radius is not None else None
            report.update(
                candidate=metrics(ytest, proposed, lower, upper),
                past_mean=metrics(ytest, mean),
                nearest_news=metrics(ytest, nearest),
                previous=metrics(ytest, reference),
            )
            for i, h in enumerate(HORIZONS):
                report["per_horizon"][str(h)] = {
                    **metrics(
                        ytest[:, i],
                        proposed[:, i],
                        lower[:, i] if lower is not None else None,
                        upper[:, i] if upper is not None else None,
                    ),
                    "past_mean_mae": float(np.mean(np.abs(ytest[:, i] - mean[:, i]))),
                    "previous_mae": float(np.mean(np.abs(ytest[:, i] - reference[:, i]))),
                    "development_scale": float(scale[i]),
                }
            for category in sorted({r["category"] for r in test}):
                indexes = [i for i, r in enumerate(test) if r["category"] == category]
                report["per_category"][category] = metrics(
                    ytest[indexes],
                    proposed[indexes],
                    lower[indexes] if lower is not None else None,
                    upper[indexes] if upper is not None else None,
                )
            put(db, "evaluation_attempts", model_id, {**attempt, "status": gate["status"]})
            put(db, "evaluation_usage", usage_id, {**usage, "status": gate["status"]})
    eligible = gate["status"] == "eligible"
    report["gate"] = gate
    report["adoption_rule"] = {
        "policy_version": evaluation.POLICY_VERSION,
        "minimum_improvement": cfg["improvement"],
        "baseline": "旧モデルおよび過去平均の両方",
        "minimum_diagnostic_folds": 3,
        "passed": eligible,
        "reasons": gate["reasons"],
    }
    report["protocol"] = {
        "version": evaluation.POLICY_VERSION,
        "time_axis": "feature_at",
        "purged": True,
        "evaluation_reuse_allowed": False,
        "final_holdout_claim": False,
        "block_sessions": evaluation.BLOCK_SESSIONS,
        "minimum_blocks": evaluation.MIN_BLOCKS,
        "refit_after_evaluation": False,
        "calibration_count": len(calibration),
        "interval_label": "校正残差の目標90%参考範囲（時系列の被覆保証なし）",
        "note": "採用判断は時系列ブロックの弱い依存を仮定した近似評価です。実市場性能・最終検証の完了は主張しません。",
    }
    artifact = {
        "vocabulary": {k: int(n) for k, n in v.vocabulary_.items()},
        "idf": v.idf_.tolist(),
        "coef": ridge.coef_.tolist(),
        "intercept": ridge.intercept_.tolist(),
        "radius": radius.tolist() if radius is not None else [None] * len(HORIZONS),
    }
    categories = {
        c: sum(r["category"] == c for r in fitting) for c in {r["category"] for r in fitting}
    }
    model = {
        "id": model_id,
        "symbol": stock["symbol"],
        "created_at": cutoff,
        "status": "candidate" if eligible else gate["status"],
        "eligible": eligible,
        "policy_version": evaluation.POLICY_VERSION,
        "classifier_version": CLASSIFIER_VERSION,
        "stock_signature": stock_signature(stock),
        "report": report,
        "artifact": artifact,
        "category_counts": categories,
        "data_start": fitting[0]["feature_at"],
        "data_end": max(label_end(r) for r in rows).isoformat(),
        "training_ids": [r["news_id"] for r in fitting],
        "calibration_ids": [r["news_id"] for r in calibration],
        "test_ids": [r["news_id"] for r in test],
        "test_article_ids": [r.get("article_id", r["news_id"]) for r in test],
        "test_start": boundary.isoformat(),
        "reference_model": active_id,
        "holdout_inspected": attempt is not None,
        "classification_snapshots": {r["news_id"]: r.get("classification") for r in fitting},
        "settings_snapshot": cfg,
        "data_digest": hashlib.sha256(repr(rows).encode()).hexdigest(),
        "counts": {
            "fitting": len(fitting),
            "calibration": len(calibration),
            "test": len(test),
            "blocks": blocks,
            "purged": len(rows) - len(fitting) - len(calibration) - len(test),
        },
    }
    if usage_id:
        model["evaluation_usage_id"] = usage_id
    put(db, "models", model_id, model)
    return model


def analyze(db, news, stock, cutoff):
    annotation = resolve_annotation(db, news, asof=cutoff)
    category = annotation["category"]
    aid = get(db, "active", stock["symbol"])
    model = get(db, "models", aid) if aid else None
    available = feature_time(news)
    reason = None
    if not model:
        reason = "学習・採用済みモデルがありません"
    elif not model.get("eligible") or model.get("policy_version") != evaluation.POLICY_VERSION:
        reason = "旧版・未検証のモデルです。新しい採用条件で再評価が必要です"
    elif model.get("stock_signature") != stock_signature(stock):
        reason = "市場・通貨・ベンチマークが学習時と異なります。再学習が必要です"
    elif available is not None and ts(model["data_end"]) >= available:
        reason = "モデルの学習期間以降のニュースを選択してください（未来情報の混入防止）"
    elif model["category_counts"].get(category, 0) < settings(db)["category_minimum"]:
        reason = "このカテゴリーの学習事例が不足しています"
    if available is None or available > ts(cutoff):
        reason = "この記事本文の利用可能時刻を確認できません"
    if ts(news["published_at"]) > ts(cutoff):
        reason = "未来の公表日時のニュースは分析できません"
    sched = actuals(db, stock, news, cutoff)["schedule"]
    can_predict = model is not None and reason is None
    values = (
        predict_artifact(model["artifact"], [content(news)])[0]
        if model is not None and can_predict
        else np.zeros(len(HORIZONS))
    )
    forecasts = []
    for i, h in enumerate(HORIZONS):
        elapsed = ts(sched["target_closes"][str(h)]) <= ts(cutoff)
        value = float(values[i]) if can_predict and not elapsed else None
        stored_radius = (
            model["artifact"]["radius"][i] if model is not None and value is not None else None
        )
        radius = float(stored_radius) if stored_radius is not None else None
        forecasts.append(
            {
                "horizon": h,
                "value": value,
                "lower": value - radius if value is not None and radius is not None else None,
                "upper": value + radius if value is not None and radius is not None else None,
                "status": "期間経過（予測不可）" if elapsed else reason or "予測可能",
            }
        )
    return {
        "category": category,
        "sentiment": annotation["sentiment"],
        "classification": annotation,
        "model_version": aid,
        "data_range": [model["data_start"], model["data_end"]] if model else None,
        "reference_count": model["category_counts"].get(category, 0) if model else 0,
        "forecasts": forecasts,
        "reason": reason,
        "schedule": sched,
        "similar": similar(db, news, cutoff),
        "historical_reference": historical_reference(db, news, stock, cutoff, category=category),
        "explanation": "CPU上の文字TF-IDF＋Ridge回帰。時間分離・パージ済み。区間は30件以上の校正残差による目標90%参考範囲で、時系列の被覆保証や個別の確信度ではありません。",
    }


def historical_reference(db, news, stock, cutoff, *, category=None):
    """Descriptive category/market response distribution, never saved as a forecast.

    All rows predate this article's information time and have fully available
    outcomes. Symbols are pooled only within the same market and currency; the
    target-specific mean remains a separately identified comparator.
    """
    boundary = min(ts(cutoff), feature_time(news) or ts(cutoff))
    category = category or resolve_annotation(db, news, asof=cutoff)["category"]
    rows = []
    for peer_stock in all_records(db, "stocks"):
        if (
            peer_stock.get("market") != stock["market"]
            or peer_stock.get("currency") != stock["currency"]
        ):
            continue
        for row in dataset(db, peer_stock, boundary.isoformat()):
            if row["category"] == category and label_end(row) < boundary:
                rows.append({**row, "symbol": peer_stock["symbol"]})
    # Same market date shares broad shocks. Never present cross-symbol records
    # as fully independent measurements or a fitted hierarchical model.
    from .event_studies import summarize_rows

    return {
        "status": "reference_only" if rows else "insufficient_data",
        "scope": {"category": category, "market": stock["market"], "currency": stock["currency"]},
        "count": len(rows),
        "symbol_count": len({r["symbol"] for r in rows}),
        "items": summarize_rows(rows, stock["market"]),
        "target_count": sum(r["symbol"] == stock["symbol"] for r in rows),
        "asof": boundary.isoformat(),
        "note": "品質確認済み過去事例の記述分布。予測・因果効果・検証済みのプール化モデルではありません。銘柄・イベントの偏りと市場共通ショックが残ります。",
    }
