"""Daily-close event studies. No intraday precision or FX return is implied."""

from functools import lru_cache

import exchange_calendars as xc
import pandas as pd

from .db import get
from .errors import DomainError

HORIZONS = [1, 2, 3, 5, 10, 20]


def ts(v) -> pd.Timestamp:
    value = pd.Timestamp(v)
    if not isinstance(value, pd.Timestamp) or pd.isna(value):
        raise DomainError("有効な日時が必要です")
    if value.tzinfo is None:
        raise DomainError("日時にタイムゾーンが必要です")
    return value.tz_convert("UTC")


@lru_cache(maxsize=24)
def calendar(market, year):
    return xc.get_calendar(market, start=f"{year - 2}-01-01", end=f"{year + 2}-12-31")


def schedule(stock, published_at):
    public = ts(published_at)
    cal = calendar(stock["market"], public.year)
    localday = public.tz_convert(cal.tz).date().isoformat()
    session = cal.date_to_session(localday, direction="next")
    # News at/after close cannot affect an executable price before the next session.
    if public >= cal.session_close(session):
        session = cal.next_session(session)
    baseline = cal.previous_session(session)
    return {
        "baseline": baseline.date().isoformat(),
        "reaction_session": session.date().isoformat(),
        "reaction_open": cal.session_open(session).isoformat(),
        "targets": {
            str(h): cal.session_offset(session, h - 1).date().isoformat() for h in HORIZONS
        },
        "target_closes": {
            str(h): cal.session_close(cal.session_offset(session, h - 1)).isoformat()
            for h in HORIZONS
        },
        "condition": "公表時刻基準・反応初日の前営業日終値→各期終値。現地通貨建ての調整済み終値変化率。配当・分割の調整方針は出典に依存し、同じ方針の対象株・ベンチマークが必要。日中ニュースは既発生の値動きも含むため因果効果とは断定できません。",
    }


def actuals(db, stock, news, asof, basis=None):
    sched = schedule(stock, news["published_at"])
    cutoff = ts(asof)

    def price(symbol, day):
        # A revision is only visible after its actual receipt, unless a historical
        # availability claim has an explicit user-supplied provenance source.
        # Raw quotes and adjusted closes are distinct series: periodic raw API
        # refreshes must not invalidate the user's adjusted research history.
        rows = db.execute(
            "SELECT * FROM price_versions WHERE symbol=? AND session=? AND adjusted=1 ORDER BY id DESC",
            (symbol, day),
        ).fetchall()
        for row in rows:
            if ts(row["knowledge_at"]) <= cutoff:
                if row["adjusted"] and ts(row["available_at"]) <= cutoff:
                    result = dict(row)
                    result["provider_available_at"] = result["available_at"]
                    result["available_at"] = max(
                        ts(row["knowledge_at"]), ts(row["available_at"])
                    ).isoformat()
                    return result
                return None
        # Demo generation writes to the compatibility price table directly.
        # Legacy real prices have already been migrated into versioned storage.
        if not rows:
            row = db.execute(
                "SELECT * FROM prices WHERE symbol=? AND session=?", (symbol, day)
            ).fetchone()
            if (
                row
                and get(db, "meta", "workspace") == "demo"
                and row["source"] == "合成デモ（架空）"
                and row["adjusted"]
                and ts(row["available_at"]) <= cutoff
            ):
                return dict(row)
        return None

    base = basis["stock"] if basis else price(stock["symbol"], sched["baseline"])
    bench = basis["benchmark"] if basis else price(stock["benchmark"], sched["baseline"])
    if base and bench:
        basis = {"stock": base, "benchmark": bench, "session": sched["baseline"]}
    results = []
    for h in HORIZONS:
        day = sched["targets"][str(h)]
        close_at = ts(sched["target_closes"][str(h)])
        p = price(stock["symbol"], day)
        b = price(stock["benchmark"], day)
        item = {
            "horizon": h,
            "session": day,
            "raw_return": None,
            "benchmark_return": None,
            "abnormal_return": None,
            "volume_change": None,
            "available_at": None,
            "status": "結果待ち"
            if close_at > cutoff
            else "データ不足（調整済み銘柄・ベンチマーク価格が必要）",
        }
        if base and bench and p and b and close_at <= cutoff:
            raw = (p["close"] / base["close"] - 1) * 100
            market = (b["close"] / bench["close"] - 1) * 100
            item.update(
                raw_return=raw,
                benchmark_return=market,
                abnormal_return=raw - market,
                status="確定",
                available_at=max(ts(x["available_at"]) for x in (base, bench, p, b)).isoformat(),
                evidence={
                    "baseline": base,
                    "benchmark_baseline": bench,
                    "target": p,
                    "benchmark_target": b,
                },
                volume_change=(p["volume"] / base["volume"] - 1) * 100
                if p["volume"] is not None and base["volume"]
                else None,
            )
        results.append(item)
    return {"schedule": sched, "basis": basis, "outcomes": results}
