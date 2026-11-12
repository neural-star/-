import json
import logging
import os

import pytest

from backend.app import logging_config as logs
from backend.app.errors import DomainError, safe_error


@pytest.fixture
def log_root(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    logs.configure_logging()
    return tmp_path


def test_exception_and_cause_text_locals_and_paths_are_not_logged(log_root):
    try:
        try:
            secret_local = "ARTICLE_BODY_SECRET"
            raise ValueError("https://provider.test/?apikey=API_KEY_SECRET")
        except ValueError as exc:
            raise RuntimeError("Authorization: Bearer TOKEN_SECRET") from exc
    except RuntimeError as exc:
        error_id = logs.report_exception(
            exc, "provider.failed", workspace="real", provider="groq", job_id="a" * 32
        )
    text = (log_root / "logs" / "backend.jsonl").read_text()
    assert all(
        marker not in text
        for marker in (secret_local, "API_KEY_SECRET", "TOKEN_SECRET", str(log_root), "https://")
    )
    record = json.loads(text)
    assert record["error_id"] == error_id
    assert record["provider"] == "groq"
    assert [exc["type"] for exc in record["exceptions"]] == ["RuntimeError", "ValueError"]
    assert all(
        set(frame) == {"file", "function", "line"}
        for exc in record["exceptions"]
        for frame in exc["frames"]
    )
    assert record["exceptions"][0]["frames"]


def test_domain_errors_are_explicit_unknown_valueerrors_are_private(log_root):
    status, safe = safe_error(DomainError("必要な価格がありません", code="missing_prices"))
    assert status == 400 and safe["code"] == "missing_prices"
    assert safe["detail"] == "必要な価格がありません"
    status, unknown = safe_error(ValueError("PRIVATE_EXTERNAL_PAYLOAD"))
    assert status == 500 and unknown["code"] == "internal_error"
    assert "PRIVATE_EXTERNAL_PAYLOAD" not in json.dumps(unknown)
    assert "PRIVATE_EXTERNAL_PAYLOAD" not in (log_root / "logs" / "backend.jsonl").read_text()


def test_previously_logged_service_failure_keeps_its_correlation_id(log_root):
    error_id = logs.report_exception(RuntimeError("PRIVATE"), "job.failed")
    status, detail = safe_error(
        DomainError("処理に失敗しました", code="job_failed", error_id=error_id),
        "request.failed",
    )
    assert status == 400
    assert detail["error_id"] == error_id
    assert len((log_root / "logs" / "backend.jsonl").read_text().splitlines()) == 1
    _, invalid = safe_error(DomainError("入力エラー", error_id="PRIVATE"))
    assert invalid["error_id"] != "PRIVATE"


def test_rotation_permissions_and_repeated_configuration(log_root):
    logger = logging.getLogger(logs.LOGGER_NAME)
    handler = logger.handlers[0]
    handler.maxBytes = 800
    for _ in range(30):
        logs.report_exception(RuntimeError("not written"), "job.failed")
    paths = list((log_root / "logs").glob("backend.jsonl*"))
    assert len(paths) == logs.BACKUP_COUNT + 1
    if os.name != "nt":
        assert all(path.stat().st_mode & 0o777 == 0o600 for path in paths)
        assert (log_root / "logs").stat().st_mode & 0o777 == 0o700
    for _ in range(3):
        assert logs.configure_logging()["status"] == "ready"
    assert (
        len(
            [
                handler
                for handler in logger.handlers
                if isinstance(handler, logs._PrivateRotatingHandler)
            ]
        )
        == 1
    )


def test_log_destination_failure_does_not_expose_exception(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    (tmp_path / "logs").write_text("not a directory")
    assert logs.configure_logging()["status"] == "error"
    error_id = logs.report_exception(ValueError("SECRET_FROM_EXCEPTION"), "job.failed")
    assert len(error_id) == 32
    captured = capsys.readouterr()
    assert "operational log unavailable" in captured.err
    assert "SECRET_FROM_EXCEPTION" not in captured.err


def test_rejected_metadata_does_not_reintroduce_request_text(log_root):
    logs.report_exception(
        ValueError("secret"),
        "https://example.test/?key=SECRET",
        workspace="SECRET",
        provider="SECRET",
        task="Authorization: Bearer SECRET",
        job_id="SECRET",
    )
    record = json.loads((log_root / "logs" / "backend.jsonl").read_text())
    assert record["event"] == "internal_error"
    assert all(key not in record for key in ("workspace", "provider", "task", "job_id"))


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="symlink unavailable")
def test_log_symlink_destination_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    target = tmp_path / "private.txt"
    target.write_text("untouched")
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "backend.jsonl").symlink_to(target)
    assert logs.configure_logging()["status"] == "error"
    logs.report_exception(ValueError("SECRET"), "job.failed")
    assert target.read_text() == "untouched"


def test_log_open_and_rotation_without_posix_fchmod(tmp_path, monkeypatch):
    from backend.app import logging_config

    monkeypatch.delattr(logging_config.os, "fchmod", raising=False)
    path = tmp_path / "windows-simulation.jsonl"
    handler = logging_config._PrivateRotatingHandler(
        path, maxBytes=30, backupCount=1, encoding="utf-8"
    )
    try:
        import logging

        for _ in range(3):
            handler.emit(logging.LogRecord("test", logging.INFO, "", 0, "safe message", (), None))
        assert path.read_text().strip() == "safe message"
        assert path.with_suffix(".jsonl.1").exists()
    finally:
        handler.close()
