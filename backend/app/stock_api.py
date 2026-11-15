"""Stock registration and price HTTP routes, with a shared request context."""

from typing import Any

from fastapi import APIRouter

from . import repository, services
from .api_dependencies import Workspace
from .db import get, put, uid
from .errors import DomainError
from .schemas import PriceIn, StockIn

router = APIRouter()


@router.post("/api/stocks/import", response_model=None)
def import_stocks(items: list[StockIn], context: Workspace) -> dict[str, Any]:
    if not 1 <= len(items) <= 10000:
        raise DomainError("銘柄は1〜10000件です")
    with context.connect() as db:
        for s in items:
            data = s.model_dump(mode="json")
            prior = get(db, "stocks", s.symbol)
            if prior and (prior["market"] != s.market or prior["currency"] != s.currency):
                raise DomainError(
                    "同じティッカーで市場・通貨が異なります。市場を含む別の銘柄識別子を指定してください"
                )
            put(db, "stocks", s.symbol, data)
            put(
                db,
                "stock_audit",
                uid(),
                {"symbol": s.symbol, "before": prior, "after": data, "at": context.now()},
            )
        return {"count": len(items)}


@router.get("/api/stocks/{symbol}", response_model=None)
def stock_detail(symbol: str, context: Workspace) -> dict[str, Any]:
    with context.connect() as db:
        s = services.required(db, "stocks", symbol)
        s = {**s, "status": services.stock_status(s)}
        prices = [
            dict(r)
            for r in db.execute(
                "SELECT * FROM prices WHERE symbol=? AND available_at<=? ORDER BY session DESC LIMIT 120",
                (symbol, context.now()),
            )
        ][::-1]
        related_news = repository.search_news(db, {"symbol": symbol, "limit": 100, "sort": "new"})[
            "items"
        ]
        return {**s, "prices": prices, "news": related_news}


@router.get("/api/prices/history/{symbol}", response_model=None)
def price_history(symbol: str, session: str, context: Workspace) -> dict[str, Any]:
    with context.connect() as db:
        return {
            "items": [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM price_versions WHERE symbol=? AND session=? ORDER BY id",
                    (symbol, session),
                )
            ]
        }


@router.post("/api/prices/import", response_model=None)
def import_prices(items: list[PriceIn], context: Workspace) -> dict[str, Any]:
    if not 1 <= len(items) <= 20000:
        raise DomainError("価格は1〜20000件です")
    with context.connect() as db:
        services.add_prices(db, items, stamp=context.now())
        return {"count": len(items)}


@router.post("/api/stocks/{symbol}/prices", response_model=None)
def fetch_prices(symbol: str, context: Workspace) -> dict[str, Any]:
    return services.fetch_prices(symbol, context.mode)


@router.post("/api/stocks/{symbol}/benchmark/prices", response_model=None)
def fetch_benchmark_prices(symbol: str, context: Workspace) -> dict[str, Any]:
    return services.fetch_prices(symbol, context.mode, benchmark=True)
