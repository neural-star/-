import json
import os
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ml, providers, repository, services
from .classification import annotate_news, resolve_annotation
from .credential_api import router as credential_router
from .credentials import get_groq_key
from .db import all_records, connect, dumps, get, now, put, settings, uid
from .errors import DomainError, safe_error
from .learning_review import router as learning_review_router
from .logging_config import configure_logging
from .market import actuals, calendar, ts
from .news_api import router as news_router
from .operations import router as operations_router
from .operations import scheduler_lifespan
from .responses import (
    DashboardResponse,
    HealthResponse,
    IndexPage,
    RecordPage,
)
from .schemas import AnalyzeIn, SettingsIn
from .security import LocalAccessMiddleware
from .stock_api import router as stock_router
from .training_readiness import router as training_readiness_router
from .version import VERSION


@asynccontextmanager
async def lifespan(app):
    configure_logging()
    with connect("real"):
        pass
    async with scheduler_lifespan(app):
        yield


app = FastAPI(
    title="NEWS INTELLIGENCE",
    version=VERSION,
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
)
app.include_router(operations_router)
app.include_router(credential_router)
app.include_router(training_readiness_router)
app.include_router(learning_review_router)
# Preserve the single application clock for existing CLI/test overrides.
app.state.clock = lambda: now()


@app.get("/docs", include_in_schema=False)
@app.get("/redoc", include_in_schema=False)
def documentation():
    # Bundled guide and read-only API reference work under our self-only CSP.
    return RedirectResponse("/#docs", headers={"Cache-Control": "no-store"})


LATEST_NEWS = "rowid IN (SELECT max(rowid) FROM records WHERE kind='news' GROUP BY COALESCE(json_extract(data,'$.article_id'),id))"


app.add_middleware(LocalAccessMiddleware)


@app.exception_handler(DomainError)
async def domain_error(request: Request, error: DomainError):
    status, payload = safe_error(error, request_id=getattr(request.state, "request_id", None))
    return JSONResponse(payload, status_code=status)


@app.exception_handler(RequestValidationError)
async def input_error(request: Request, error: RequestValidationError):
    # Pydantic's default response includes input values and exception contexts.
    return JSONResponse(
        {
            "detail": "入力形式を確認してください。",
            "code": "input_validation",
            "fields": [list(e["loc"]) for e in error.errors()],
        },
        status_code=422,
    )


def workspace(value):
    return services.workspace(value)


def required(db, kind, id):
    return services.required(db, kind, id)


def confirmed(db, symbol):
    return services.confirmed_stock(db, symbol)


def stock_status(stock):
    return services.stock_status(stock)


def model_public(model):
    return services.model_public(model)


@app.get("/api/health", response_model=HealthResponse)
def health():
    return {"status": "ok", "time": now()}


@app.get("/api/state")
def state(x_workspace: str = Header("real")):
    return dashboard_data(workspace(x_workspace), legacy=True)


app.include_router(news_router)
app.include_router(stock_router)


@app.post("/api/local/analyze")
def analyze(item: AnalyzeIn, x_workspace: str = Header("real")):
    with connect(workspace(x_workspace)) as db:
        n = required(db, "news", item.news_id)
        symbol = item.symbol
        if not symbol:
            candidates = ml.related(n, all_records(db, "stocks"))
            if len(candidates) != 1:
                raise DomainError(
                    "関連銘柄を一意に推定できません。取扱確認済みの銘柄を選択してください。候補: "
                    + ", ".join(candidates)
                )
            symbol = candidates[0]
        result = {**ml.analyze(db, n, confirmed(db, symbol), now()), "symbol": symbol}
        put(
            db,
            "local_analysis",
            item.news_id + ":" + symbol,
            {"at": now(), "symbol": symbol, "model_version": result["model_version"]},
        )
        return result


@app.get("/api/history/{news_id}/{symbol}")
def history(news_id: str, symbol: str, x_workspace: str = Header("real")):
    with connect(workspace(x_workspace)) as db:
        n = required(db, "news", news_id)
        s = confirmed(db, symbol)
        sims = ml.similar(db, n, now())
        return {
            **sims,
            "current": actuals(db, s, n, now()),
            "items": [
                {**c, "event": actuals(db, s, c, now())}
                for c in sims["items"]
                if symbol in c["symbols"]
            ],
        }


@app.post("/api/predictions")
def save_prediction(item: AnalyzeIn, x_workspace: str = Header("real")):
    with connect(workspace(x_workspace)) as db:
        db.execute("BEGIN IMMEDIATE")
        n = required(db, "news", item.news_id)
        s = confirmed(db, item.symbol)
        created = now()
        result = ml.analyze(db, n, s, created)
        if not any(f["value"] is not None for f in result["forecasts"]):
            raise DomainError(
                "保存できる予測がありません。データ不足・期間経過・未採用モデルを確認してください。"
            )
        basis = actuals(db, s, n, created).get("basis")
        id = uid()
        prediction = {
            "id": id,
            "news": n,
            "stock": s,
            "created_at": created,
            "basis": basis,
            **result,
        }
        db.execute("INSERT INTO predictions VALUES(?,?)", (id, dumps(prediction)))
        return prediction


def comparison(db, *, persist=False):
    return services.comparison(db, asof=now(), persist=persist)


@app.get("/api/predictions")
def predictions(x_workspace: str = Header("real")):
    with connect(workspace(x_workspace)) as db:
        return services.prediction_report(db, asof=now())


class LearnIn(AnalyzeIn):
    quality: float = Field(ge=0.8, le=1)
    prediction_id: str | None = None


@app.post("/api/learning")
def approve_learning(item: LearnIn, x_workspace: str = Header("real")):
    with connect(workspace(x_workspace)) as db:
        n = required(db, "news", item.news_id)
        s = confirmed(db, item.symbol)
        if item.prediction_id:
            prediction = next((p for p in comparison(db) if p["id"] == item.prediction_id), None)
            if (
                prediction is None
                or prediction["news"]["id"] != item.news_id
                or prediction["stock"]["symbol"] != item.symbol
            ):
                raise DomainError("予測記録とニュース・銘柄の対応が一致しません")
            if ml.stock_signature(prediction["stock"]) != ml.stock_signature(s):
                raise DomainError("予測時点から市場・通貨・ベンチマークが変更されています")
            event = {
                "schedule": prediction["schedule"],
                "basis": prediction.get("basis") or get(db, "prediction_basis", prediction["id"]),
                "outcomes": [
                    {**o, "status": "確定" if o["abnormal_return"] is not None else o["status"]}
                    for o in prediction["comparison"]
                ],
            }
        else:
            event = actuals(db, s, n, now())
        feature_at = ml.feature_time(n)
        if feature_at is None or feature_at >= ts(event["schedule"]["target_closes"]["1"]):
            raise DomainError(
                "ニュース本文の入手時刻が反応初日の終値以降です。履歴データの入手時刻と証拠を確認してください"
            )
        if not all(o["status"] == "確定" for o in event["outcomes"]):
            raise DomainError(
                "全期間の調整済み価格とベンチマークが確定するまで学習候補に登録できません"
            )
        id = item.news_id + ":" + item.symbol
        put(
            db,
            "learning",
            id,
            {
                "id": id,
                **item.model_dump(),
                "approved_at": now(),
                "outcome_snapshot": event,
                "stock_signature": ml.stock_signature(s),
                "classification_snapshot": resolve_annotation(db, n),
            },
        )
        return {"status": "品質確認済み学習候補に登録", "count": len(all_records(db, "learning"))}


@app.post("/api/models/train/{symbol}")
def train(symbol: str, x_workspace: str = Header("real")):
    return services.train_model(symbol, workspace(x_workspace), stamp=now())


@app.post("/api/models/{id}/activate")
def activate(id: str, x_workspace: str = Header("real")):
    return services.activate_model(id, workspace(x_workspace))


@app.post("/api/models/{id}/rollback")
def rollback(id: str, x_workspace: str = Header("real")):
    with connect(workspace(x_workspace)) as db:
        m = required(db, "models", id)
        confirmed(db, m["symbol"])
        if m["status"] != "adopted":
            raise DomainError("過去に採用済みのモデルのみ復元できます")
        put(db, "active", m["symbol"], id)
        put(db, "audit", uid(), {"action": "rollback", "model": id, "at": now()})
        return {"active": id}


@app.get("/api/timeline")
def timeline(
    symbol: str, category: str = "", direction: str = "all", x_workspace: str = Header("real")
):
    from .event_studies import timeline as event_timeline

    with connect(workspace(x_workspace)) as db:
        return event_timeline(
            db, confirmed(db, symbol), now(), category=category, direction=direction
        )


class WatchIn(BaseModel):
    kind: str = Field(pattern="^(news|stock)$")
    target: str


@app.post("/api/watch")
def watch(item: WatchIn, x_workspace: str = Header("real")):
    with connect(workspace(x_workspace)) as db:
        required(db, "news" if item.kind == "news" else "stocks", item.target)
        id = item.kind + ":" + item.target
        if get(db, "watch", id):
            db.execute("DELETE FROM records WHERE kind=? AND id=?", ("watch", id))
        else:
            put(db, "watch", id, {"id": id, **item.model_dump(), "created_at": now()})
        return {"ok": True}


@app.post("/api/notifications/read")
def read_notifications(x_workspace: str = Header("real")):
    with connect(workspace(x_workspace)) as db:
        for n in all_records(db, "notifications"):
            n["read"] = True
            put(db, "notifications", n["id"], n)
    return {"ok": True}


@app.post("/api/settings")
def save_settings(item: SettingsIn, x_workspace: str = Header("real")):
    with connect(workspace(x_workspace)) as db:
        put(db, "settings", "main", item.model_dump())
    return item


@app.get("/api/export")
def export(x_workspace: str = Header("real")):
    with connect(workspace(x_workspace)) as db:
        return {
            "mode": x_workspace,
            "news": all_records(db, "news"),
            "stocks": all_records(db, "stocks"),
            "predictions": [json.loads(r[0]) for r in db.execute("SELECT data FROM predictions")],
            "models": [model_public(m) for m in all_records(db, "models")],
            "learning": all_records(db, "learning"),
            "prices": [dict(r) for r in db.execute("SELECT * FROM prices")],
            "audit": all_records(db, "audit"),
        }


def dashboard_data(mode, *, legacy=False):
    with connect(mode) as db:
        stocks = [{**s, "status": stock_status(s)} for s in all_records(db, "stocks")]
        confirmed_symbols = {s["symbol"] for s in stocks if s["status"] == "confirmed"}
        today = ts(now()).tz_convert("Asia/Tokyo").date()
        first = ts(today.isoformat() + "T00:00:00+09:00").timestamp()
        last = ts((today + timedelta(days=1)).isoformat() + "T00:00:00+09:00").timestamp()
        current = "FROM news_latest l JOIN news_index n ON n.id=l.news_id"
        category_counts = {
            r[0]: r[1]
            for r in db.execute("SELECT n.category,count(*) " + current + " GROUP BY n.category")
        }
        rows = db.execute(
            "SELECT r.data "
            + current
            + " JOIN records r ON r.kind='news' AND r.id=n.id WHERE n.published_at>=? AND n.published_at<? ORDER BY n.published_at DESC,n.id",
            (first, last),
        )
        today_items = []
        economy_notes = []
        for row in rows:
            item = json.loads(row[0])
            annotation = resolve_annotation(db, item)
            item.update(
                category=annotation["category"],
                symbols=annotation["symbols"],
                classification=annotation,
            )
            today_items.append(item)
            groq = get(db, "groq", item["id"])
            if groq and groq.get("result", {}).get("economy"):
                economy_notes.append(
                    {
                        "news_id": item["id"],
                        "title": item["title"],
                        "text": groq["result"]["economy"],
                        "source": item["source"],
                        "published_at": item["published_at"],
                        "analyzed_at": groq.get("analyzed_at", groq.get("at")),
                    }
                )
        from collections import Counter

        ranked = sorted(
            today_items,
            key=lambda n: (
                -len(set(n["symbols"]) & confirmed_symbols),
                -ts(n["published_at"]).timestamp(),
                n["id"],
            ),
        )[:10]
        summary = {
            "date_jst": today.isoformat(),
            "items": today_items[:100],
            "total": len(today_items),
            "category_counts": dict(Counter(n["category"] for n in today_items)),
            "country_counts": dict(Counter(n["country"] for n in today_items)),
            "top_items": [
                {**n, "relevance_count": len(set(n["symbols"]) & confirmed_symbols)} for n in ranked
            ],
            "ranking_method": "取扱確認済み関連銘柄数 → 公開時刻 → 記事ID。取得済み当日記事の参考順位です。",
            "economy_notes": economy_notes[:30],
        }
        learning_counts = {
            r[0]: r[1]
            for r in db.execute(
                "SELECT COALESCE(json_extract(l.data,'$.classification_snapshot.category'),n.category,'未分類'),count(*) FROM records l LEFT JOIN news_index n ON n.id=json_extract(l.data,'$.news_id') WHERE l.kind='learning' GROUP BY 1"
            )
        }
        result = {
            "mode": mode,
            "news": repository.current_news(db, 100),
            "news_count": db.execute("SELECT count(*) FROM news_latest").fetchone()[0],
            "stocks": stocks,
            "watch": all_records(db, "watch"),
            "watched_news": [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT n.data FROM records n JOIN records w ON w.kind='watch' AND json_extract(w.data,'$.kind')='news' AND json_extract(w.data,'$.target')=n.id WHERE n.kind='news'"
                )
            ],
            "news_counts_by_category": category_counts,
            "learning_counts_by_category": learning_counts,
            "summary": summary,
            "source_status": all_records(db, "source_status"),
            "notifications": repository.recent_records(db, "notifications", 50),
            "settings": settings(db),
            "active": {s["symbol"]: get(db, "active", s["symbol"]) for s in stocks},
            "learning_count": repository.record_count(db, "learning"),
            "model_count": repository.record_count(db, "models"),
            "learning_counts_by_symbol": {
                r[0]: r[1]
                for r in db.execute(
                    "SELECT json_extract(data,'$.symbol'),count(*) FROM records WHERE kind='learning' GROUP BY 1"
                )
            },
            "price_count": db.execute("SELECT count(*) FROM prices").fetchone()[0],
            "providers": {
                "groq": bool(get_groq_key()),
                "prices": True,
                "semantic_configured": bool(os.environ.get("NI_EMBEDDING_MODEL")),
                "feeds": list(providers.FEEDS),
            },
            "asof": now(),
        }
        if legacy:
            result.update(
                models=[model_public(m) for m in all_records(db, "models")],
                learning=all_records(db, "learning"),
                training_runs=all_records(db, "runs"),
            )
        return result


@app.get("/api/dashboard", response_model=DashboardResponse)
def dashboard(x_workspace: str = Header("real")):
    return dashboard_data(workspace(x_workspace))


@app.post("/api/workspaces/demo/initialize")
def initialize_demo(x_workspace: str = Header("real")):
    if workspace(x_workspace) != "demo":
        raise DomainError("デモモードを明示的に選択してください。")
    from .demo import seed

    with connect("demo") as db:
        seed(db)
    return {"initialized": True, "mode": "demo"}


@app.post("/api/predictions/reconcile")
def reconcile(x_workspace: str = Header("real")):
    return services.reconcile_predictions(workspace(x_workspace), asof=now())


def record_page(kind, mode, limit, offset):
    with connect(mode) as db:
        items = repository.recent_records(db, kind, limit, offset)
        if kind == "models":
            items = [model_public(m) for m in items]
        result = {
            "items": items,
            "total": repository.record_count(db, kind),
            "limit": limit,
            "offset": offset,
        }
        if kind == "models":
            result["active"] = {
                s["symbol"]: get(db, "active", s["symbol"]) for s in all_records(db, "stocks")
            }
        if kind == "learning":
            result["counts_by_category"] = {
                r[0]: r[1]
                for r in db.execute(
                    "SELECT COALESCE(json_extract(l.data,'$.classification_snapshot.category'),n.category,'未分類'),count(*) FROM records l LEFT JOIN news_index n ON n.id=json_extract(l.data,'$.news_id') WHERE l.kind='learning' GROUP BY 1"
                )
            }
        return result


@app.get("/api/models", response_model=RecordPage)
def model_page(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    x_workspace: str = Header("real"),
):
    return record_page("models", workspace(x_workspace), limit, offset)


@app.get("/api/learning", response_model=RecordPage)
def learning_page(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    x_workspace: str = Header("real"),
):
    return record_page("learning", workspace(x_workspace), limit, offset)


@app.get("/api/training-runs", response_model=RecordPage)
def training_page(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    x_workspace: str = Header("real"),
):
    return record_page("runs", workspace(x_workspace), limit, offset)


@app.post("/api/news/{id}/reclassify")
def reclassify(id: str, x_workspace: str = Header("real")):
    with connect(workspace(x_workspace)) as db:
        return annotate_news(db, required(db, "news", id), origin="auto")


class IndexIn(BaseModel):
    symbol: str = Field(pattern=r"^[A-Za-z0-9.^:_-]{1,30}$")
    name: str = Field(min_length=1, max_length=200)
    market: str = Field(pattern=r"^(XNYS|XTKS|XHKG|XLON|XPAR|XSES)$")
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    source: str = Field(min_length=1, max_length=300)
    kind: str = Field(pattern=r"^(index|etf)$")


@app.post("/api/indices")
def register_index(item: IndexIn, x_workspace: str = Header("real")):
    with connect(workspace(x_workspace)) as db:
        previous = get(db, "indices", item.symbol)
        if previous and any(
            previous[k] != getattr(item, k) for k in ("market", "currency", "kind")
        ):
            raise DomainError(
                "既存の指数系列と市場・通貨・種類が異なります。別の識別子を使用してください。"
            )
        # Index metadata never implies SBI tradability.
        put(db, "indices", item.symbol, item.model_dump())
    return item


@app.get("/api/indices", response_model=IndexPage)
def indices(x_workspace: str = Header("real")):
    result = []
    with connect(workspace(x_workspace)) as db:
        for item in all_records(db, "indices"):
            prices = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM prices WHERE symbol=? AND available_at<=? ORDER BY session DESC LIMIT 2",
                    (item["symbol"], now()),
                )
            ]
            latest = prices[0] if prices else None
            previous = prices[1] if len(prices) > 1 else None
            change = latest["close"] - previous["close"] if latest and previous else None
            state = "未取得"
            if latest:
                cal = calendar(item["market"], ts(now()).year)
                session = cal.date_to_session(
                    ts(now()).tz_convert(cal.tz).date().isoformat(), direction="previous"
                )
                if cal.session_close(session) > ts(now()):
                    session = cal.previous_session(session)
                state = (
                    "最新終値" if latest["session"] == session.date().isoformat() else "更新待ち"
                )
            result.append(
                {
                    **item,
                    "latest_price": latest,
                    "previous_price": previous,
                    "change": change,
                    "change_percent": change / previous["close"] * 100
                    if change is not None and previous
                    else None,
                    "market_status": state,
                }
            )
    return {"items": result}


DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "APIが見つかりません")
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-store"})
