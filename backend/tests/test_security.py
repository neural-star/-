"""ASGI boundary regressions, including inputs normalized by HTTP clients."""

import asyncio
import json

import pytest

from backend.app import security
from backend.app.security import LocalAccessMiddleware


def request(
    headers=None, *, method="GET", peer="127.0.0.1", messages=None, app=None, scheme="http"
):
    sent = []
    messages = list(messages or [{"type": "http.request", "body": b"{}"}])
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "method": method,
        "scheme": scheme,
        "path": "/api/test",
        "raw_path": b"/api/test",
        "query_string": b"",
        "headers": headers if headers is not None else [(b"host", b"127.0.0.1:8000")],
        "client": (peer, 50000),
        "server": ("127.0.0.1", 8000),
    }

    async def receive():
        return messages.pop(0) if messages else {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    async def downstream(scope, receive, send):
        if method == "POST":
            assert (await receive())["body"] == b"{}"
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    asyncio.run(LocalAccessMiddleware(app or downstream)(scope, receive, send))
    return sent


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        (b"localhost", 200),
        (b"LOCALHOST:8000", 200),
        (b"127.0.0.1:65535", 200),
        (b"[::1]:8000", 200),
        (b"", 400),
        (b"[", 400),
        (b"localhost/path", 400),
        (b"evil.example@127.0.0.1:8000", 400),
        (b"127.0.0.1:abc", 400),
        (b"127.0.0.1:0", 400),
        (b"127.0.0.1:65536", 400),
        (b"localhost:8000 ", 400),
        (b"localhost\t", 400),
        (b"localhost\x00", 400),
        (b"localhost#evil", 400),
        (b"localhost?evil", 400),
        (b"localhost,evil", 400),
        (b"localhost.", 403),
        (b"testserver", 403),
        (b"attacker.example", 403),
        (b"127.1", 403),
        (b"127.0.0.1.evil", 403),
        ("ローカル".encode(), 400),
    ],
)
def test_host_is_validated_before_url_reconstruction(host, expected):
    sent = request([(b"host", host)])
    assert sent[0]["status"] == expected
    headers = dict(sent[0]["headers"])
    assert headers[b"x-content-type-options"] == b"nosniff"
    assert headers[b"referrer-policy"] == b"no-referrer"
    assert b"frame-ancestors 'none'" in headers[b"content-security-policy"]


@pytest.mark.parametrize("headers", [[], [(b"host", b"localhost"), (b"host", b"evil.example")]])
def test_missing_or_duplicate_host(headers):
    assert request(headers)[0]["status"] == 400


@pytest.mark.parametrize("peer", ["192.168.1.2", "8.8.8.8", "::ffff:192.168.0.1", "testclient"])
def test_remote_peer_cannot_forge_forwarded_headers(peer):
    headers = [
        (b"host", b"localhost"),
        (b"x-forwarded-for", b"127.0.0.1"),
        (b"forwarded", b"for=127.0.0.1"),
    ]
    assert request(headers, peer=peer)[0]["status"] == 403


@pytest.mark.parametrize(
    ("origin", "expected"),
    [
        (b"http://127.0.0.1:8000", 200),
        (b"https://127.0.0.1:8000", 403),
        (b"ftp://127.0.0.1:8000", 403),
        (b"http://127.0.0.1:8001", 403),
        (b"http://localhost:8000", 403),
        (b"http://127.0.0.1:8000/", 403),
        (b"http://127.0.0.1:8000/path", 403),
        (b"http://127.0.0.1:8000?", 403),
        (b"http://127.0.0.1:8000#", 403),
        (b"http://user@127.0.0.1:8000", 403),
        (b" http://127.0.0.1:8000", 403),
        (b"null", 403),
        (b"", 403),
    ],
)
def test_origin_checks_entire_origin(origin, expected):
    headers = [
        (b"host", b"127.0.0.1:8000"),
        (b"content-type", b"application/json"),
        (b"origin", origin),
    ]
    assert request(headers, method="POST")[0]["status"] == expected


def test_originless_cli_and_vite_forwarded_authority():
    headers = [(b"host", b"localhost:5173"), (b"content-type", b"application/json")]
    assert request(headers, method="POST")[0]["status"] == 200
    headers.append((b"origin", b"http://localhost:5173"))
    assert request(headers, method="POST")[0]["status"] == 200


def test_duplicate_origin_cross_site_and_forwarded_scheme():
    headers = [
        (b"host", b"localhost"),
        (b"content-type", b"application/json"),
        (b"origin", b"http://localhost"),
    ]
    assert request(headers + [(b"origin", b"http://localhost")], method="POST")[0]["status"] == 403
    assert (
        request(headers + [(b"sec-fetch-site", b"cross-site")], method="POST")[0]["status"] == 403
    )
    spoofed = [
        (b"host", b"localhost"),
        (b"content-type", b"application/json"),
        (b"origin", b"https://localhost"),
        (b"x-forwarded-proto", b"https"),
    ]
    assert request(spoofed, method="POST")[0]["status"] == 403


@pytest.mark.parametrize("length", [b"abc", b"1.0", b"-1", b"2 ", b"+2"])
def test_invalid_content_length_is_not_server_error(length):
    assert request([(b"host", b"localhost"), (b"content-length", length)])[0]["status"] == 400


def test_duplicate_length_declared_limit_and_actual_chunked_limit(monkeypatch):
    base = [(b"host", b"localhost"), (b"content-type", b"application/json")]
    assert (
        request(base + [(b"content-length", b"2"), (b"content-length", b"2")], method="POST")[0][
            "status"
        ]
        == 400
    )
    assert request(base + [(b"content-length", b"12000001")], method="POST")[0]["status"] == 413
    assert request(base + [(b"content-length", b"9" * 5000)], method="POST")[0]["status"] == 413
    assert request(base + [(b"content-length", b"1")], method="POST")[0]["status"] == 400
    monkeypatch.setattr(security, "MAX_BODY_BYTES", 4)
    messages = [
        {"type": "http.request", "body": b"xxx", "more_body": True},
        {"type": "http.request", "body": b"xxx"},
    ]
    assert request(base, method="POST", messages=messages)[0]["status"] == 413


def test_json_requirement_and_buffered_delivery():
    base = [(b"host", b"localhost")]
    assert request(base, method="POST")[0]["status"] == 415
    assert request(base + [(b"content-type", b"text/plain")], method="POST")[0]["status"] == 415
    assert (
        request(base + [(b"content-type", b"Application/JSON; charset=utf-8")], method="POST")[0][
            "status"
        ]
        == 200
    )


def test_unknown_failure_is_correlated_and_safe(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))

    async def failing(scope, receive, send):
        raise ValueError("SECRET_KEY and article text")

    sent = request(app=failing)
    assert sent[0]["status"] == 500
    body = json.loads(sent[1]["body"])
    assert body["code"] == "internal_error"
    assert "SECRET_KEY" not in json.dumps(body)
    log = json.loads((tmp_path / "logs" / "backend.jsonl").read_text())
    assert log["error_id"] == body["error_id"]
    assert log["request_id"] == dict(sent[0]["headers"])[b"x-request-id"].decode()


def test_explicit_proxy_origin_is_exact_and_opt_in(monkeypatch):
    from backend.app.security import _origin_matches

    origin = "https://example-space-8000.app.github.dev"
    monkeypatch.delenv("NI_TRUSTED_ORIGIN", raising=False)
    assert not _origin_matches(origin.encode(), ("127.0.0.1", 8000), "http")
    monkeypatch.setenv("NI_TRUSTED_ORIGIN", origin)
    assert _origin_matches(origin.encode(), ("127.0.0.1", 8000), "http")
    for bad in [
        origin + "/",
        origin + ".evil.test",
        origin + "?x=1",
        origin + "#x",
        "http://example-space-8000.app.github.dev",
        "https://evil.test",
    ]:
        assert not _origin_matches(bad.encode(), ("127.0.0.1", 8000), "http")
