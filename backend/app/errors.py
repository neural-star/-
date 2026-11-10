"""Public errors are explicit application messages, never exception strings."""

from __future__ import annotations

import re
from typing import Any

from .logging_config import report_exception


class DomainError(ValueError):
    """A safe, fixed application message with a stable machine-readable code.

    Do not construct this class from str(external_error), external response text,
    request headers, article contents, or credential-bearing URLs.
    """

    def __init__(
        self,
        message: str,
        *,
        code: str = "invalid_input",
        status_code: int = 400,
        error_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.error_id = error_id if error_id and re.fullmatch(r"[a-f0-9]{32}", error_id) else None


def safe_error(
    exc: BaseException,
    event: str = "request.failed",
    *,
    workspace: str | None = None,
    job_id: str | None = None,
    task: str | None = None,
    provider: str | None = None,
    request_id: str | None = None,
) -> tuple[int, dict[str, Any]]:
    # Services may already have persisted an error together with a job/source
    # record. Keep that correlation ID through the HTTP boundary instead of
    # inventing another ID for the same failure.
    error_id = exc.error_id if isinstance(exc, DomainError) else None
    if error_id is None:
        error_id = report_exception(
            exc,
            event,
            workspace=workspace,
            job_id=job_id,
            task=task,
            provider=provider,
            request_id=request_id,
        )
    if isinstance(exc, DomainError):
        return exc.status_code, {
            "detail": exc.message,
            "code": exc.code,
            "error_id": error_id,
        }
    return 500, {
        "detail": "処理に失敗しました。エラーIDを使って運用ログを確認してください。",
        "code": "internal_error",
        "error_id": error_id,
    }
