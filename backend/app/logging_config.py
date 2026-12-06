"""Bounded, private operational logs without request or exception contents.

Only structured fields constructed here are written. Exception messages, source
lines, locals, request URLs, and third-party response bodies are deliberately
excluded: redacting arbitrary traceback strings cannot reliably protect secrets.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any
from uuid import uuid4

MAX_BYTES = 5 * 1024 * 1024
BACKUP_COUNT = 5
LOGGER_NAME = "news_intelligence.operations"
_LOGGER = logging.getLogger(LOGGER_NAME)
_LOGGER.propagate = False
_LOGGER.setLevel(logging.INFO)
_LOCK = threading.RLock()
_PATH: Path | None = None
_STATUS = "unconfigured"
_WARNING_EMITTED = False
_CODE = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,95}\Z")
_ID = re.compile(r"[a-fA-F0-9-]{16,64}\Z")
_PROVIDERS = {"bbc", "nhk", "groq", "alpha", "alphavantage", "alpha_vantage", "prices", "yfinance"}


def _failed() -> None:
    global _STATUS, _WARNING_EMITTED
    _STATUS = "error"
    # logging.handleError normally prints the original record and traceback.
    # Never invoke it for records which could come from third-party libraries.
    if not _WARNING_EMITTED:
        _WARNING_EMITTED = True
        try:
            sys.stderr.write("NEWS INTELLIGENCE: operational log unavailable.\n")
        except (OSError, ValueError):
            pass


class _PrivateRotatingHandler(RotatingFileHandler):
    def _open(self):  # type: ignore[no-untyped-def]
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
        flags |= getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(self.baseFilename, flags, 0o600)
        try:
            # POSIX descriptor permissions do not exist on Windows. There the
            # log inherits the user's data directory ACL; chmod is not an ACL.
            fchmod = getattr(os, "fchmod", None)
            if fchmod is not None:
                fchmod(descriptor, 0o600)
            return os.fdopen(descriptor, self.mode, encoding=self.encoding)
        except BaseException:
            os.close(descriptor)
            raise

    def handleError(self, record: logging.LogRecord) -> None:
        _failed()


def configure_logging(data_dir: str | Path | None = None) -> dict[str, Any]:
    """Initialize once per data directory; failures never mask an app error."""
    global _PATH, _STATUS, _WARNING_EMITTED
    with _LOCK:
        root = Path(data_dir or os.environ.get("NI_DATA_DIR", ".data")).resolve()
        path = root / "logs" / "backend.jsonl"
        if _PATH == path and _LOGGER.handlers and _STATUS == "ready":
            return logging_status()
        for handler in list(_LOGGER.handlers):
            _LOGGER.removeHandler(handler)
            handler.close()
        _PATH = path
        _WARNING_EMITTED = False
        try:
            if path.parent.is_symlink() or path.is_symlink():
                raise OSError("unsafe log destination")
            path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            path.parent.chmod(0o700)
            handler = _PrivateRotatingHandler(
                path, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8"
            )
            handler.setFormatter(logging.Formatter("%(message)s"))
            _LOGGER.addHandler(handler)
            _STATUS = "ready"
        except (OSError, ValueError):
            _failed()
        return logging_status()


def logging_status() -> dict[str, Any]:
    """No absolute paths or credentials are exposed through the status API."""
    return {
        "status": _STATUS,
        "relative_path": "logs/backend.jsonl",
        "max_bytes": MAX_BYTES,
        "backup_count": BACKUP_COUNT,
        "retention": "size_bounded",
    }


def _safe_code(value: str | None, default: str | None = None) -> str | None:
    return value if isinstance(value, str) and _CODE.fullmatch(value) else default


def _exception_data(exc: BaseException) -> list[dict[str, Any]]:
    chain = []
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen and len(chain) < 8:
        seen.add(id(exc))
        frames = []
        trace = exc.__traceback__
        while trace is not None and len(frames) < 40:
            frame = trace.tb_frame
            filename = Path(frame.f_code.co_filename).name
            frames.append(
                {
                    "file": _safe_code(filename, "unknown"),
                    "function": _safe_code(frame.f_code.co_name, "unknown"),
                    "line": trace.tb_lineno,
                }
            )
            trace = trace.tb_next
        chain.append(
            {
                "type": _safe_code(type(exc).__name__, "Exception"),
                "frames": frames,
            }
        )
        next_exc = exc.__cause__
        if next_exc is None and not exc.__suppress_context__:
            next_exc = exc.__context__
        if next_exc is None:
            break
        exc = next_exc
    return chain


def report_exception(
    exc: BaseException,
    event: str,
    *,
    workspace: str | None = None,
    job_id: str | None = None,
    task: str | None = None,
    provider: str | None = None,
    request_id: str | None = None,
) -> str:
    """Return a correlation ID even when the log destination is unavailable.

    Callers supply application-defined event/task names and generated IDs, never
    messages, URLs, input text or arbitrary exception attributes.
    """
    error_id = uuid4().hex
    payload: dict[str, Any] = {
        "at": datetime.now(timezone.utc).isoformat(),
        "level": "error",
        "event": _safe_code(event, "internal_error"),
        "error_id": error_id,
        "exceptions": _exception_data(exc),
    }
    if workspace in ("real", "demo"):
        payload["workspace"] = workspace
    for key, value in (("job_id", job_id), ("request_id", request_id)):
        if isinstance(value, str) and _ID.fullmatch(value):
            payload[key] = value
    if _safe_code(task):
        payload["task"] = task
    if provider in _PROVIDERS:
        payload["provider"] = provider
    # Lazy setup covers CLI and tests, while lifespan configures the normal app.
    if _PATH != Path(os.environ.get("NI_DATA_DIR", ".data")).resolve() / "logs" / "backend.jsonl":
        configure_logging()
    if not _LOGGER.handlers:
        configure_logging()
    if _LOGGER.handlers:
        try:
            _LOGGER.error(json.dumps(payload, ensure_ascii=False, allow_nan=False))
        except Exception:
            _failed()
    return error_id
