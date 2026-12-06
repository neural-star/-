"""Runtime key APIs use manufactured credentials and never call external AI."""

import json
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import credentials, main, providers
from backend.app.db import connect

FAKE_KEY = "gsk_" + "manufacturedKeyForTestsOnly1234567890"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    credentials.clear_session_groq_key()
    yield TestClient(
        main.app,
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
        raise_server_exceptions=False,
    )
    credentials.clear_session_groq_key()


def test_set_key_is_runtime_only_and_never_returns_or_exports_secret(client):
    with patch("socket.socket.connect", side_effect=AssertionError("network forbidden")):
        initial = client.get("/api/credentials/groq")
        assert initial.json()["configured"] is False
        saved = client.post("/api/credentials/groq", json={"api_key": FAKE_KEY})
        assert saved.status_code == 200
        assert saved.json() == {
            "configured": True,
            "source": "session",
            "persistence": "process",
            "applies_to": "real",
            "connection_verified": False,
        }
        assert saved.headers["cache-control"] == "no-store"
        assert FAKE_KEY not in saved.text
        assert client.get("/api/dashboard").json()["providers"]["groq"] is True
        assert FAKE_KEY not in client.get("/api/export").text
        assert FAKE_KEY not in client.get("/api/state").text
        assert client.get("/api/credentials/groq").json()["configured"] is True
        with connect("real") as db:
            assert FAKE_KEY not in json.dumps(
                [dict(r) for r in db.execute("SELECT * FROM records")]
            )
        cleared = client.post("/api/credentials/groq/clear", json={})
        assert cleared.json()["source"] == "missing"
        assert client.get("/api/dashboard").json()["providers"]["groq"] is False


def test_clearing_session_restores_environment_without_revealing_either_key(client, monkeypatch):
    environment = "gsk_" + "otherManufacturedEnvironmentKey123456789"
    monkeypatch.setenv("GROQ_API_KEY", environment)
    assert client.get("/api/credentials/groq").json()["source"] == "environment"
    client.post("/api/credentials/groq", json={"api_key": FAKE_KEY})
    result = client.post("/api/credentials/groq/clear", json={})
    assert result.json()["source"] == "environment"
    assert credentials.get_groq_key() == environment
    assert FAKE_KEY not in result.text and environment not in result.text


@pytest.mark.parametrize(
    "body",
    [
        {"api_key": "invalid-private-marker"},
        {"api_key": {"secret": "nested-private-marker"}},
        {},
        {"api_key": None},
    ],
)
def test_invalid_key_inputs_never_echo_values(client, body):
    result = client.post("/api/credentials/groq", json=body)
    assert result.status_code in (400, 422)
    assert "private-marker" not in result.text
    assert client.get("/api/credentials/groq").json()["configured"] is False


def test_foreign_origin_cannot_set_or_clear_runtime_credentials(client):
    assert (
        client.post(
            "/api/credentials/groq",
            json={"api_key": FAKE_KEY},
            headers={"Origin": "https://attacker.example"},
        ).status_code
        == 403
    )
    assert credentials.get_groq_key() is None
    client.post("/api/credentials/groq", json={"api_key": FAKE_KEY})
    assert (
        client.post(
            "/api/credentials/groq/clear", json={}, headers={"Origin": "https://attacker.example"}
        ).status_code
        == 403
    )
    assert credentials.get_groq_key() == FAKE_KEY


def test_explicit_connection_check_uses_only_model_metadata(client, monkeypatch):
    seen = []

    def handle(request):
        seen.append(request)
        return httpx.Response(200, json={"data": [{"id": "llama-3.3-70b-versatile"}]})

    monkeypatch.setattr(
        providers, "client", lambda: httpx.Client(transport=httpx.MockTransport(handle))
    )
    client.post("/api/credentials/groq", json={"api_key": FAKE_KEY})
    result = client.post("/api/credentials/groq/check", json={})
    assert result.status_code == 200
    assert result.headers["cache-control"] == "no-store"
    assert result.json()["scope"] == "models_only"
    assert FAKE_KEY not in result.text
    assert len(seen) == 1 and seen[0].method == "GET"
    assert seen[0].url.path == "/openai/v1/models"
    # A successful metadata check never claims inference was verified.
    assert client.get("/api/credentials/groq").json()["connection_verified"] is False


def test_connection_check_rejects_foreign_origin_before_network(client, monkeypatch):
    monkeypatch.setattr(providers, "client", lambda: pytest.fail("network called"))
    result = client.post(
        "/api/credentials/groq/check",
        json={},
        headers={"Origin": "https://attacker.example"},
    )
    assert result.status_code == 403


def test_connection_check_missing_and_rejected_key_are_actionable(client, monkeypatch):
    assert client.post("/api/credentials/groq/check", json={}).json()["code"] == "groq_key_missing"
    client.post("/api/credentials/groq", json={"api_key": FAKE_KEY})
    monkeypatch.setattr(
        providers,
        "client",
        lambda: httpx.Client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(401, text=FAKE_KEY + " raw remote error")
            )
        ),
    )
    result = client.post("/api/credentials/groq/check", json={})
    assert result.status_code == 502
    assert result.json()["code"] == "groq_auth_failed"
    assert FAKE_KEY not in result.text and "raw remote error" not in result.text
