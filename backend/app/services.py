"""Application services shared by HTTP routes and local jobs.

No service imports the API module or returns an HTTP response.
"""

import hashlib
import json
from collections import Counter

import httpx
import numpy as np
from pydantic import ValidationError

from . import ml, providers
from .classification import annotate_news, resolve_annotation
from .db import all_records, connect, dumps, get, notify, now, put, settings, uid
from .errors import DomainError, safe_error
from .logging_config import report_exception
from .market import HORIZONS, actuals, calendar, schedule, ts
from .schemas import NewsIn, PriceIn


def workspace(value):
    if value not in ("real", "demo"):
        raise DomainError("モードはrealまたはdemoです")
    return value


def required(db, kind, id):
    item = get(db, kind, id)
    if item is None:
        raise DomainError("対象が見つかりません", code="not_found", status_code=404)
    return item


def confirmed_stock(db, symbol):
    stock = required(db, "stocks", symbol)
    if stock_status(stock) != "confirmed":
        raise DomainError("SBI証券の取扱確認が必要です")
    return stock


def stock_status(stock):
    expiry = stock.get("verification_expires_at")
    return (
        "expired"
        if stock["status"] == "confirmed" and expiry and ts(expiry) <= ts(now())
        else stock["status"]
    )


def add_news(db, n, *, origin="manual", stamp=None):
    data = (
        n.model_dump(mode="json")
        if isinstance(n, NewsIn)
        else NewsIn.model_validate(n).model_dump(mode="json")
    )
    data["published_at"] = ts(data["published_at"]).isoformat()
    article_key = (
        data["url"].split("#")[0]
        if data["url"]
        else dumps([data["source"], data["title"], data["published_at"]])
    )
    article_id = hashlib.sha256(article_key.encode()).hexdigest()
    # Include provenance in the version: later historical attestations never rewrite history.
    fingerprint = hashlib.sha256(dumps(data).encode()).hexdigest()
    existing = get(db, "news", fingerprint)
    if existing:
        a = resolve_annotation(db, existing)
        return {**existing, "category": a["category"], "symbols": a["symbols"], "annotation": a}
    data["published_at"] = ts(data["published_at"]).isoformat()
    if data["occurred_at"]:
        data["occurred_at"] = ts(data["occurred_at"]).isoformat()
    observed = stamp or now()
    feature = (
        ts(data["historical_available_at"]).isoformat()
        if data.get("historical_available_at")
        else observed
    )
    if ts(feature) > ts(observed):
        raise DomainError("未来の入手時刻は指定できません")
    data.update(
        id=fingerprint,
        article_id=article_id,
        created_at=observed,
        observed_at=observed,
        feature_at=feature,
        provenance_status="user_attested" if data.get("historical_available_at") else "observed",
    )
    put(db, "news", fingerprint, data)
    db.execute(
        "INSERT INTO news_versions VALUES(?,?,?,?)",
        (fingerprint, article_id, observed, dumps(data)),
    )
    annotation = annotate_news(db, data, origin=origin)
    data = {
        **data,
        "category": annotation["category"],
        "symbols": annotation["symbols"],
        "annotation": annotation,
    }
    watched = all_records(db, "watch")
    if any(w["kind"] == "stock" and w["target"] in data["symbols"] for w in watched):
        notify(db, "ウォッチ銘柄の新着ニュース: " + data["title"], "news/" + fingerprint)
    return data


def model_public(model):
    return {k: v for k, v in model.items() if k != "artifact"}


def add_prices(db, items, *, stamp=None):
    cutoff = ts(stamp or now())
    for p in items:
        if ts(p.available_at) > cutoff:
            raise DomainError("未来の利用可能時刻の価格は取り込めません")
        if p.session > cutoff.date():
            raise DomainError("未来の価格は取り込めません")
        # Enforce calendar and close-time availability, including benchmark series.
        stocks = [s for s in all_records(db, "stocks") if p.symbol in (s["symbol"], s["benchmark"])]
        index = get(db, "indices", p.symbol)
        if index:
            stocks.append(index)
        if not stocks:
            raise DomainError("先に銘柄とベンチマークの対応を登録してください")
        markets = {s["market"] for s in stocks}
        if len(markets) != 1:
            raise DomainError("ベンチマークは市場ごとに別の識別子を使用してください")
        cal = calendar(next(iter(markets)), p.session.year)
        day = p.session.isoformat()
        if not cal.is_session(day) or ts(p.available_at) < cal.session_close(day):
            raise DomainError("休場日または終値確定前の価格利用可能時刻です")
        observed = stamp or now()
        values = (
            p.symbol,
            day,
            p.close,
            p.volume,
            int(p.adjusted),
            p.source,
            ts(p.available_at).isoformat(),
        )
        previous = db.execute(
            "SELECT * FROM price_versions WHERE symbol=? AND session=? AND adjusted=? ORDER BY id DESC LIMIT 1",
            (p.symbol, day, int(p.adjusted)),
        ).fetchone()
        if (
            previous is None
            or tuple(
                previous[k]
                for k in (
                    "symbol",
                    "session",
                    "close",
                    "volume",
                    "adjusted",
                    "source",
                    "available_at",
                )
            )
            != values
            or previous["historical_source"] != p.historical_source
        ):
            knowledge = ts(p.available_at).isoformat() if p.historical_source else observed
            db.execute(
                """INSERT INTO price_versions(symbol,session,close,volume,adjusted,source,available_at,observed_at,knowledge_at,historical_source)
                          VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (*values, observed, knowledge, p.historical_source),
            )
        db.execute(
            """INSERT INTO prices VALUES(?,?,?,?,?,?,?) ON CONFLICT(symbol,session) DO UPDATE SET
                   close=excluded.close,volume=excluded.volume,adjusted=excluded.adjusted,source=excluded.source,available_at=excluded.available_at""",
            (
                p.symbol,
                day,
                p.close,
                p.volume,
                int(p.adjusted),
                p.source,
                ts(p.available_at).isoformat(),
            ),
        )


def comparison(db, *, asof=None, persist=False):
    stamp = asof or now()
    result = []
    for row in db.execute("SELECT data FROM predictions ORDER BY rowid DESC"):
        p = json.loads(row[0])
        basis = p.get("basis") or get(db, "prediction_basis", p["id"])
        if persist:
            event = actuals(db, p["stock"], p["news"], stamp, basis=basis)
        else:
            sched = p.get("schedule") or schedule(p["stock"], p["news"]["published_at"])
            event = {
                "schedule": sched,
                "outcomes": [
                    {
                        "horizon": h,
                        "session": sched["targets"][str(h)],
                        "raw_return": None,
                        "benchmark_return": None,
                        "abnormal_return": None,
                        "volume_change": None,
                        "available_at": None,
                        "status": "照合待ち"
                        if ts(sched["target_closes"][str(h)]) <= ts(stamp)
                        else "結果待ち",
                    }
                    for h in HORIZONS
                ],
            }
        if persist and basis is None and event.get("basis"):
            put(db, "prediction_basis", p["id"], event["basis"])
        frozen = get(db, "outcomes", p["id"], {})
        for f, outcome in zip(p["forecasts"], event["outcomes"]):
            key = str(f["horizon"])
            if persist and outcome["status"] == "確定" and key not in frozen:
                frozen[key] = outcome
                put(db, "outcomes", p["id"], frozen)
                watched = all_records(db, "watch")
                if any(w["target"] in (p["news"]["id"], p["stock"]["symbol"]) for w in watched):
                    notify(db, f"{p['stock']['symbol']} {key}営業日の実績が確定しました", "compare")
        entries = []
        for f, outcome in zip(p["forecasts"], event["outcomes"]):
            o = frozen.get(
                str(f["horizon"]),
                {
                    **outcome,
                    "status": "照合待ち" if outcome["status"] == "確定" else outcome["status"],
                    "raw_return": None,
                    "benchmark_return": None,
                    "abnormal_return": None,
                },
            )
            actual = o["abnormal_return"]
            value = f["value"]
            entries.append(
                {
                    **f,
                    **o,
                    "status": f["status"] if value is None else o["status"],
                    "error": value - actual if value is not None and actual is not None else None,
                    "direction_match": bool(np.sign(value) == np.sign(actual))
                    if value is not None and actual is not None
                    else None,
                    "in_interval": bool(f["lower"] <= actual <= f["upper"])
                    if value is not None
                    and actual is not None
                    and f.get("lower") is not None
                    and f.get("upper") is not None
                    else None,
                }
            )
        result.append({**p, "comparison": entries})
    return result


def sync_news(provider, workspace="real"):
    if workspace != "real":
        raise DomainError("デモに外部の実データは取り込みません")
    if provider not in providers.FEEDS:
        raise DomainError("未対応の配信元", code="provider_unknown", status_code=404)
    stamp = now()
    try:
        batch = providers.rss(provider)
    except Exception as exc:
        error_id = report_exception(exc, "rss_fetch_failed", provider=provider, workspace=workspace)
        if isinstance(exc, httpx.TimeoutException):
            code, detail = "network_timeout", "ニュース配信元への接続がタイムアウトしました。"
        elif isinstance(exc, httpx.HTTPStatusError):
            code, detail = "provider_http", "ニュース配信元が取得要求を受け付けませんでした。"
        elif isinstance(exc, httpx.RequestError):
            code, detail = "network_error", "ニュース配信元への接続に失敗しました。"
        else:
            code, detail = (
                "feed_parse",
                "フィードの形式または安全性検査に問題があり、解析できませんでした。",
            )
        with connect(workspace) as db:
            old = get(db, "source_status", provider, {})
            put(
                db,
                "source_status",
                provider,
                {
                    **old,
                    "provider": provider,
                    "checked_at": stamp,
                    "status": "fetch_failed",
                    "error_code": code,
                    "error_id": error_id,
                    "error_type": type(exc).__name__,
                    "message": detail,
                },
            )
        raise DomainError(detail, code=code, status_code=502, error_id=error_id) from None
    skipped = list(getattr(batch, "skipped", []))
    new_count = duplicate_count = valid_count = 0
    published = []
    with connect(workspace) as db:
        for index, entry in enumerate(batch):
            try:
                parsed = NewsIn.model_validate(entry)
            except ValidationError as exc:
                skipped.append(
                    {
                        "index": index,
                        "reason": "input_validation",
                        "fields": sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]}),
                    }
                )
                continue
            db.execute("SAVEPOINT rss_item")
            try:
                before = db.execute("SELECT count(*) FROM records WHERE kind='news'").fetchone()[0]
                article = add_news(db, parsed, origin="auto", stamp=stamp)
                after = db.execute("SELECT count(*) FROM records WHERE kind='news'").fetchone()[0]
                db.execute("RELEASE rss_item")
            except DomainError:
                db.execute("ROLLBACK TO rss_item")
                db.execute("RELEASE rss_item")
                skipped.append({"index": index, "reason": "input_validation", "fields": []})
                continue
            valid_count += 1
            new_count += int(after > before)
            duplicate_count += int(after == before)
            published.append(ts(article["published_at"]))
        latest = max(published, default=None)
        age = max(0.0, (ts(stamp) - latest).total_seconds() / 3600) if latest is not None else None
        old = get(db, "source_status", provider, {})
        status = {
            "provider": provider,
            "checked_at": stamp,
            "seen_count": getattr(batch, "seen_count", len(batch)),
            "count": valid_count,
            "valid_count": valid_count,
            "new_count": new_count,
            "duplicate_count": duplicate_count,
            "skipped_count": len(skipped),
            "reason_counts": dict(Counter(s["reason"] for s in skipped)),
            "skipped": skipped[:50],
            "truncated_count": getattr(batch, "truncated_count", 0),
            "status": ("partial" if skipped else "success")
            if valid_count
            else ("invalid" if skipped else "empty"),
            "latest_published_at": latest.isoformat() if latest is not None else None,
            "age_hours": round(age, 1) if age is not None else None,
            "freshness": "empty" if age is None else "stale" if age > 72 else "recent",
            "last_success_at": stamp if valid_count else old.get("last_success_at"),
        }
        put(db, "source_status", provider, status)
    return status


def fetch_prices(symbol, workspace="real", *, benchmark=False):
    if workspace != "real":
        raise DomainError("デモに実データは取り込みません")
    from .yahoo_prices import provider_symbol

    with connect(workspace) as db:
        stock = confirmed_stock(db, symbol)
        if benchmark:
            symbol = stock["benchmark"]
            # A benchmark is not a purchase target and needs no fictitious SBI confirmation.
            registered = get(db, "indices", symbol) or get(db, "stocks", symbol)
            stock = {**stock, "symbol": symbol, "price_provider_symbol": None, **(registered or {})}
    try:
        fetched = providers.yfinance_prices(
            provider_symbol(stock), expected_currency=stock["currency"]
        )
        prices = []
        skipped = 0
        for value in fetched:
            price = PriceIn.model_validate({**value, "symbol": symbol})
            cal = calendar(stock["market"], price.session.year)
            day = price.session.isoformat()
            if not cal.is_session(day) or ts(price.available_at) < cal.session_close(day):
                skipped += 1
                continue
            prices.append(price)
        if not prices:
            raise DomainError(
                "確定済みの取引日終値がありません。取引終了後に再試行してください。",
                code="price_data_pending",
            )
    except DomainError:
        raise
    except Exception as exc:
        error_id = report_exception(
            exc, "prices_fetch_failed", workspace=workspace, provider="yfinance"
        )
        raise DomainError(
            "株価取得失敗。ティッカー・通貨・ネットワーク・Yahooの提供状況を確認してください。",
            code="price_fetch_failed",
            status_code=502,
            error_id=error_id,
        ) from None
    with connect(workspace) as db:
        add_prices(db, prices)
    adjusted = sum(price.adjusted for price in prices)
    return {
        "count": len(prices),
        "adjusted_count": adjusted,
        "raw_count": len(prices) - adjusted,
        "skipped_count": skipped,
        "symbol": symbol,
        "note": f"調整済み{adjusted}件・未調整{len(prices) - adjusted}件。未調整は学習対象外。取得時点の価格版として保存しました。ベンチマークも同条件で取得してください。",
    }


def prediction_report(db, *, asof=None, persist=False):
    items = comparison(db, asof=asof, persist=persist)
    pairs = [c for p in items for c in p["comparison"] if c["error"] is not None]
    report = (
        ml.metrics([c["abnormal_return"] for c in pairs], [c["value"] for c in pairs])
        if pairs
        else None
    )
    if report:
        intervals = [c for c in pairs if c["in_interval"] is not None]
        report["coverage"] = (
            sum(c["in_interval"] for c in intervals) / len(intervals) if intervals else None
        )
        report["interval_count"] = len(intervals)
    return {
        "items": items,
        "metrics": report,
        "unit": "news × symbol × horizon（期間間は独立ではありません）",
    }


def reconcile_predictions(workspace="real", *, asof=None):
    with connect(workspace) as db:
        db.execute("BEGIN IMMEDIATE")
        return prediction_report(db, asof=asof, persist=True)


def train_model(symbol, workspace="real", *, stamp=None):
    stamp = stamp or now()
    failure = None
    with connect(workspace) as db:
        db.execute("BEGIN IMMEDIATE")
        stock = confirmed_stock(db, symbol)
        models = [m for m in all_records(db, "models") if m["symbol"] == symbol]
        if (
            models
            and (ts(stamp) - ts(models[-1]["created_at"])).total_seconds()
            < settings(db)["interval_days"] * 86400
        ):
            raise DomainError("設定されたモデル更新間隔を経過していません", code="model_interval")
        run_id = uid()
        try:
            model = ml.train(db, stock, stamp)
            put(
                db,
                "runs",
                run_id,
                {
                    "id": run_id,
                    "at": stamp,
                    "symbol": symbol,
                    "status": model["status"],
                    "model_id": model["id"],
                },
            )
        except Exception as exc:
            status, detail = safe_error(exc, "training_failed", workspace=workspace)
            put(
                db,
                "runs",
                run_id,
                {
                    "id": run_id,
                    "at": stamp,
                    "symbol": symbol,
                    "status": "failed",
                    "error": detail["detail"],
                    "error_type": type(exc).__name__,
                    **detail,
                },
            )
            failure = DomainError(
                detail["detail"],
                code=detail["code"],
                status_code=status,
                error_id=detail.get("error_id"),
            )
    if failure is not None:
        raise failure
    return model_public(model)


def activate_model(id, workspace="real"):
    with connect(workspace) as db:
        db.execute("BEGIN IMMEDIATE")
        model = required(db, "models", id)
        stock = confirmed_stock(db, model["symbol"])
        if (
            not model["eligible"]
            or model.get("policy_version") != ml.evaluation.POLICY_VERSION
            or get(db, "active", model["symbol"]) != model["reference_model"]
            or model.get("stock_signature") != ml.stock_signature(stock)
        ):
            raise DomainError(
                "改善条件を満たしていないか、比較対象・銘柄設定が変更されています",
                code="model_ineligible",
            )
        model["status"] = "adopted"
        put(db, "models", id, model)
        put(db, "active", model["symbol"], id)
        put(db, "audit", uid(), {"action": "activate", "model": id, "at": now()})
        return {"active": id}
