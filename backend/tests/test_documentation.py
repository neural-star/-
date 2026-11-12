"""Documentation must work without external CDN assets or data mutations."""

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app


@pytest.mark.parametrize("path", ["/docs", "/redoc"])
def test_legacy_docs_links_open_bundled_guide(path, monkeypatch):
    monkeypatch.setattr("socket.socket.connect", lambda *args: pytest.fail("network forbidden"))
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50001))
    response = client.get(path, follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/#docs"
    assert response.headers["cache-control"] == "no-store"
    assert "script-src 'self'" in response.headers["content-security-policy"]


def test_openapi_preserves_machine_readable_contract_without_network(monkeypatch):
    monkeypatch.setattr("socket.socket.connect", lambda *args: pytest.fail("network forbidden"))
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50001))
    response = client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/api/news/{id}/groq" in paths
    assert "/api/credentials/groq/check" in paths
    assert "/docs" not in paths
