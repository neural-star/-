"""Yahoo daily observations via yfinance, separate from local inference.

Yahoo's retrospectively adjusted series is only known at retrieval time. Never
backdate availability to the historical session or claim broker verification.
"""

import math
import os
import re
from collections.abc import Mapping
from datetime import datetime, timezone
from numbers import Real
from pathlib import Path
from threading import Lock

import pandas as pd

from .errors import DomainError

_FETCH_LOCK = Lock()
_TICKER = re.compile(r"[A-Za-z0-9.^=_-]{1,30}\Z", re.ASCII)


def provider_symbol(stock):
    alias = stock.get("price_provider_symbol")
    if alias:
        return alias
    symbol = stock["symbol"]
    if stock["market"] == "XTKS" and re.fullmatch(r"[0-9][0-9A-Z]{3}", symbol):
        return symbol + ".T"
    return symbol


def fetch(symbol, *, expected_currency=None):
    if not isinstance(symbol, str) or not _TICKER.fullmatch(symbol):
        raise DomainError(
            "Yahoo Financeのティッカーを確認してください。対象市場の価格取得用ティッカーに指定できます。",
            code="invalid_price_symbol",
        )
    import yfinance as yf
    from curl_cffi import CurlOpt
    from curl_cffi.requests import Session

    cache = Path(os.environ.get("NI_DATA_DIR", ".data")).resolve() / "yfinance-cache"
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _FETCH_LOCK:
        yf.set_tz_cache_location(str(cache))
        # Keep inherited proxy routing and certificate verification enabled.
        certificate = (
            os.environ.get("SSL_CERT_FILE") or os.environ.get("REQUESTS_CA_BUNDLE") or None
        )
        with Session(
            impersonate="chrome",
            verify=True,
            curl_options={CurlOpt.CAINFO: certificate} if certificate else {},
        ) as session:
            try:
                ticker = yf.Ticker(symbol, session=session)
                frame = ticker.history(
                    period="2y",
                    interval="1d",
                    auto_adjust=False,
                    back_adjust=False,
                    actions=False,
                    repair=False,
                    keepna=True,
                    timeout=20,
                    raise_errors=True,
                )
                metadata = ticker.history_metadata if not frame.empty else {}
            except Exception as error:
                # Remote exceptions can contain request URLs/cookies. Do not surface them.
                raise DomainError(
                    "yfinanceで株価を取得できませんでした。ティッカー・通信・Yahoo側の制限を確認し、時間をおいて再試行してください。",
                    code="yfinance_fetch_failed",
                    status_code=502,
                ) from error
    if frame.empty:
        raise DomainError(
            "Yahoo Financeに価格がありません。市場の接尾辞や価格取得用ティッカーを確認してください。",
            code="price_data_empty",
        )
    currency = metadata.get("currency") if isinstance(metadata, Mapping) else None
    if not currency or (expected_currency and currency != expected_currency):
        raise DomainError(
            "Yahoo Financeの通貨が登録通貨と一致しないか確認できません。ティッカーと通貨を確認してください。",
            code="price_currency_mismatch",
        )
    if getattr(frame.index, "tz", None) is None:
        raise DomainError(
            "株価の日付のタイムゾーンを確認できませんでした。CSVで正しい取引日を指定してください。",
            code="price_timezone_missing",
        )
    observed = datetime.now(timezone.utc).isoformat()
    result = []

    def number(value: object) -> float | None:
        if not isinstance(value, (str, Real)):
            return None
        try:
            parsed = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return parsed if math.isfinite(parsed) else None

    for index, row in frame.tail(800).iterrows():
        if not isinstance(index, (pd.Timestamp, datetime)):
            continue
        adjusted = number(row.get("Adj Close"))
        has_adjusted = adjusted is not None and adjusted > 0
        close = adjusted if has_adjusted else number(row.get("Close"))
        if close is None or close <= 0:
            continue
        volume = number(row.get("Volume"))
        if volume is not None and volume < 0:
            volume = None
        result.append(
            {
                "symbol": symbol,
                "session": index.date().isoformat(),
                "close": float(close),
                "volume": float(volume) if volume is not None else None,
                "adjusted": bool(has_adjusted),
                "source": "Yahoo Finance via yfinance "
                + ("Adj Close（提供元の配当・分割調整）" if has_adjusted else "Close（未調整）"),
                "available_at": observed,
            }
        )
    if not result:
        raise DomainError("保存できる有効な終値がありません。", code="price_data_empty")
    return result
