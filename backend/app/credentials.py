"""Process-only credentials for a single local app instance.

The supplied value is never written to the environment, SQLite, files or logs.
Clearing the override restores the startup environment setting. This drops our
reference; it does not promise cryptographic erasure from Python process memory.
"""

from __future__ import annotations

import os
import re
from threading import RLock
from typing import Literal, TypedDict

from pydantic import SecretStr

from .errors import DomainError

_lock = RLock()
_session_key: SecretStr | None = None
_KEY_FORMAT = re.compile(r"gsk_[A-Za-z0-9_-]{20,196}\Z", re.ASCII)


class GroqKeyStatus(TypedDict):
    configured: bool
    source: Literal["environment", "session", "missing"]
    persistence: Literal["process"]
    applies_to: Literal["real"]
    connection_verified: bool


def get_groq_key() -> str | None:
    """Return the credential only at the external request boundary."""
    with _lock:
        if _session_key is not None:
            return _session_key.get_secret_value()
        return os.environ.get("GROQ_API_KEY") or None


def groq_key_status() -> GroqKeyStatus:
    """Public metadata deliberately excludes value, prefix, suffix and length."""
    with _lock:
        source: Literal["environment", "session", "missing"] = (
            "session"
            if _session_key is not None
            else "environment"
            if os.environ.get("GROQ_API_KEY")
            else "missing"
        )
        return {
            "configured": source != "missing",
            "source": source,
            "persistence": "process",
            "applies_to": "real",
            "connection_verified": False,
        }


def set_groq_key(value: str | SecretStr) -> GroqKeyStatus:
    """Validate syntax locally; setting a key never makes a paid API request."""
    raw = value.get_secret_value() if isinstance(value, SecretStr) else value
    if not isinstance(raw, str) or _KEY_FORMAT.fullmatch(raw) is None:
        raise DomainError(
            "Groq APIキーの形式を確認してください。gsk_で始まるキーを空白なしで入力します。",
            code="invalid_groq_key",
        )
    global _session_key
    with _lock:
        _session_key = SecretStr(raw)
        return groq_key_status()


def clear_session_groq_key() -> GroqKeyStatus:
    """Remove only this process's override; never erase a startup env setting."""
    global _session_key
    with _lock:
        _session_key = None
        return groq_key_status()
