"""Run natively on Linux and Windows; no fake replacement for the OS lock."""

import ipaddress
import socket
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.operations import runtime_lock

CHILD = "from backend.app.operations import runtime_lock\nwith runtime_lock():\n print('acquired', flush=True)\n"


def test_native_process_exclusion_and_release(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    # Existing installations can have an empty POSIX lock file.
    (tmp_path / ".runtime.lock").touch()
    with runtime_lock():
        blocked = subprocess.run([sys.executable, "-c", CHILD], capture_output=True, timeout=30)
        assert blocked.returncode != 0
        assert b"acquired" not in blocked.stdout
    allowed = subprocess.run([sys.executable, "-c", CHILD], capture_output=True, timeout=30)
    assert allowed.returncode == 0, allowed.stderr.decode(errors="replace")
    assert b"acquired" in allowed.stdout


def test_native_lock_released_after_exception(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    with pytest.raises(ValueError):
        with runtime_lock():
            raise ValueError("test")
    with runtime_lock():
        pass


def test_native_application_lifespan_logs_db_and_scheduler(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NI_TRUSTED_ORIGIN", raising=False)
    # Startup and shutdown must not require credentials or make network calls.
    original_connect = socket.socket.connect

    def local_only(sock, address):
        # Windows asyncio creates its wakeup socket using a loopback connection.
        if isinstance(address, tuple) and ipaddress.ip_address(address[0]).is_loopback:
            return original_connect(sock, address)
        pytest.fail("external network forbidden")

    monkeypatch.setattr(socket.socket, "connect", local_only)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/dashboard").status_code == 200
        assert client.get("/api/operations/status").status_code == 200
        with pytest.raises(RuntimeError, match="起動中"):
            with runtime_lock():
                pass
    assert (tmp_path / "real.sqlite").exists()
    assert (tmp_path / "logs" / "backend.jsonl").exists()
    with runtime_lock():
        pass
