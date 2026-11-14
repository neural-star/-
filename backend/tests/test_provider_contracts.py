import json
import socket

import httpx
import pytest

from backend.app import providers

NEWS = {
    "title": "テスト記事",
    "body": "本文",
    "source": "テスト出典",
    "published_at": "2026-01-01T00:00:00Z",
}
VALID = {
    "summary": "概要",
    "facts": ["記事内の事実"],
    "importance": "重要な理由",
    "economy": "影響の推測",
    "related_stocks": [
        {"symbol": "TEST", "reason": "理由", "direction": "上昇", "horizon": "5営業日"}
    ],
    "counter_factors": ["逆方向の要因"],
    "uncertainties": ["不確実性"],
}


def mock_response(monkeypatch, value):
    monkeypatch.setenv("GROQ_API_KEY", "test-only-placeholder")
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(value)}}]}
        )
    )
    monkeypatch.setattr(providers, "client", lambda: httpx.Client(transport=transport))


def test_failed_dns_is_not_public_destination_evidence(monkeypatch):
    def failed(*args, **kwargs):
        raise socket.gaierror("DNS failed")

    monkeypatch.setattr(providers.socket, "getaddrinfo", failed)
    with pytest.raises(ValueError, match="公開アドレス"):
        providers.validate_url("https://www.bbc.com/story", providers.ARTICLE_HOSTS)


@pytest.mark.parametrize(
    "field,value",
    [
        ("summary", 42),
        ("facts", "a string"),
        ("facts", [42]),
        ("counter_factors", None),
        ("related_stocks", [{"symbol": "TEST"}]),
        (
            "related_stocks",
            [{"symbol": "TEST", "reason": "理由", "direction": "sure win", "horizon": "tomorrow"}],
        ),
    ],
)
def test_groq_rejects_malformed_schema(monkeypatch, field, value):
    mock_response(monkeypatch, {**VALID, field: value})
    with pytest.raises(ValueError, match="応答形式"):
        providers.groq(NEWS, [{"symbol": "TEST"}])


def test_groq_has_bounded_request_and_structured_result(monkeypatch):
    seen = []

    def handle(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(VALID)}}]})

    monkeypatch.setenv("GROQ_API_KEY", "test-only-placeholder")
    monkeypatch.setattr(
        providers, "client", lambda: httpx.Client(transport=httpx.MockTransport(handle))
    )
    result = providers.groq({**NEWS, "body": "a" * 90000}, [{"symbol": "TEST"}])
    assert result["result"]["related_stocks"][0]["reason"] == "理由"
    assert result["input_body_truncated"]
    assert len(json.loads(seen[0]["messages"][1]["content"])["article"]["body"]) == 40000
    assert seen[0]["max_tokens"] == 4096


def test_api_response_size_is_limited():
    with httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=b"x" * 2000001))
    ) as c:
        with pytest.raises(ValueError, match="サイズ上限"):
            providers.read_json(c, "GET", "https://example.com")


def test_connectivity_checks_do_not_call_paid_apis_without_opt_in(monkeypatch):
    from scripts.check_providers import check_sources

    monkeypatch.setattr(providers, "rss", lambda p: [{"published_at": "2026-01-01T00:00:00Z"}])
    monkeypatch.setenv("GROQ_API_KEY", "private-test-key")
    monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "private-test-key")
    monkeypatch.setattr(providers, "groq", lambda *a: pytest.fail("paid API called"))
    monkeypatch.setattr(providers, "yfinance_prices", lambda *a: pytest.fail("paid API called"))
    result = check_sources()
    assert [item["status"] for item in result["checks"][:4]] == [
        "passed",
        "passed",
        "skipped",
        "skipped",
    ]
    assert "private-test-key" not in json.dumps(result)


def test_connectivity_checks_keep_missing_distinct_from_failure(monkeypatch):
    from scripts.check_providers import check_sources

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("ALPHAVANTAGE_API_KEY", raising=False)
    monkeypatch.setattr(
        providers, "rss", lambda p: (_ for _ in ()).throw(ValueError("secret-must-not-leak"))
    )
    result = check_sources()
    assert [item["status"] for item in result["checks"][:4]] == [
        "failed",
        "failed",
        "missing",
        "skipped",
    ]
    assert "secret-must-not-leak" not in json.dumps(result)


def test_successful_feed_can_still_be_stale(monkeypatch):
    from scripts.check_providers import check_sources

    monkeypatch.setattr(providers, "rss", lambda p: [{"published_at": "2020-01-01T00:00:00Z"}])
    result = check_sources()
    assert result["checks"][0]["status"] == "passed"
    assert result["checks"][0]["freshness"] == "stale"
    assert result["checks"][0]["age_hours"] > 168
