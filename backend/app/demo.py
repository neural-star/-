"""Explicitly selected, physically separate synthetic workspace. Never used by real mode."""

import math
from datetime import timedelta

from .db import all_records, get, now, put, uid
from .market import calendar, ts


def seed(db):
    if get(db, "meta", "seeded"):
        # Upgrade only the explicitly synthetic built-in fixtures, never manual demo imports.
        for article in all_records(db, "news"):
            if (
                article.get("source") == "合成デモ"
                and article.get("provenance_status") != "synthetic"
            ):
                article.update(
                    feature_at=article["published_at"],
                    observed_at=article.get("created_at", now()),
                    provenance_status="synthetic",
                )
                put(db, "news", article["id"], article)
        return
    cutoff = ts(now())
    cal = calendar("XNYS", cutoff.year)
    last = cal.date_to_session(cutoff.tz_convert(cal.tz).date().isoformat(), direction="previous")
    if cal.session_close(last) > cutoff:
        last = cal.previous_session(last)
    sessions = cal.sessions_in_range((cutoff - timedelta(days=1000)).date().isoformat(), last)[
        -650:
    ]
    stock = {
        "symbol": "DEMO",
        "name": "デモ半導体（架空）",
        "market": "XNYS",
        "country": "米国",
        "currency": "USD",
        "sector": "半導体",
        "benchmark": "DEMO_INDEX",
        "status": "confirmed",
        "verification_source": "架空データ・実在の取扱確認ではありません",
        "verified_at": now(),
    }
    put(db, "stocks", "DEMO", stock)
    price, bench = 100.0, 100.0
    for i, s in enumerate(sessions):
        sign = 1 if (i // 35) % 2 == 0 else -1
        price *= 1 + (sign * 0.002 + math.sin(i) * 0.0003)
        bench *= 1.0002
        for symbol, p in [("DEMO", price), ("DEMO_INDEX", bench)]:
            db.execute(
                "INSERT INTO prices VALUES(?,?,?,?,?,?,?)",
                (
                    symbol,
                    s.date().isoformat(),
                    p,
                    100000 + i * 10,
                    1,
                    "合成デモ（架空）",
                    cal.session_close(s).isoformat(),
                ),
            )
        if i % 3 == 0 and i < len(sessions) - 25:
            id = uid()
            date = cal.session_open(s) - timedelta(hours=1)
            n = {
                "id": id,
                "title": "【架空】デモ半導体の利益" + ("拡大" if sign > 0 else "減少"),
                "body": "半導体 AI デモ実験。これは実在しないニュース・価格です。"
                + ("成長 受注増加 好調" if sign > 0 else "減速 受注低下 不調"),
                "source": "合成デモ",
                "url": "",
                "country": "米国",
                "sector": "半導体",
                "category": "半導体・AI",
                "published_at": date.isoformat(),
                "feature_at": date.isoformat(),
                "observed_at": now(),
                "provenance_status": "synthetic",
                "occurred_at": None,
                "symbols": ["DEMO"],
                "created_at": now(),
            }
            put(db, "news", id, n)
            put(
                db,
                "learning",
                id + ":DEMO",
                {
                    "id": id + ":DEMO",
                    "news_id": id,
                    "symbol": "DEMO",
                    "quality": 1.0,
                    "approved_at": now(),
                },
            )
    id = uid()
    put(
        db,
        "news",
        id,
        {
            "id": id,
            "title": "【架空】デモ半導体、AI向け受注が拡大",
            "body": "半導体 AI 成長 受注増加 好調。操作検証用の架空ニュース。",
            "source": "合成デモ",
            "url": "",
            "country": "米国",
            "sector": "半導体",
            "category": "半導体・AI",
            "published_at": now(),
            "feature_at": now(),
            "observed_at": now(),
            "provenance_status": "synthetic",
            "occurred_at": None,
            "symbols": ["DEMO"],
            "created_at": now(),
        },
    )
    put(db, "meta", "seeded", True)
