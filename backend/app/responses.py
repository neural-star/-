"""Typed public projections. JSON payloads remain compatible and preserve extensions."""

from pydantic import BaseModel, ConfigDict, JsonValue


class Extensible(BaseModel):
    model_config = ConfigDict(extra="allow")


class HealthResponse(BaseModel):
    status: str
    time: str


class NewsResponse(Extensible):
    id: str
    title: str
    body: str
    source: str
    url: str = ""
    published_at: str
    occurred_at: str | None = None
    country: str
    sector: str
    category: str
    symbols: list[str]
    article_id: str | None = None
    observed_at: str | None = None
    feature_at: str | None = None
    provenance_status: str | None = None


class NewsPage(BaseModel):
    items: list[NewsResponse]
    total: int
    limit: int
    offset: int
    search_method: str


class RecordPage(Extensible):
    items: list[dict[str, JsonValue]]
    total: int
    limit: int
    offset: int


class SummaryResponse(Extensible):
    date_jst: str
    items: list[NewsResponse]
    top_items: list[NewsResponse]
    total: int
    category_counts: dict[str, int]
    country_counts: dict[str, int]
    ranking_method: str
    economy_notes: list[dict[str, JsonValue]]


class DashboardResponse(Extensible):
    mode: str
    news: list[NewsResponse]
    news_count: int
    stocks: list[dict[str, JsonValue]]
    watch: list[dict[str, JsonValue]]
    watched_news: list[dict[str, JsonValue]]
    news_counts_by_category: dict[str, int]
    learning_counts_by_category: dict[str, int]
    summary: SummaryResponse
    source_status: list[dict[str, JsonValue]]
    notifications: list[dict[str, JsonValue]]
    settings: dict[str, JsonValue]
    active: dict[str, str | None]
    learning_count: int
    model_count: int
    learning_counts_by_symbol: dict[str, int]
    price_count: int
    providers: dict[str, JsonValue]
    asof: str


class IndexResponse(Extensible):
    symbol: str
    name: str
    market: str
    currency: str
    source: str
    kind: str
    latest_price: dict[str, JsonValue] | None = None
    previous_price: dict[str, JsonValue] | None = None
    change: float | None = None
    change_percent: float | None = None
    market_status: str


class IndexPage(BaseModel):
    items: list[IndexResponse]
