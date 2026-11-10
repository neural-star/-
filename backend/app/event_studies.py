"""Descriptive daily-close event statistics with explicit dependency limitations."""

from __future__ import annotations

from importlib.metadata import version

import numpy as np

from .cache import cached_value, fingerprint, revision_token, store_cached
from .classification import resolve_annotation
from .errors import DomainError
from .market import HORIZONS, actuals, calendar, ts
from .model_evaluation import MIN_BLOCKS, block_ids, bootstrap_mean_interval, grouped_means
from .repository import article_candidates

MIN_EVENTS = 30
STATISTICS_VERSION = "daily-cluster-block-v2"


def research_actuals(db, stock, news, asof):
    """Cache completed research outcomes, separate from immutable prediction outcomes.

    Price revisions invalidate this rebuildable cache. A later evaluation is
    never reused for an earlier cutoff, even when its article identity matches.
    Incomplete events are recalculated to detect newly closed sessions.
    """
    key = fingerprint(
        STATISTICS_VERSION,
        news,
        [stock.get(k) for k in ("symbol", "market", "currency", "benchmark")],
        version("exchange-calendars"),
        revision_token(db, "prices"),
    )
    cached = cached_value(db, "research_event", key)
    if (
        cached is not None
        and ts(cached["computed_at"]) <= ts(asof)
        and ts(asof).timestamp() < cached.get("valid_until", float("-inf"))
    ):
        return cached["event"]
    event = actuals(db, stock, news, asof)
    if all(item["status"] == "確定" for item in event["outcomes"]):
        store_cached(
            db,
            "research_event",
            key,
            {
                "computed_at": asof,
                "valid_until": _next_visibility_change(db, stock, asof),
                "event": event,
            },
        )
    return event


def summarize_rows(rows, market):
    """One row per symbol/reaction session; blocks keep common shocks together."""
    items = []
    for index, horizon in enumerate(HORIZONS):
        available = [row for row in rows if row["y"][index] is not None]
        values = np.asarray([row["y"][index] for row in available], dtype=float)
        count = len(values)
        groups = block_ids(available, market)
        blocks = len(set(groups))
        enough = count >= MIN_EVENTS and blocks >= MIN_BLOCKS
        interval = (
            bootstrap_mean_interval(
                grouped_means(values, groups), alpha=0.05, repeats=5000, two_sided=True
            )
            if enough
            else None
        )
        raw = [
            row["raw_y"][index]
            for row in available
            if row.get("raw_y") is not None and row["raw_y"][index] is not None
        ]
        benchmark = [
            row["benchmark_y"][index]
            for row in available
            if row.get("benchmark_y") is not None and row["benchmark_y"][index] is not None
        ]
        items.append(
            {
                "horizon": horizon,
                "count": count,
                "event_count": count,
                "article_count": sum(row.get("article_count", 1) for row in available),
                "block_count": blocks,
                "mean": float(values.mean()) if count else None,
                "median": float(np.median(values)) if count else None,
                "std": float(np.std(values, ddof=1)) if count > 1 else None,
                "p10": float(np.quantile(values, 0.1)) if count else None,
                "p90": float(np.quantile(values, 0.9)) if count else None,
                "raw_return_mean": float(np.mean(raw)) if raw else None,
                "benchmark_return_mean": float(np.mean(benchmark)) if benchmark else None,
                "positive_fraction": float(np.mean(values > 0)) if count >= MIN_EVENTS else None,
                "mean_ci": interval,
                "confidence_level": 0.95 if interval else None,
                "status": "参考統計"
                if enough
                else "参考（件数・時系列ブロック不足）"
                if count
                else "データ不足",
                "minimum_events": MIN_EVENTS,
                "minimum_blocks": MIN_BLOCKS,
                "note": "平均CIは40取引営業日ブロック平均の再標本化。p10/p90は標本のばらつきであり、平均CIや予測区間とは異なります。",
            }
        )
    return items


def _calculate_timeline(db, stock, asof, category="", direction="all"):
    if direction not in ("all", "positive", "negative", "unknown"):
        raise DomainError("ニュース方向の指定が不正です")
    candidates = article_candidates(db, (ts(asof) + np.timedelta64(1, "us")).isoformat(), asof)
    events = {}
    article_count = 0
    for news in sorted(
        candidates, key=lambda n: (n.get("feature_at") or n.get("published_at"), n["id"])
    ):
        annotation = resolve_annotation(db, news, asof=asof)
        if stock["symbol"] not in annotation["symbols"]:
            continue
        event = research_actuals(db, stock, news, asof)
        key = stock["symbol"] + ":" + event["schedule"]["reaction_session"]
        article_count += 1
        if key in events:
            events[key]["article_count"] += 1
            continue
        events[key] = {
            "news_id": news["id"],
            "event_id": key,
            "feature_at": news.get("feature_at") or news["published_at"],
            "category": annotation["category"],
            "sentiment": annotation["sentiment"],
            "classification": annotation,
            "article_count": 1,
            "y": [item["abnormal_return"] for item in event["outcomes"]],
            "raw_y": [item["raw_return"] for item in event["outcomes"]],
            "benchmark_y": [item["benchmark_return"] for item in event["outcomes"]],
        }
    selected = [
        row
        for row in events.values()
        if (not category or row["category"] == category)
        and (direction == "all" or row["sentiment"] == direction)
    ]
    return {
        "items": summarize_rows(selected, stock["market"]),
        "article_count": sum(row["article_count"] for row in selected),
        "event_count": len(selected),
        "excluded_duplicate_articles": article_count - len(events),
        "grouping": "銘柄×反応初営業日。最初に利用可能な記事版を代表とし、そのカテゴリー・方向で集計。異なる同日イベントまで束ねる限界があります。",
        "method_version": STATISTICS_VERSION,
        "asof": asof,
        "note": "語句による仮分類です。同日同銘柄の記事は1イベントとし、少数件・依存性を表示します。因果効果や将来の予測ではありません。",
    }


def _next_visibility_change(db, stock, asof):
    """Expire before a stored future input or a market close becomes visible."""
    cutoff = ts(asof)
    cal = calendar(stock["market"], cutoff.year)
    session = cal.date_to_session(cutoff.tz_convert(cal.tz).date().isoformat(), direction="next")
    if cal.session_close(session) <= cutoff:
        session = cal.next_session(session)
    boundaries = [cal.session_close(session).timestamp()]
    next_news = db.execute(
        "SELECT min(value) FROM (SELECT feature_at value FROM news_index WHERE feature_at>? UNION ALL SELECT published_at value FROM news_index WHERE published_at>?)",
        (cutoff.timestamp(), cutoff.timestamp()),
    ).fetchone()[0]
    if next_news is not None:
        boundaries.append(next_news)
    future_price = db.execute(
        """SELECT value FROM (
        SELECT knowledge_at value FROM price_versions WHERE symbol IN (?,?)
        UNION ALL SELECT available_at value FROM price_versions WHERE symbol IN (?,?)
        UNION ALL SELECT available_at value FROM prices WHERE symbol IN (?,?))
        WHERE julianday(value)>julianday(?) ORDER BY julianday(value) LIMIT 1""",
        (stock["symbol"], stock["benchmark"]) * 3 + (asof,),
    ).fetchone()
    if future_price:
        boundaries.append(ts(future_price[0]).timestamp())
    future_annotation = db.execute(
        """SELECT json_extract(data,'$.annotated_at') FROM records
        WHERE kind='classification_annotations' AND julianday(json_extract(data,'$.annotated_at'))>julianday(?)
        ORDER BY julianday(json_extract(data,'$.annotated_at')) LIMIT 1""",
        (asof,),
    ).fetchone()
    if future_annotation:
        boundaries.append(ts(future_annotation[0]).timestamp())
    return min(boundaries)


def timeline(db, stock, asof, category="", direction="all"):
    # This cache includes missing/pending results. It is invalidated by input
    # versions AND time transitions; a frozen forecast outcome is never touched.
    key = fingerprint(
        STATISTICS_VERSION,
        stock,
        category,
        direction,
        [
            revision_token(db, kind)
            for kind in ("news", "classification_annotations", "stocks", "prices")
        ],
        version("exchange-calendars"),
    )
    cached = cached_value(db, "timeline", key)
    cutoff = ts(asof).timestamp()
    if cached and cached["computed_at"] <= cutoff < cached["valid_until"]:
        return {**cached["result"], "asof": asof}
    result = _calculate_timeline(db, stock, asof, category=category, direction=direction)
    store_cached(
        db,
        "timeline",
        key,
        {
            "computed_at": cutoff,
            "valid_until": _next_visibility_change(db, stock, asof),
            "result": result,
        },
        maximum=100,
    )
    return result
