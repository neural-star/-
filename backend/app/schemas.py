from datetime import date, datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class NewsIn(BaseModel):
    title: str = Field(min_length=2, max_length=500)
    body: str = Field(default="", max_length=100000)
    url: str = Field(default="", max_length=2000)
    source: str = Field(min_length=1, max_length=200)
    published_at: datetime
    occurred_at: datetime | None = None
    country: str = Field(default="未分類", max_length=80)
    sector: str = Field(default="未分類", max_length=100)
    category: str = Field(default="未分類", max_length=100)
    historical_available_at: datetime | None = None
    provenance_source: str = Field(default="", max_length=2000)
    symbols: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("published_at", "occurred_at", "historical_available_at")
    @classmethod
    def aware(cls, v):
        if v and v.tzinfo is None:
            raise ValueError("タイムゾーン付きISO日時が必要です")
        return v

    @field_validator("url")
    @classmethod
    def safe_link(cls, v):
        from urllib.parse import urlsplit

        if v and urlsplit(v).scheme not in ("http", "https"):
            raise ValueError("http(s) URLが必要です")
        return v

    @model_validator(mode="after")
    def provenance(self):
        if self.historical_available_at and not self.provenance_source.strip():
            raise ValueError("過去の入手時刻の申告には証拠の出典が必要です")
        if self.historical_available_at and self.historical_available_at < self.published_at:
            raise ValueError("入手時刻は公表時刻以前には設定できません")
        return self


class StockIn(BaseModel):
    symbol: str = Field(pattern=r"^[A-Za-z0-9.^:_-]{1,30}$")
    name: str = Field(min_length=1, max_length=200)
    market: Literal["XNYS", "XTKS", "XHKG", "XLON", "XPAR", "XSES"]
    country: str = Field(min_length=1, max_length=80)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    sector: str = Field(default="未分類", max_length=100)
    benchmark: str = Field(pattern=r"^[A-Za-z0-9.^:_-]{1,30}$")
    status: Literal["confirmed", "unverified", "unavailable"] = "unverified"
    verification_source: str = Field(default="", max_length=2000)
    verified_at: datetime | None = None
    verification_expires_at: datetime | None = None
    price_provider_symbol: str | None = Field(default=None, pattern=r"^[A-Za-z0-9.^:_-]{1,30}$")

    @model_validator(mode="after")
    def verified(self):
        if self.status == "confirmed" and (
            not self.verification_source.strip()
            or not self.verified_at
            or self.verified_at.tzinfo is None
        ):
            raise ValueError("取扱確認元とタイムゾーン付き確認日時が必要です")
        if self.verified_at and (
            self.verified_at.tzinfo is None or self.verified_at > datetime.now(timezone.utc)
        ):
            raise ValueError("確認日時には未来ではないタイムゾーン付き日時を指定してください")
        if self.verification_expires_at and (
            self.verification_expires_at.tzinfo is None
            or not self.verified_at
            or self.verification_expires_at <= self.verified_at
        ):
            raise ValueError("確認期限には確認日より後のタイムゾーン付き日時を指定してください")
        if self.benchmark == self.symbol:
            raise ValueError("ベンチマークには対象銘柄とは別の系列を指定してください")
        return self


class PriceIn(BaseModel):
    symbol: str = Field(pattern=r"^[A-Za-z0-9.^:_-]{1,30}$")
    session: date
    close: float = Field(gt=0, allow_inf_nan=False)
    volume: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    adjusted: bool
    source: str = Field(min_length=1, max_length=300)
    available_at: datetime
    historical_source: str = Field(default="", max_length=2000)

    @field_validator("available_at")
    @classmethod
    def aware(cls, v):
        if v.tzinfo is None:
            raise ValueError("タイムゾーン付き価格利用可能時刻が必要です")
        return v


class AnalyzeIn(BaseModel):
    news_id: str
    symbol: str = ""


class SettingsIn(BaseModel):
    minimum: int = Field(ge=200, le=10000)
    category_minimum: int = Field(ge=3, le=1000)
    quality: float = Field(ge=0.8, le=1)
    improvement: float = Field(ge=0, le=0.5)
    interval_days: int = Field(ge=1, le=365)


class URLIn(BaseModel):
    url: str = Field(max_length=2000)
