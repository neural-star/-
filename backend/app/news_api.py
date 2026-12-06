"""News HTTP routes; persistence and transaction policy remain in services/db."""

import json
from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from . import ml, providers, repository, services
from .api_dependencies import Workspace
from .classification import resolve_annotation
from .db import all_records, get, put
from .errors import DomainError, safe_error
from .logging_config import report_exception
from .responses import NewsPage, NewsResponse
from .schemas import NewsIn, URLIn

router = APIRouter()


@router.post("/api/news", response_model=None)
def create_news(item: NewsIn, context: Workspace) -> dict[str, Any]:
    with context.connect() as db:
        return services.add_news(db, item, stamp=context.now())


@router.post("/api/news/import", response_model=None)
def import_news(items: list[NewsIn], context: Workspace) -> dict[str, Any]:
    if len(items) > 1000:
        raise DomainError("一度に1000件までです")
    with context.connect() as db:
        return {"items": [services.add_news(db, n, stamp=context.now()) for n in items]}


@router.post("/api/article", response_model=None)
def article(item: URLIn) -> dict[str, Any]:
    try:
        return providers.article(item.url)
    except ValueError:
        raise
    except Exception as exc:
        report_exception(exc, "article_fetch_failed")
        raise DomainError(
            "記事取得に失敗しました。接続・配信元の取得条件を確認し、本文を直接入力してください。",
            code="article_fetch_failed",
            status_code=502,
        ) from None


@router.post("/api/sync/{provider}", response_model=None)
def sync(provider: str, context: Workspace) -> dict[str, Any]:
    return services.sync_news(provider, context.mode)


@router.get("/api/news/search", response_model=NewsPage)
def search_news(
    context: Workspace,
    q: str = "",
    category: str = "",
    country: str = "",
    symbol: str = "",
    sector: str = "",
    sort: str = "new",
    analysis: str = "",
    occurred_from: str = "",
    occurred_until: str = "",
    from_: str = Query("", alias="from"),
    until: str = "",
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    filters = dict(
        q=q,
        category=category,
        country=country,
        symbol=symbol,
        sector=sector,
        sort=sort,
        analysis=analysis,
        occurred_from=occurred_from,
        occurred_until=occurred_until,
        from_=from_,
        until=until,
        limit=limit,
        offset=offset,
    )
    with context.connect() as db:
        return repository.search_news(db, filters)


@router.get("/api/news/{id}", response_model=NewsResponse)
def news_detail(id: str, context: Workspace) -> dict[str, Any]:
    with context.connect() as db:
        n = services.required(db, "news", id)
        revisions = [
            json.loads(r[0])
            for r in db.execute(
                "SELECT data FROM news_versions WHERE article_id=? ORDER BY observed_at,id",
                (n.get("article_id", id),),
            )
        ]
        annotation = resolve_annotation(db, n)
        return {
            **n,
            "category": annotation["category"],
            "symbols": annotation["symbols"],
            "classification": annotation,
            "revisions": revisions,
            "groq": get(db, "groq", id),
            "groq_error": get(db, "groq_error", id),
            "related": ml.related(
                n, [{**s, "status": services.stock_status(s)} for s in all_records(db, "stocks")]
            ),
        }


@router.post("/api/news/{id}/groq", response_model=None)
def groq_analysis(id: str, context: Workspace) -> dict[str, Any] | JSONResponse:
    if context.mode == "demo":
        raise DomainError("デモモードでは外部AIに送信しません")
    with context.connect() as db:
        n = services.required(db, "news", id)
        cache = get(db, "groq", id)
        if cache:
            return cache
        stocks = [s for s in all_records(db, "stocks") if services.stock_status(s) == "confirmed"]
        try:
            result = providers.groq(n, stocks)
            put(db, "groq", id, result)
            put(db, "groq_error", id, None)
            return result
        except Exception as e:
            status, payload = safe_error(e, "groq_failed", workspace="real", provider="groq")
            put(
                db, "groq_error", id, {"message": payload["detail"], "at": context.now(), **payload}
            )
            return JSONResponse(payload, status_code=502)
