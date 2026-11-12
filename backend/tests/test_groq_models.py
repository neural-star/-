"""Runtime model selection is local; listing uses metadata only, never inference."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import credentials, providers
from backend.app.main import app
from backend.tests.test_provider_contracts import NEWS, VALID


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GROQ_API_KEY", "manufactured-test-marker")
    monkeypatch.setenv("GROQ_MODEL", "missing-model")
    credentials.set_groq_model(None)
    yield TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    credentials.set_groq_model(None)


def test_choose_model_when_previous_model_is_missing(client, monkeypatch):
    requests = []

    def handle(request):
        requests.append(request)
        if request.method == "GET":
            assert request.url.path.endswith("/models")
            return httpx.Response(
                200, json={"data": [{"id": "new-model"}, {"id": "retired", "active": False}]}
            )
        assert json.loads(request.content)["model"] == "new-model"
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(VALID)}}]})

    monkeypatch.setattr(
        providers, "client", lambda: httpx.Client(transport=httpx.MockTransport(handle))
    )
    assert (
        client.post("/api/credentials/groq/check", json={}).json()["code"]
        == "groq_model_unavailable"
    )
    response = client.post("/api/credentials/groq/models", json={})
    assert response.json() == {"models": ["new-model"]}
    assert response.headers["cache-control"] == "no-store"
    assert all(request.method == "GET" and not request.content for request in requests)
    calls = len(requests)
    configured = client.post("/api/credentials/groq/model", json={"model": "new-model"})
    assert configured.json()["source"] == "session"
    assert len(requests) == calls  # Applying settings does not send articles or infer.
    assert client.get("/api/credentials/groq/model").json()["model"] == "new-model"
    assert client.post("/api/credentials/groq/check", json={}).json()["model"] == "new-model"
    assert providers.groq(NEWS, [])["model"] == "new-model"
    assert (
        client.post("/api/credentials/groq/model/clear", json={}).json()["model"] == "missing-model"
    )


@pytest.mark.parametrize("model", ["", "bad model", "bad\nmodel", "a" * 201, "<script>"])
def test_invalid_model_does_not_change_selection(client, model):
    assert client.post("/api/credentials/groq/model", json={"model": model}).status_code == 400
    assert credentials.get_groq_model() == "missing-model"


def test_model_configuration_requires_same_origin(client):
    response = client.post(
        "/api/credentials/groq/model",
        json={"model": "new-model"},
        headers={"Origin": "https://evil.example"},
    )
    assert response.status_code == 403
    assert credentials.get_groq_model() == "missing-model"


def test_local_setting_needs_no_key_or_network(client, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY")
    monkeypatch.setattr(providers, "client", lambda: pytest.fail("unexpected external call"))
    assert (
        client.post("/api/credentials/groq/model", json={"model": "org/new-model"}).status_code
        == 200
    )
    assert client.get("/api/credentials/groq/model").json()["model"] == "org/new-model"
