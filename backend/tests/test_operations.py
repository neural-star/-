import asyncio
import json
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from backend.app import operations as ops
from backend.app import services
from backend.app.db import connect, get, put


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NI_DATA_DIR", str(tmp_path))
    app = FastAPI()
    app.include_router(ops.router)

    @app.exception_handler(ValueError)
    async def value_error(request, error):
        return JSONResponse({"detail": str(error)}, status_code=400)

    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))


def test_operations_default_disabled_and_demo_safety(client):
    status = client.get("/api/operations/status").json()
    assert not status["enabled"]
    assert not status["running"]
    assert not status["jobs"]
    assert status["integrity"]["status"] == "unchecked"
    assert (
        client.post(
            "/api/operations/settings", json={"enabled": True, "interval_minutes": 4}
        ).status_code
        == 422
    )
    assert (
        client.post("/api/operations/settings", json={"providers": ["bbc", "bbc"]}).status_code
        == 422
    )
    assert (
        client.post("/api/operations/settings", json={"providers": ["unknown"]}).status_code == 422
    )
    assert (
        client.post(
            "/api/operations/settings", json={"enabled": True}, headers={"X-Workspace": "demo"}
        ).status_code
        == 400
    )
    assert (
        client.post("/api/operations/run", json={}, headers={"X-Workspace": "demo"}).status_code
        == 400
    )
    assert (
        client.post("/api/operations/backup", json={}, headers={"X-Workspace": "demo"}).status_code
        == 200
    )


def test_job_execution_persisted_and_no_network_under_db_lock(client, monkeypatch):
    calls = []

    def sync(provider, workspace):
        assert workspace == "real"
        # Acquiring another write connection inside the provider demonstrates that
        # network I/O is invoked after the runner's write transaction is closed.
        with connect("real") as db:
            put(db, "test", provider, True)
        calls.append(provider)
        return {"count": 3}

    monkeypatch.setattr(services, "sync_news", sync)
    monkeypatch.setattr(services, "reconcile_predictions", lambda workspace: {"items": [{}, {}]})
    response = client.post("/api/operations/run", json={})
    assert response.status_code == 200
    job = response.json()
    assert job["status"] == "success"
    assert calls == ["bbc", "nhk"]
    assert job["steps"][-1] == {"task": "reconcile", "status": "success", "count": 2}
    state = client.get("/api/operations/status").json()
    assert state["jobs"][0]["id"] == job["id"]
    assert state["scheduler"]["consecutive_failures"] == 0
    assert datetime.fromisoformat(state["next_run_at"]) > datetime.now(timezone.utc)
    assert ops.run_jobs("real", automatic=True)["status"] == "disabled"


def test_failures_redacted_and_backed_off(client, monkeypatch):
    secret = "https://provider.example?apikey=secret-value"

    def fail(*args, **kwargs):
        raise RuntimeError(secret)

    monkeypatch.setattr(services, "sync_news", fail)
    client.post(
        "/api/operations/settings",
        json={"providers": ["bbc"], "reconcile": False, "interval_minutes": 5},
    )
    first = client.post("/api/operations/run", json={}).json()
    state = client.get("/api/operations/status").json()
    assert first["status"] == "failed"
    assert secret not in json.dumps(state)
    assert state["scheduler"]["consecutive_failures"] == 1
    delay = datetime.fromisoformat(state["next_run_at"]) - datetime.fromisoformat(
        first["finished_at"]
    )
    assert delay.total_seconds() == 600
    client.post("/api/operations/run", json={})
    assert client.get("/api/operations/status").json()["scheduler"]["consecutive_failures"] == 2


def test_overlapping_jobs_are_refused(client):
    lock = ops.run_lock("real")
    lock.acquire()
    try:
        assert client.get("/api/operations/status").json()["running"]
        assert client.post("/api/operations/run", json={}).status_code == 409
    finally:
        lock.release()


def test_sqlite_backup_restore_keeps_previous_copy(client):
    with connect("real") as db:
        put(db, "test", "value", {"version": 1})
    backup = client.post("/api/operations/backup", json={}).json()
    source, manifest = ops.verify_backup(backup["id"], "real")
    assert manifest["sha256"] == ops.checksum(source)
    with connect("real") as db:
        put(db, "test", "value", {"version": 2})
    with connect("demo") as db:
        put(db, "test", "value", {"version": "demo"})
    result = ops.restore_backup(backup["id"], "real")
    assert result["status"] == "restored"
    assert result["pre_restore_backup"] != backup["id"]
    assert result["integrity"]["status"] == "ok"
    with connect("real") as db:
        assert get(db, "test", "value") == {"version": 1}
    with connect("demo") as db:
        assert get(db, "test", "value") == {"version": "demo"}
    assert len(ops.backups("real")) == 2
    previous, _ = ops.verify_backup(result["pre_restore_backup"], "real")
    import sqlite3

    with sqlite3.connect(previous) as db:
        row = db.execute("SELECT data FROM records WHERE kind='test' AND id='value'").fetchone()
        assert json.loads(row[0]) == {"version": 2}


def test_restore_rejects_tampering_wrong_workspace_and_paths(client):
    backup = ops.create_backup("real")
    with pytest.raises(ValueError):
        ops.restore_backup(backup["id"], "demo")
    with pytest.raises(ValueError):
        ops.restore_backup("../real")
    path = ops.data_root() / "backups" / (backup["id"] + ".sqlite")
    with path.open("ab") as file:
        file.write(b"tampered")
    with pytest.raises(ValueError, match="チェックサム"):
        ops.restore_backup(backup["id"])
    assert ops.integrity_check(ops.data_root() / "real.sqlite")["status"] == "ok"


def test_runtime_lock_prevents_online_restore_and_double_start(client):
    backup = ops.create_backup("real")
    with ops.runtime_lock():
        with pytest.raises(RuntimeError, match="起動中"):
            ops.restore_backup(backup["id"])
        with pytest.raises(RuntimeError, match="起動中"):
            with ops.runtime_lock():
                pass
        # Online backups remain safe and available while serving.
        assert ops.create_backup("real")["workspace"] == "real"
    assert ops.restore_backup(backup["id"])["status"] == "restored"


def test_scheduler_runs_due_job_and_stops(client, monkeypatch):
    client.post(
        "/api/operations/settings",
        json={"enabled": True, "providers": [], "reconcile": True, "interval_minutes": 5},
    )
    calls = []

    async def exercise():
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()

        def fake_run(mode, automatic):
            calls.append((mode, automatic))
            loop.call_soon_threadsafe(stop.set)
            return {"status": "success"}

        monkeypatch.setattr(ops, "run_jobs", fake_run)
        await asyncio.wait_for(ops.scheduler_loop(stop), timeout=2)

    asyncio.run(exercise())
    assert calls == [("real", True)]


def test_lifespan_marks_interrupted_job_without_enabling_collection(client):
    with connect("real") as db:
        put(db, "jobs", "interrupted", {"id": "interrupted", "status": "running"})

    async def exercise():
        async with ops.scheduler_lifespan(FastAPI()):
            with connect("real") as db:
                job = get(db, "jobs", "interrupted")
                assert job["status"] == "interrupted"
                assert job["finished_at"]
                assert not ops.job_settings(db)["enabled"]

    asyncio.run(exercise())


def test_integrity_check_reports_corrupt_database(client):
    path = ops.data_root() / "invalid.sqlite"
    path.write_bytes(b"not a sqlite database")
    assert ops.integrity_check(path)["status"] == "error"


def test_price_jobs_rotate_and_enforce_rolling_budget(client, monkeypatch):
    calls = []
    monkeypatch.setattr(services, "confirmed_stock", lambda db, symbol: {"symbol": symbol})

    def fetch(symbol, workspace):
        calls.append(symbol)
        return {"count": 100}

    monkeypatch.setattr(services, "fetch_prices", fetch)
    cfg = {
        "providers": [],
        "reconcile": False,
        "price_symbols": ["AAPL", "MSFT"],
        "price_request_limit": 1,
    }
    assert client.post("/api/operations/settings", json=cfg).status_code == 200
    first = client.post("/api/operations/run", json={}).json()
    second = client.post("/api/operations/run", json={}).json()
    assert calls == ["AAPL"]
    assert first["steps"][0]["note"].startswith("未調整価格")
    assert second["steps"][0]["symbol"] == "MSFT"
    assert second["steps"][0]["status"] == "blocked"
    assert "24時間" in second["steps"][0]["error"]


def test_model_jobs_only_adopt_eligible_candidates_and_do_not_spin(client, monkeypatch):
    trained = []
    adopted = []

    def train(symbol, workspace):
        trained.append(symbol)
        return {"id": "candidate", "eligible": False}

    monkeypatch.setattr(services, "train_model", train)
    monkeypatch.setattr(services, "activate_model", lambda id, workspace: adopted.append(id))
    cfg = {
        "providers": [],
        "reconcile": False,
        "model_symbols": ["AAPL"],
        "auto_train": True,
        "auto_adopt": True,
    }
    client.post("/api/operations/settings", json=cfg)
    first = client.post("/api/operations/run", json={}).json()
    client.post("/api/operations/run", json={})
    assert trained == ["AAPL"] and adopted == []
    assert first["steps"][0]["eligible"] is False
    with connect("real") as db:
        state = get(db, "ops_state", "main")
        state["model_next_at"] = {}
        put(db, "ops_state", "main", state)
    monkeypatch.setattr(
        services,
        "train_model",
        lambda symbol, workspace: {"id": "eligible-model", "eligible": True},
    )
    assert client.post("/api/operations/run", json={}).json()["steps"][0]["adopted"]
    assert adopted == ["eligible-model"]


def test_model_holdout_wait_is_blocked_without_exposing_error(client, monkeypatch):
    def waiting(*args, **kwargs):
        raise ValueError("未使用評価期間が不足; internal-sensitive-detail")

    monkeypatch.setattr(services, "train_model", waiting)
    client.post(
        "/api/operations/settings",
        json={"providers": [], "reconcile": False, "auto_train": True, "model_symbols": ["TEST"]},
    )
    result = client.post("/api/operations/run", json={}).json()
    assert result["steps"][0]["status"] == "blocked"
    assert "internal-sensitive-detail" not in json.dumps(result)
    status = client.get("/api/operations/status").json()
    assert status["scheduler"]["consecutive_failures"] == 0
    assert datetime.fromisoformat(status["scheduler"]["model_next_at"]["TEST"]) > datetime.now(
        timezone.utc
    )


def test_backup_cannot_be_relabeled_as_other_workspace(client):
    backup = ops.create_backup("real")
    root = ops.data_root() / "backups"
    new_id = backup["id"].replace("real-", "demo-", 1)
    (root / f"{new_id}.sqlite").write_bytes((root / f"{backup['id']}.sqlite").read_bytes())
    forged = {**backup, "id": new_id, "workspace": "demo"}
    (root / f"{new_id}.json").write_text(json.dumps(forged))
    with pytest.raises(ValueError, match="検証に失敗"):
        ops.verify_backup(new_id, "demo")


def test_price_request_budget_survives_interrupted_attempt(client, monkeypatch):
    class SimulatedProcessStop(BaseException):
        pass

    monkeypatch.setattr(services, "confirmed_stock", lambda db, symbol: {"symbol": symbol})

    def interrupted(*args, **kwargs):
        raise SimulatedProcessStop()

    monkeypatch.setattr(services, "fetch_prices", interrupted)
    client.post(
        "/api/operations/settings",
        json={
            "providers": [],
            "reconcile": False,
            "price_symbols": ["TEST"],
            "price_request_limit": 1,
        },
    )
    with pytest.raises(SimulatedProcessStop):
        ops.run_jobs()
    result = ops.run_jobs()
    assert result["steps"][0]["status"] == "blocked"
    assert "24時間" in result["steps"][0]["error"]


@pytest.mark.parametrize(
    "freshness,latest,age", [("stale", "2026-08-08T00:00:00Z", 2232), ("empty", None, None)]
)
def test_old_or_empty_feeds_are_warnings_not_fresh_success(
    client, monkeypatch, freshness, latest, age
):
    monkeypatch.setattr(
        services,
        "sync_news",
        lambda provider, workspace: {
            "count": 0,
            "new_count": 0,
            "freshness": freshness,
            "latest_published_at": latest,
            "age_hours": age,
        },
    )
    client.post(
        "/api/operations/settings",
        json={"providers": ["nhk"], "reconcile": False, "interval_minutes": 5},
    )
    job = client.post("/api/operations/run", json={}).json()
    assert job["status"] == "warning"
    step = job["steps"][0]
    assert step["status"] == "warning" and step["freshness"] == freshness
    assert step["latest_published_at"] == latest and step["age_hours"] == age
    assert "最新データとして扱わず" in step["warning"]
    status = client.get("/api/operations/status").json()
    assert status["jobs"][0]["steps"][0]["freshness"] == freshness
    assert status["scheduler"]["last_status"] == "warning"
    assert status["scheduler"]["consecutive_failures"] == 0
    assert status["scheduler"]["consecutive_warnings"] == 1
    delay = datetime.fromisoformat(status["next_run_at"]) - datetime.fromisoformat(
        job["finished_at"]
    )
    assert delay.total_seconds() == 600


def test_fresh_feed_resets_stale_warning_backoff(client, monkeypatch):
    monkeypatch.setattr(
        services,
        "sync_news",
        lambda provider, workspace: {
            "count": 5,
            "new_count": 0,
            "freshness": "stale",
            "latest_published_at": "2026-08-08T00:00:00Z",
            "age_hours": 2232,
        },
    )
    client.post(
        "/api/operations/settings",
        json={"providers": ["bbc"], "reconcile": False, "interval_minutes": 5},
    )
    client.post("/api/operations/run", json={})
    monkeypatch.setattr(
        services,
        "sync_news",
        lambda provider, workspace: {
            "count": 5,
            "new_count": 0,
            "freshness": "recent",
            "latest_published_at": "2026-11-09T10:00:00Z",
            "age_hours": 1,
        },
    )
    result = client.post("/api/operations/run", json={}).json()
    assert result["status"] == "success"
    status = client.get("/api/operations/status").json()
    assert status["scheduler"]["consecutive_warnings"] == 0
    assert (
        datetime.fromisoformat(status["next_run_at"])
        - datetime.fromisoformat(result["finished_at"])
    ).total_seconds() == 300


def test_scheduler_failure_preserves_rotation_model_wait_and_safe_error(client):
    with connect() as db:
        put(
            db,
            "ops_state",
            "main",
            {
                "price_cursor": 7,
                "model_next_at": {"TEST": "2027-01-01T00:00:00Z"},
                "consecutive_failures": 2,
            },
        )
    ops._record_scheduler_failure(RuntimeError("private-url?api_key=marker-secret"))
    with connect() as db:
        state = get(db, "ops_state", "main")
    assert state["price_cursor"] == 7
    assert state["model_next_at"] == {"TEST": "2027-01-01T00:00:00Z"}
    assert state["consecutive_failures"] == 3
    assert state["error_id"] and state["error_type"] == "RuntimeError"
    assert "marker-secret" not in json.dumps(state)


def test_scheduler_recovers_when_reading_db_fails(client, monkeypatch):
    from contextlib import contextmanager

    client.post(
        "/api/operations/settings", json={"enabled": True, "providers": [], "reconcile": False}
    )
    original_connect = ops.connect
    original_wait = asyncio.wait_for
    calls = []

    @contextmanager
    def unreliable(mode="real"):
        calls.append("connect")
        if len(calls) == 1:
            raise OSError("temporary SQLite failure")
        with original_connect(mode) as db:
            yield db

    async def exercise():
        stop = asyncio.Event()

        async def quick_wait(awaitable, timeout):
            return await original_wait(awaitable, timeout=0.001)

        def run(*args):
            loop.call_soon_threadsafe(stop.set)
            return {"status": "success"}

        loop = asyncio.get_running_loop()
        monkeypatch.setattr(ops, "connect", unreliable)
        monkeypatch.setattr(ops.asyncio, "wait_for", quick_wait)
        monkeypatch.setattr(ops, "run_jobs", run)

        # First failure may set a future retry. Clear due to exercise recovery
        # without waiting five actual minutes.
        def no_due_failure(error):
            with original_connect() as db:
                prior = get(db, "ops_state", "main", {})
                put(db, "ops_state", "main", {**prior, "next_run_at": None})

        monkeypatch.setattr(ops, "_record_scheduler_failure", no_due_failure)
        await original_wait(ops.scheduler_loop(stop), timeout=2)

    asyncio.run(exercise())
    assert len(calls) >= 2


def test_status_reads_cached_integrity_and_maintenance_runs_once(client, monkeypatch):
    checks = []

    def check(path, quick=False):
        checks.append(quick)
        return {
            "status": "ok",
            "checked_at": ops.now(),
            "method": "quick_check" if quick else "integrity_check",
        }

    monkeypatch.setattr(ops, "integrity_check", check)
    assert client.get("/api/operations/status").json()["integrity"]["status"] == "unchecked"
    ops.refresh_integrity()
    ops.refresh_integrity()
    for _ in range(3):
        assert client.get("/api/operations/status").json()["integrity"]["status"] == "ok"
    assert checks == [True]
    assert client.post("/api/operations/integrity", json={}).status_code == 200
    assert checks == [True, False]


def test_provider_io_does_not_overwrite_newer_user_scheduler_state(client, monkeypatch):
    client.post(
        "/api/operations/settings", json={"enabled": True, "providers": ["bbc"], "reconcile": False}
    )

    def sync(provider, workspace):
        with connect() as db:
            state = get(db, "ops_state", "main", {})
            put(
                db,
                "ops_state",
                "main",
                {**state, "price_cursor": 99, "model_next_at": {"OTHER": "2027-01-01T00:00:00Z"}},
            )
            config = ops.job_settings(db)
            put(db, "settings", "jobs", {**config, "enabled": False})
        return {"count": 1}

    monkeypatch.setattr(services, "sync_news", sync)
    ops.run_jobs()
    with connect() as db:
        state = get(db, "ops_state", "main")
    assert state["price_cursor"] == 99
    assert state["model_next_at"] == {"OTHER": "2027-01-01T00:00:00Z"}
    assert state["next_run_at"] is None


def test_backup_verify_restore_close_all_sqlite_connections(client, monkeypatch):
    import sqlite3

    opened = []
    original = sqlite3.connect

    class TrackedConnection(sqlite3.Connection):
        was_closed = False

        def close(self):
            self.was_closed = True
            super().close()

    def tracked(*args, **kwargs):
        connection = original(*args, **kwargs, factory=TrackedConnection)
        opened.append(connection)
        return connection

    monkeypatch.setattr(sqlite3, "connect", tracked)
    backup = ops.create_backup()
    ops.verify_backup(backup["id"], "real")
    ops.restore_backup(backup["id"])
    assert len(opened) >= 4 and all(c.was_closed for c in opened)


def test_restore_sync_uses_writable_descriptor(client, monkeypatch):
    import os

    original = os.fsync

    def writable_sync(fd):
        # Windows _commit rejects read-only descriptors. Detect this on Linux too.
        os.write(fd, b"")
        return original(fd)

    backup = ops.create_backup("real")
    monkeypatch.setattr(os, "fsync", writable_sync)
    assert ops.restore_backup(backup["id"])["status"] == "restored"
