"""Local-only ASGI boundary independent of URL parser Host reconstruction."""

from __future__ import annotations

import ipaddress
import json
import os
import re
from urllib.parse import urlsplit
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .errors import safe_error

MAX_BODY_BYTES = 12_000_000
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_HOST = re.compile(
    r"(?P<name>localhost|127\.0\.0\.1|\[::1\])(?::(?P<port>[0-9]{1,5}))?\Z", re.IGNORECASE
)
_GENERIC_HOST = re.compile(r"(?:[A-Za-z0-9.-]+|\[[A-Fa-f0-9:]+\])(?::[0-9]{1,5})?\Z")
_SECURITY_HEADERS = {
    b"x-content-type-options": b"nosniff",
    b"referrer-policy": b"no-referrer",
    b"content-security-policy": b"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'",
}


def parse_host(raw: bytes, scheme: str) -> tuple[str, int]:
    """Raise ValueError for malformed authority, PermissionError for nonlocal."""
    try:
        value = raw.decode("ascii")
    except UnicodeDecodeError as exc:
        raise ValueError("invalid host") from exc
    match = _HOST.fullmatch(value)
    if match is None:
        if _GENERIC_HOST.fullmatch(value):
            raise PermissionError("nonlocal host")
        raise ValueError("invalid host")
    port = int(match["port"]) if match["port"] is not None else (443 if scheme == "https" else 80)
    if not 1 <= port <= 65535:
        raise ValueError("invalid port")
    return match["name"].lower(), port


def _headers(scope: Scope, key: bytes) -> list[bytes]:
    return [value for name, value in scope.get("headers", []) if name.lower() == key]


def _origin_matches(raw: bytes, host: tuple[str, int], scheme: str) -> bool:
    try:
        value = raw.decode("ascii")
        # urlsplit strips some whitespace and control bytes; reject first.
        if not value or any(ord(c) <= 32 or ord(c) >= 127 for c in value):
            return False
        parsed = urlsplit(value)
        if parsed.scheme not in ("http", "https"):
            return False
        if parsed.path or parsed.query or parsed.fragment or parsed.username or parsed.password:
            return False
        # Empty query/fragment delimiters are invalid too.
        if "?" in value or "#" in value:
            return False
        trusted = os.environ.get("NI_TRUSTED_ORIGIN", "")
        # Explicit single HTTPS origin for an authenticated forwarding proxy.
        # The raw Host and loopback-peer guards still run independently.
        if (
            trusted
            and value == trusted
            and parsed.scheme == "https"
            and parsed.hostname
            and parsed.netloc == parsed.hostname
            and parsed.port is None
        ):
            return True
        return (
            parsed.scheme == scheme
            and parse_host(parsed.netloc.encode("ascii"), parsed.scheme) == host
        )
    except (ValueError, PermissionError, UnicodeError):
        return False


async def _respond(send: Send, status: int, detail: str, code: str) -> None:
    body = json.dumps({"detail": detail, "code": code}, ensure_ascii=False).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class LocalAccessMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        started = False

        async def secure_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() not in _SECURITY_HEADERS
                ]
                headers.extend(_SECURITY_HEADERS.items())
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        host_values = _headers(scope, b"host")
        if len(host_values) != 1:
            await _respond(secure_send, 400, "Hostヘッダーを1つ指定してください。", "invalid_host")
            return
        scheme = scope.get("scheme", "http")
        try:
            host = parse_host(host_values[0], scheme)
        except PermissionError:
            await _respond(secure_send, 403, "ローカルアクセス専用です。", "nonlocal_host")
            return
        except ValueError:
            await _respond(secure_send, 400, "Hostヘッダーの形式が不正です。", "invalid_host")
            return
        peer = scope.get("client")
        try:
            is_local = bool(peer) and ipaddress.ip_address(peer[0]).is_loopback
        except ValueError:
            is_local = False
        if not is_local:
            await _respond(
                secure_send, 403, "ループバック接続のみ許可されています。", "nonlocal_peer"
            )
            return
        lengths = _headers(scope, b"content-length")
        if len(lengths) > 1 or (lengths and not re.fullmatch(rb"[0-9]+", lengths[0])):
            await _respond(
                secure_send, 400, "Content-Lengthの形式が不正です。", "invalid_content_length"
            )
            return
        # Limit digits before int() to avoid Python's oversized integer limit.
        if lengths and (len(lengths[0]) > 10 or int(lengths[0]) > MAX_BODY_BYTES):
            await _respond(secure_send, 413, "入力サイズ上限12MBを超えました。", "body_too_large")
            return
        declared = int(lengths[0]) if lengths else None
        buffered: bytes | None = None
        if scope.get("method") not in _SAFE_METHODS:
            origins = _headers(scope, b"origin")
            sites = _headers(scope, b"sec-fetch-site")
            if (
                len(origins) > 1
                or (origins and not _origin_matches(origins[0], host, scheme))
                or any(value == b"cross-site" for value in sites)
            ):
                await _respond(
                    secure_send, 403, "同一オリジンからの操作のみ許可されています。", "cross_origin"
                )
                return
            content_types = _headers(scope, b"content-type")
            if (
                len(content_types) != 1
                or content_types[0].split(b";")[0].strip().lower() != b"application/json"
            ):
                await _respond(secure_send, 415, "application/jsonが必要です。", "json_required")
                return
            chunks = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                if message["type"] != "http.request":
                    continue
                chunks.extend(message.get("body", b""))
                if len(chunks) > MAX_BODY_BYTES:
                    await _respond(
                        secure_send, 413, "入力サイズ上限12MBを超えました。", "body_too_large"
                    )
                    return
                if not message.get("more_body", False):
                    break
            if declared is not None and len(chunks) != declared:
                await _respond(
                    secure_send,
                    400,
                    "入力サイズが宣言値と一致しません。",
                    "content_length_mismatch",
                )
                return
            buffered = bytes(chunks)

        async def replay_receive() -> Message:
            nonlocal buffered
            if buffered is not None:
                body, buffered = buffered, None
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        try:
            await self.app(scope, replay_receive, secure_send)
        except Exception as exc:
            status, payload = safe_error(exc, "request.failed", request_id=request_id)
            if not started:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                await secure_send(
                    {
                        "type": "http.response.start",
                        "status": status,
                        "headers": [
                            (b"content-type", b"application/json; charset=utf-8"),
                            (b"content-length", str(len(body)).encode()),
                        ],
                    }
                )
                await secure_send({"type": "http.response.body", "body": body})
            # A started response cannot be replaced. Log without re-raising into
            # Uvicorn's unredacted traceback handler; streaming isn't used by APIs.
