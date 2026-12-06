"""Credential tests use manufactured placeholders and never contact a service."""

import json
import os
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from pydantic import SecretStr

from backend.app import credentials, providers
from backend.app.errors import DomainError

FAKE_KEY = "gsk_" + "testOnlyNotARealCredential" * 2
ENV_KEY = "test-only-environment-placeholder"


@pytest.fixture(autouse=True)
def isolated_credentials(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    credentials.clear_session_groq_key()
    yield
    credentials.clear_session_groq_key()


def test_missing_session_and_clear_return_metadata_only(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    assert credentials.get_groq_key() is None
    assert credentials.groq_key_status() == {
        "configured": False,
        "source": "missing",
        "persistence": "process",
        "applies_to": "real",
        "connection_verified": False,
    }
    response = credentials.set_groq_key(SecretStr(FAKE_KEY))
    assert response["configured"] and response["source"] == "session"
    assert not response["connection_verified"]
    assert credentials.get_groq_key() == FAKE_KEY
    assert FAKE_KEY not in json.dumps(response)
    assert "GROQ_API_KEY" not in os.environ
    assert list(tmp_path.rglob("*")) == []
    cleared = credentials.clear_session_groq_key()
    assert cleared["source"] == "missing"
    assert not cleared["configured"]


def test_environment_fallback_is_preserved(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", ENV_KEY)
    assert credentials.get_groq_key() == ENV_KEY
    assert credentials.groq_key_status()["source"] == "environment"
    credentials.set_groq_key(FAKE_KEY)
    assert credentials.get_groq_key() == FAKE_KEY
    assert os.environ["GROQ_API_KEY"] == ENV_KEY
    result = credentials.clear_session_groq_key()
    assert result["source"] == "environment" and result["configured"]
    assert credentials.get_groq_key() == ENV_KEY
    assert ENV_KEY not in json.dumps(result)


@pytest.mark.parametrize(
    "value",
    ["", "wrong-prefix", "gsk_short", " " + FAKE_KEY, FAKE_KEY + "\n", "gsk_" + "a" * 197],
)
def test_invalid_input_does_not_replace_existing_key_or_echo_input(value):
    credentials.set_groq_key(FAKE_KEY)
    with pytest.raises(DomainError) as raised:
        credentials.set_groq_key(value)
    assert raised.value.code == "invalid_groq_key"
    assert credentials.get_groq_key() == FAKE_KEY
    assert not value or value not in str(raised.value)


def test_setting_and_clearing_is_thread_safe():
    def cycle(index):
        if index % 2:
            credentials.set_groq_key(FAKE_KEY)
        else:
            credentials.clear_session_groq_key()
        result = credentials.groq_key_status()
        assert result["configured"] == (result["source"] != "missing")

    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(cycle, range(40)))


def test_groq_request_uses_runtime_key_only_in_authorization(monkeypatch):
    credentials.set_groq_key(FAKE_KEY)
    outgoing = []
    result = {
        "summary": "テスト概要",
        "facts": ["テスト記事内の記述"],
        "importance": "テスト用",
        "economy": "仮説",
        "related_stocks": [],
        "counter_factors": [],
        "uncertainties": [],
    }

    def request(req):
        outgoing.append(req)
        assert req.headers["Authorization"] == "Bearer " + FAKE_KEY
        assert FAKE_KEY.encode() not in req.content
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(result)}}]})

    monkeypatch.setattr(
        providers, "client", lambda: httpx.Client(transport=httpx.MockTransport(request))
    )
    response = providers.groq(
        {
            "title": "架空記事",
            "body": "架空本文",
            "source": "合成テスト",
            "published_at": "2026-01-01T00:00:00Z",
        },
        [],
    )
    assert len(outgoing) == 1
    assert FAKE_KEY not in json.dumps(response)
