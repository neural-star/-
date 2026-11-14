"""Read-only provider contract checks; no SQLite writes and no secret values.

Default: public RSS only. --include-paid explicitly permits one Groq request and
one Groq inference request if its server key is present. --include-prices tests yfinance separately.
Successful fetching does not establish a license to store/redistribute that data.
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import providers

POLICIES = {
    "bbc": "https://www.bbc.co.uk/usingthebbc/terms/",
    "nhk": "https://www.nhk.or.jp/toppage/rss/index.html",
    "yfinance": "https://ranaroussi.github.io/yfinance/",
    "groq": "https://console.groq.com/docs/overview",
}


def check_sources(include_paid=False, symbol="IBM", include_prices=False):
    checks = []
    for provider in providers.FEEDS:
        try:
            items = providers.rss(provider)
            if not items:
                raise ValueError("empty feed")
            latest = max(
                datetime.fromisoformat(item["published_at"]).astimezone(timezone.utc)
                for item in items
            )
            age_hours = (datetime.now(timezone.utc) - latest).total_seconds() / 3600
            checks.append(
                {
                    "provider": provider,
                    "status": "passed",
                    "count": len(items),
                    "latest_published_at": latest.isoformat(),
                    "age_hours": round(age_hours, 1),
                    "freshness": "stale" if age_hours > 72 else "current",
                    "endpoint": providers.FEEDS[provider][1],
                }
            )
        except Exception:
            # Never print third-party exception text: it may contain authenticated URLs.
            checks.append(
                {
                    "provider": provider,
                    "status": "failed",
                    "message": "RSSの取得または記事解析に失敗。通信許可・提供元・配信形式を確認してください。",
                }
            )
    for provider, key in [("groq", "GROQ_API_KEY")]:
        if not os.environ.get(key):
            checks.append({"provider": provider, "status": "missing", "requirement": key})
        elif not include_paid:
            checks.append(
                {
                    "provider": provider,
                    "status": "skipped",
                    "message": "キーあり。実API試験には --include-paid が必要です。",
                }
            )
        else:
            try:
                if provider == "groq":
                    result = providers.groq(
                        {
                            "title": "接続検証用の架空ニュース",
                            "body": "実在企業や実ニュースではありません。接続形式を検証するための短文です。",
                            "source": "明示的な接続検証",
                            "published_at": datetime.now(timezone.utc).isoformat(),
                        },
                        [],
                    )
                    checks.append(
                        {
                            "provider": provider,
                            "status": "passed",
                            "model": result["model"],
                            "schema_valid": True,
                        }
                    )
            except Exception:
                checks.append(
                    {
                        "provider": provider,
                        "status": "failed",
                        "message": "接続・利用枠・応答形式を確認できませんでした。",
                    }
                )
    if include_prices:
        try:
            items = providers.yfinance_prices(symbol)
            checks.append(
                {
                    "provider": "yfinance",
                    "status": "passed",
                    "count": len(items),
                    "symbol": symbol,
                    "adjusted_count": sum(item["adjusted"] for item in items),
                }
            )
        except Exception:
            checks.append(
                {
                    "provider": "yfinance",
                    "status": "failed",
                    "message": "Yahooへの接続・提供ティッカー・利用制限を確認してください。",
                }
            )
    else:
        checks.append(
            {
                "provider": "yfinance",
                "status": "skipped",
                "message": "APIキー不要。実取得試験には --include-prices を指定してください。",
            }
        )
    path = os.environ.get("NI_EMBEDDING_MODEL")
    checks.append(
        {
            "provider": "local_embedding",
            "status": "configured_unverified" if path and Path(path).is_dir() else "missing",
            "message": "この検査ではモデルのダウンロード・推論を実行しません。",
        }
    )
    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "paid_requests_enabled": include_paid,
        "checks": checks,
        "policy_links": POLICIES,
        "policy_note": "疎通成功は利用許諾・現在の料金プランの確認を代替しません。各公式条件と契約を確認してください。",
    }


def main():
    parser = argparse.ArgumentParser(
        description="Public RSS and optional paid API connectivity checks without database changes"
    )
    parser.add_argument(
        "--include-paid",
        action="store_true",
        help="明示的にGroqを1回試験。キーがあれば料金・利用枠を消費する可能性があります。",
    )
    parser.add_argument(
        "--include-prices",
        action="store_true",
        help="yfinanceで日次終値を取得します。APIキー不要。",
    )
    parser.add_argument("--symbol", default="IBM", help="価格APIで検証するティッカー（既定IBM）")
    parser.add_argument(
        "--output",
        default="artifacts/provider-checks.json",
        help="結果JSON。APIキー値・エラー本文は保存しません。",
    )
    args = parser.parse_args()
    report = check_sources(args.include_paid, args.symbol, args.include_prices)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return (
        1
        if any(
            item["status"] == "failed" or item.get("freshness") == "stale"
            for item in report["checks"]
        )
        else 0
    )


if __name__ == "__main__":
    raise SystemExit(main())
