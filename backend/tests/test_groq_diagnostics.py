"""Groq diagnostics use fake transport only, never a live key or paid request."""

import json

import httpx
import pytest

from backend.app import credentials, providers
from backend.app.errors import DomainError
from backend.tests.test_provider_contracts import NEWS, VALID


@pytest.fixture(autouse=True)
def fake_key(monkeypatch):
    credentials.clear_session_groq_key()
    monkeypatch.setenv("GROQ_API_KEY", "manufactured-private-test-marker")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    yield
    credentials.clear_session_groq_key()


def transport(monkeypatch, handle):
    monkeypatch.setattr(
        providers, "client", lambda: httpx.Client(transport=httpx.MockTransport(handle))
    )


@pytest.mark.parametrize(
    "status,code",
    [
        (401, "groq_auth_failed"),
        (403, "groq_access_denied"),
        (429, "groq_rate_limited"),
        (400, "groq_request_rejected"),
        (404, "groq_request_rejected"),
        (413, "groq_request_rejected"),
        (422, "groq_request_rejected"),
        (503, "groq_unavailable"),
    ],
)
def test_safe_actionable_status_errors_without_remote_content(monkeypatch, status, code):
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(status, text="manufactured-private-test-marker article secret")

    transport(monkeypatch, handle)
    with pytest.raises(DomainError) as caught:
        providers.groq(NEWS, [])
    assert caught.value.code == code
    assert caught.value.status_code == 502
    assert "private-test-marker" not in str(caught.value)
    assert "article secret" not in str(caught.value)
    assert len(calls) == 1  # Never silently retry paid inference.


@pytest.mark.parametrize(
    "failure,code",
    [(httpx.ReadTimeout, "groq_timeout"), (httpx.ConnectError, "groq_connection_failed")],
)
def test_transport_errors_are_safe_and_distinct(monkeypatch, failure, code):
    def handle(request):
        raise failure("private-test-marker", request=request)

    transport(monkeypatch, handle)
    with pytest.raises(DomainError) as caught:
        providers.groq(NEWS, [])
    assert caught.value.code == code
    assert "private-test-marker" not in str(caught.value)


def test_model_check_only_gets_metadata_and_uses_bounded_timeouts(monkeypatch):
    seen = []

    def handle(request):
        seen.append(request)
        return httpx.Response(200, json={"data": [{"id": "llama-3.3-70b-versatile"}]})

    transport(monkeypatch, handle)
    result = providers.check_groq_connection()
    assert result["status"] == "connected"
    assert result["scope"] == "models_only"
    assert len(seen) == 1
    assert seen[0].method == "GET"
    assert seen[0].url == "https://api.groq.com/openai/v1/models"
    assert seen[0].content == b""
    assert seen[0].extensions["timeout"] == {"connect": 5, "read": 60, "write": 60, "pool": 60}
    assert "private-test-marker" not in json.dumps(result)


@pytest.mark.parametrize("models", [[], [{"id": "other"}], [{"id": "chosen", "active": False}]])
def test_connection_is_not_claimed_for_unavailable_configured_model(monkeypatch, models):
    monkeypatch.setenv("GROQ_MODEL", "chosen")
    transport(monkeypatch, lambda request: httpx.Response(200, json={"data": models}))
    with pytest.raises(DomainError) as caught:
        providers.check_groq_connection()
    assert caught.value.code == "groq_model_unavailable"


def test_missing_key_never_connects(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY")
    monkeypatch.setattr(providers, "client", lambda: pytest.fail("network called"))
    with pytest.raises(DomainError) as caught:
        providers.check_groq_connection()
    assert caught.value.code == "groq_key_missing"


def test_truncated_output_has_specific_error(monkeypatch):
    transport(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            json={"choices": [{"finish_reason": "length", "message": {"content": "{truncated"}}]},
        ),
    )
    with pytest.raises(DomainError) as caught:
        providers.groq(NEWS, [])
    assert caught.value.code == "groq_output_truncated"


@pytest.mark.parametrize("choices", [None, [], [None], [{"message": {"content": "[invalid"}}]])
def test_bad_response_shape_is_not_success(monkeypatch, choices):
    transport(monkeypatch, lambda request: httpx.Response(200, json={"choices": choices}))
    with pytest.raises(DomainError) as caught:
        providers.groq(NEWS, [])
    assert caught.value.code == "groq_invalid_response"


def test_json_prompt_uses_legal_enum_examples_and_filtering(monkeypatch):
    requests = []

    def handle(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(VALID)}}]})

    transport(monkeypatch, handle)
    result = providers.groq(NEWS, [])
    assert result["result"]["related_stocks"] == []
    prompt = requests[0]["messages"][0]["content"]
    assert '"field": "body"' in prompt
    assert '"direction": "不明"' in prompt


def test_large_universe_prioritizes_direct_matches_and_discloses_limit(monkeypatch):
    requests = []

    def handle(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(VALID)}}]})

    transport(monkeypatch, handle)
    stocks = [{"symbol": f"A{i:03d}", "status": "confirmed"} for i in range(101)]
    stocks.append({"symbol": "ZZZZ", "name": "Target Company", "status": "confirmed"})
    result = providers.groq({**NEWS, "body": "Target Company earnings report"}, stocks)
    candidates = json.loads(requests[0]["messages"][1]["content"])["allowed_stocks"]
    assert len(candidates) == 100
    assert candidates[0]["symbol"] == "ZZZZ"
    assert result["stock_candidates_limited"] is True
    assert result["stock_universe_count"] == 102
    assert result["stock_candidate_count"] == 100
