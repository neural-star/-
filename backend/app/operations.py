"""Opt-in local collection jobs and verified SQLite backups.

No jobs run at import time. The runtime lock coordinates this service and the
restore CLI; arbitrary third-party SQLite clients must also be stopped to restore.
"""

import asyncio
import errno
import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
from contextlib import asynccontextmanager, closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from .db import connect, dumps, get, now, put, uid
from .repository import archive_jobs, price_attempts, recent_records, record_count

router = APIRouter(prefix="/api/operations", tags=["operations"])
DEFAULT_JOB_SETTINGS = {
    "enabled": False,
    "interval_minutes": 30,
    "providers": ["bbc", "nhk"],
    "reconcile": True,
    "price_symbols": [],
    "price_request_limit": 10,
    "model_symbols": [],
    "auto_train": False,
    "auto_adopt": False,
    "job_archive_days": 90,
}
_RUN_LOCKS = {}
_LOCKS_GUARD = threading.Lock()
_BACKUP_ID = re.compile(r"^(real|demo)-[0-9]{8}T[0-9]{12}Z-[0-9a-f]{8}$")


def data_root():
    root = Path(os.environ.get("NI_DATA_DIR", ".data")).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def workspace(value):
    if value not in ("real", "demo"):
        raise HTTPException(400, "モードはrealまたはdemoです")
    return value


@contextmanager
def runtime_lock():
    """Exclusive advisory lock, held for the life of a serving process or restore."""
    with (data_root() / ".runtime.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            # Lock the same first byte on every acquisition, including legacy
            # empty lock files. Never truncate or unlink a live lock file.
            if handle.seek(0, os.SEEK_END) == 0:
                handle.write(b"\0")
                handle.flush()

            def acquire():
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

            def release():
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            def acquire():
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

            def release():
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

        try:
            acquire()
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            raise RuntimeError(
                "アプリが起動中です。停止後に実行してください（二重起動・稼働中の復元は禁止）。"
            ) from error
        try:
            yield
        finally:
            release()


class JobSettings(BaseModel):
    enabled: bool = False
    interval_minutes: int = Field(default=30, ge=5, le=1440)
    providers: list[Literal["bbc", "nhk"]] = Field(
        default_factory=lambda: ["bbc", "nhk"], max_length=2
    )
    reconcile: bool = True
    price_symbols: list[str] = Field(default_factory=list, max_length=100)
    price_request_limit: int = Field(default=10, ge=1, le=25)
    model_symbols: list[str] = Field(default_factory=list, max_length=100)
    auto_train: bool = False
    auto_adopt: bool = False
    job_archive_days: int = Field(default=90, ge=2, le=3650)

    @field_validator("price_symbols", "model_symbols")
    @classmethod
    def symbols(cls, value):
        if len(set(value)) != len(value) or any(
            not re.fullmatch(r"[A-Za-z0-9.^:_-]{1,30}", symbol) for symbol in value
        ):
            raise ValueError("銘柄は重複のない有効な識別子を指定してください")
        return value

    @field_validator("providers")
    @classmethod
    def no_duplicates(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("配信元を重複して指定できません")
        return value


def job_settings(db):
    return {**DEFAULT_JOB_SETTINGS, **get(db, "settings", "jobs", {})}


def run_lock(mode):
    key = (str(data_root()), mode)
    with _LOCKS_GUARD:
        return _RUN_LOCKS.setdefault(key, threading.Lock())


def run_jobs(mode="real", automatic=False):
    """One bounded attempt per configured provider; no network while holding a DB."""
    mode = workspace(mode)
    if mode == "demo":
        raise HTTPException(400, "デモモードでは外部取得・定期ジョブを実行しません")
    lock = run_lock(mode)
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "取得・照合ジョブは実行中です")
    try:
        with connect(mode) as db:
            cfg = job_settings(db)
            if automatic and not cfg["enabled"]:
                return {"status": "disabled"}
            previous = get(db, "ops_state", "main", {})
            job = {
                "id": uid(),
                "started_at": now(),
                "finished_at": None,
                "status": "running",
                "automatic": automatic,
                "steps": [],
            }
            put(db, "jobs", job["id"], job)
        extra_state = {}
        step: dict[str, Any]
        from . import services
        from .logging_config import report_exception

        for provider in cfg["providers"]:
            step = {"task": f"sync:{provider}"}
            try:
                result = services.sync_news(provider, workspace="real")
                step.update(
                    status="success",
                    count=result.get("count", 0),
                    new_count=result.get("new_count", 0),
                    skipped_count=result.get("skipped_count", 0),
                    reason_counts=result.get("reason_counts", {}),
                    freshness=result.get("freshness", "unknown"),
                    latest_published_at=result.get("latest_published_at"),
                    age_hours=result.get("age_hours"),
                )
                if result.get("freshness") in ("stale", "empty"):
                    step.update(
                        status="warning",
                        warning="配信元への接続は成功しましたが、記事が古いか空です。最新データとして扱わず、提供状況を確認してください。",
                    )
                if result.get("skipped_count"):
                    step.update(
                        status="warning",
                        warning="不正な配信項目をスキップしました。件数と理由を確認してください。",
                    )
            except Exception as error:
                error_id = report_exception(
                    error, "job_source_failed", workspace=mode, job_id=job["id"], provider=provider
                )
                step.update(
                    status="failed",
                    error_type=type(error).__name__,
                    error_id=error_id,
                    error="配信元の取得・入力検証に失敗しました。データソースの状態とログを確認してください。",
                )
            job["steps"].append(step)
        if cfg.get("price_symbols"):
            index = previous.get("price_cursor", 0) % len(cfg["price_symbols"])
            symbol = cfg["price_symbols"][index]
            step = {"task": "prices:" + symbol, "symbol": symbol}
            threshold = datetime.now(timezone.utc) - timedelta(hours=24)
            with connect(mode) as db:
                attempts = price_attempts(db, threshold.isoformat())
            if attempts >= cfg.get("price_request_limit", 10):
                step.update(
                    status="blocked",
                    error="自動価格取得の24時間リクエスト上限に達しました。手動利用・他アプリの利用枠は別途確認してください。",
                )
            else:
                try:
                    with connect(mode) as db:
                        services.confirmed_stock(db, symbol)
                    step["attempted"] = True
                    # Reserve the request in the durable log before network I/O;
                    # a killed process must not reset the rolling API budget.
                    with connect(mode) as db:
                        put(db, "jobs", job["id"], {**job, "steps": [*job["steps"], step]})
                    result = services.fetch_prices(symbol, workspace="real")
                    step.update(
                        status="success",
                        count=result.get("count", 0),
                        note="未調整価格。学習用の調整済み価格とベンチマークは別途必要です。",
                    )
                except (ValueError, HTTPException) as error:
                    step.update(
                        error_type=type(error).__name__,
                        error_id=report_exception(
                            error, "job_price_blocked", workspace=mode, job_id=job["id"]
                        ),
                    )
                    if getattr(error, "status_code", 400) >= 500:
                        step.update(
                            status="failed",
                            error="価格取得に失敗しました。接続設定・配信元を確認してください。",
                        )
                    else:
                        step.update(
                            status="blocked",
                            error="取扱確認、APIキー、銘柄対応、利用枠を確認してください。",
                        )
                except Exception as error:
                    step.update(
                        status="failed",
                        error_type=type(error).__name__,
                        error_id=report_exception(
                            error, "job_price_failed", workspace=mode, job_id=job["id"]
                        ),
                        error="価格取得に失敗しました。接続設定・配信元を確認してください。",
                    )
                extra_state["price_cursor"] = index + 1
            job["steps"].append(step)
        if cfg["reconcile"]:
            step = {"task": "reconcile"}
            try:
                result = services.reconcile_predictions(workspace="real")
                step.update(status="success", count=len(result.get("items", [])))
            except Exception as error:
                step.update(
                    status="failed",
                    error_type=type(error).__name__,
                    error_id=report_exception(
                        error, "job_reconcile_failed", workspace=mode, job_id=job["id"]
                    ),
                    error="実績照合に失敗しました。価格・ベンチマークの出典と計算条件を確認してください。",
                )
            job["steps"].append(step)
        model_next = dict(previous.get("model_next_at", {}))
        model_updates = {}
        if cfg.get("auto_train") and cfg.get("model_symbols"):
            # Bound CPU work to one symbol per run. A blocked model waits a day,
            # rather than retraining on the same holdout every polling interval.
            candidates = [
                symbol
                for symbol in cfg["model_symbols"]
                if not model_next.get(symbol)
                or datetime.fromisoformat(model_next[symbol]) <= datetime.now(timezone.utc)
            ]
            if candidates:
                symbol = candidates[0]
                step = {"task": "train:" + symbol, "symbol": symbol}
                try:
                    model = services.train_model(symbol, workspace="real")
                    if not isinstance(model, dict):
                        step.update(
                            status="blocked",
                            error="学習・評価条件を満たしていません。新しい事例・未使用の評価期間・更新間隔を確認してください。",
                        )
                    else:
                        step.update(
                            status="success", model_id=model["id"], eligible=model["eligible"]
                        )
                        if cfg.get("auto_adopt") and model["eligible"]:
                            services.activate_model(model["id"], workspace="real")
                            step["adopted"] = True
                except (ValueError, HTTPException) as error:
                    step.update(
                        status="blocked",
                        error_type=type(error).__name__,
                        error_id=report_exception(
                            error, "job_train_blocked", workspace=mode, job_id=job["id"]
                        ),
                        error="取扱確認または学習・評価条件を満たしていません。新しい事例・評価期間・更新間隔を確認してください。",
                    )
                except Exception as error:
                    step.update(
                        status="failed",
                        error_type=type(error).__name__,
                        error_id=report_exception(
                            error, "job_train_failed", workspace=mode, job_id=job["id"]
                        ),
                        error="ローカル学習に失敗しました。データと学習履歴を確認してください。",
                    )
                model_next[symbol] = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
                model_updates[symbol] = model_next[symbol]
                job["steps"].append(step)
        extra_state["model_next_at"] = model_updates
        failed = sum(s["status"] == "failed" for s in job["steps"])
        warned = sum(s["status"] == "warning" for s in job["steps"])
        job["status"] = (
            "failed"
            if failed and failed == len(job["steps"])
            else "partial"
            if failed
            else "warning"
            if warned
            else "success"
        )
        job["finished_at"] = now()
        streak = previous.get("consecutive_failures", 0) + 1 if failed else 0
        warning_streak = previous.get("consecutive_warnings", 0) + 1 if warned else 0
        # Successful transport is not proof of fresh data. Stale/empty feeds use
        # a gentler backoff (2x, 4x, 8x), capped at a day like transport errors.
        multiplier = max(2 ** min(streak, 5), 2 ** min(warning_streak, 3))
        delay = min(1440, cfg["interval_minutes"] * multiplier)
        state = {
            **previous,
            **extra_state,
            "last_attempt_at": job["started_at"],
            "last_finished_at": job["finished_at"],
            "last_status": job["status"],
            "consecutive_failures": streak,
            "consecutive_warnings": warning_streak,
            "next_run_at": (
                datetime.fromisoformat(job["finished_at"]) + timedelta(minutes=delay)
            ).isoformat(),
        }
        with connect(mode) as db:
            db.execute("BEGIN IMMEDIATE")
            latest = get(db, "ops_state", "main", {})
            # Update only job-owned fields; do not restore stale scheduling state
            # changed by a user while provider I/O was in progress.
            owned = {
                key: value
                for key, value in state.items()
                if key not in previous or value != previous[key]
            }
            state = {
                **latest,
                **owned,
                "model_next_at": {**latest.get("model_next_at", {}), **model_updates},
            }
            if cfg["enabled"] and not job_settings(db)["enabled"]:
                state["next_run_at"] = None
            put(db, "jobs", job["id"], job)
            put(db, "ops_state", "main", state)
            archive_jobs(db, cfg["job_archive_days"])
        return job
    finally:
        lock.release()


def integrity_check(path, quick=False):
    try:
        with closing(sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)) as db:
            result = db.execute(
                "PRAGMA quick_check" if quick else "PRAGMA integrity_check"
            ).fetchall()
            foreign_keys = db.execute("PRAGMA foreign_key_check").fetchall()
            tables = {
                row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            schema_version = db.execute("PRAGMA user_version").fetchone()[0]
        if (
            result != [("ok",)]
            or foreign_keys
            or not {"records", "prices", "predictions"} <= tables
        ):
            raise ValueError("invalid database")
        return {
            "status": "ok",
            "checked_at": now(),
            "schema_version": schema_version,
            "method": "quick_check" if quick else "integrity_check",
        }
    except (sqlite3.Error, ValueError, OSError):
        return {
            "status": "error",
            "checked_at": now(),
            "message": "DBの整合性または必要なテーブルを確認できません",
        }


def checksum(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def create_backup(mode="real"):
    mode = workspace(mode)
    root = data_root()
    backup_dir = root / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    id = f"{mode}-{stamp}-{uid()[:8]}"
    path = backup_dir / f"{id}.sqlite"
    # SQLite backup includes committed WAL data and is safe while serving.
    with connect(mode) as source:
        with closing(sqlite3.connect(path)) as destination:
            source.commit()
            source.backup(destination)
    integrity = integrity_check(path)
    if integrity["status"] != "ok":
        path.unlink(missing_ok=True)
        raise ValueError("バックアップのDB整合性を確認できませんでした")
    manifest = {
        "id": id,
        "workspace": mode,
        "created_at": now(),
        "sha256": checksum(path),
        "bytes": path.stat().st_size,
        "schema_version": integrity["schema_version"],
    }
    manifest_path = backup_dir / f"{id}.json"
    with manifest_path.open("x", encoding="utf-8") as f:
        f.write(dumps(manifest))
        f.flush()
        os.fsync(f.fileno())
    return manifest


def backups(mode):
    result = []
    directory = data_root() / "backups"
    if not directory.exists():
        return result
    for path in sorted(directory.glob(f"{mode}-*.json"), reverse=True)[:200]:
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
            if (
                _BACKUP_ID.fullmatch(manifest["id"])
                and manifest["workspace"] == mode
                and (directory / f"{manifest['id']}.sqlite").is_file()
            ):
                result.append(manifest)
        except (ValueError, TypeError, KeyError, OSError):
            continue
    return result


def verify_backup(id, mode):
    mode = workspace(mode)
    if not _BACKUP_ID.fullmatch(id) or not id.startswith(mode + "-"):
        raise ValueError("復元対象のバックアップIDとワークスペースが一致しません")
    directory = data_root() / "backups"
    path = directory / f"{id}.sqlite"
    try:
        manifest = json.loads((directory / f"{id}.json").read_text(encoding="utf-8"))
        if manifest["id"] != id or manifest["workspace"] != mode or path.is_symlink():
            raise ValueError("manifest mismatch")
        if manifest["bytes"] != path.stat().st_size or manifest["sha256"] != checksum(path):
            raise ValueError("checksum mismatch")
        if integrity_check(path)["status"] != "ok":
            raise ValueError("integrity mismatch")
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
            row = db.execute(
                "SELECT data FROM records WHERE kind='meta' AND id='workspace'"
            ).fetchone()
        if not row or json.loads(row[0]) != mode:
            raise ValueError("database workspace mismatch")
    except (ValueError, TypeError, KeyError, OSError) as e:
        raise ValueError(
            "バックアップのチェックサム・manifest・DB整合性の検証に失敗しました"
        ) from e
    return path, manifest


def restore_backup(id, mode="real"):
    """Offline-only restoration. Keep a verified pre-restore backup, replace atomically."""
    mode = workspace(mode)
    with runtime_lock():
        source, manifest = verify_backup(id, mode)
        target = data_root() / f"{mode}.sqlite"
        previous = create_backup(mode) if target.exists() else None
        if target.exists():
            # The app is stopped under the same lock. Flush/remove leftover sidecars
            # so a previous WAL cannot be applied to a different restored DB.
            with closing(sqlite3.connect(target)) as db:
                result = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                if result[0] != 0:
                    raise ValueError("他のSQLite接続が残っています。全プロセスを停止してください")
        temporary = data_root() / f".restore-{uid()}.sqlite"
        try:
            shutil.copyfile(source, temporary)
            with temporary.open("r+b") as f:
                os.fsync(f.fileno())
            if integrity_check(temporary)["status"] != "ok":
                raise ValueError("復元用ファイルの整合性を確認できません")
            for suffix in ("-wal", "-shm"):
                Path(str(target) + suffix).unlink(missing_ok=True)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return {
            "status": "restored",
            "workspace": mode,
            "restored_backup": manifest["id"],
            "pre_restore_backup": previous["id"] if previous else None,
            "integrity": integrity_check(target),
        }


@router.get("/status")
def status(x_workspace: str = Header("real")):
    mode = workspace(x_workspace)
    with connect(mode) as db:
        cfg = job_settings(db)
        state = get(db, "ops_state", "main", {})
        jobs = recent_records(db, "jobs", 100)
        integrity = get(db, "maintenance", "integrity", {"status": "unchecked", "checked_at": None})
    return {
        "settings": cfg,
        "enabled": cfg["enabled"] if mode == "real" else False,
        "running": run_lock(mode).locked(),
        "next_run_at": state.get("next_run_at"),
        "scheduler": state,
        "jobs": jobs,
        "backups": backups(mode),
        "integrity": integrity,
    }


@router.get("/jobs")
def job_history(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    archived: bool = False,
    x_workspace: str = Header("real"),
):
    with connect(workspace(x_workspace)) as db:
        if archived:
            items = [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT data FROM job_archive ORDER BY archived_at DESC,id LIMIT ? OFFSET ?",
                    (limit, offset),
                )
            ]
            count = db.execute("SELECT count(*) FROM job_archive").fetchone()[0]
        else:
            items, count = recent_records(db, "jobs", limit, offset), record_count(db, "jobs")
    return {"items": items, "total": count, "limit": limit, "offset": offset, "archived": archived}


def refresh_integrity(mode="real", *, force=False, full=False):
    """Run outside HTTP status reads; retain the time and method of the last check."""
    with connect(mode) as db:
        existing = get(db, "maintenance", "integrity", {})
    checked = existing.get("checked_at")
    if (
        not force
        and checked
        and datetime.fromisoformat(checked) > datetime.now(timezone.utc) - timedelta(days=1)
    ):
        return existing
    result = integrity_check(data_root() / f"{mode}.sqlite", quick=not full)
    with connect(mode) as db:
        put(db, "maintenance", "integrity", result)
    return result


@router.post("/integrity")
def manual_integrity(x_workspace: str = Header("real")):
    return refresh_integrity(workspace(x_workspace), force=True, full=True)


@router.post("/settings")
def configure(item: JobSettings, x_workspace: str = Header("real")):
    mode = workspace(x_workspace)
    if mode == "demo" and item.enabled:
        raise HTTPException(400, "デモモードで定期取得は有効にできません")
    with connect(mode) as db:
        put(db, "settings", "jobs", item.model_dump())
        state = get(db, "ops_state", "main", {})
        state["next_run_at"] = now() if item.enabled else None
        put(db, "ops_state", "main", state)
    return item.model_dump()


@router.post("/run")
def manual_run(x_workspace: str = Header("real")):
    return run_jobs(workspace(x_workspace))


@router.post("/backup")
def backup(x_workspace: str = Header("real")):
    return create_backup(workspace(x_workspace))


async def scheduler_loop(stop):
    """Keep the worker alive through transient DB/config failures without data loss."""
    while not stop.is_set():
        try:
            # This is a cached daily quick check, independent of status GET calls.
            await asyncio.to_thread(refresh_integrity, "real")
            with connect("real") as db:
                cfg = job_settings(db)
                state = get(db, "ops_state", "main", {})
            due = state.get("next_run_at")
            if cfg["enabled"] and (
                not due or datetime.fromisoformat(due) <= datetime.now(timezone.utc)
            ):
                await asyncio.to_thread(run_jobs, "real", True)
        except HTTPException as error:
            if error.status_code != 409:
                _record_scheduler_failure(error)
        except Exception as error:
            _record_scheduler_failure(error)
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            pass


def _record_scheduler_failure(error):
    from .logging_config import report_exception

    error_id = report_exception(error, "scheduler_failed", workspace="real")
    try:
        with connect("real") as db:
            db.execute("BEGIN IMMEDIATE")
            current = get(db, "ops_state", "main", {})
            put(
                db,
                "ops_state",
                "main",
                {
                    **current,
                    "last_status": "failed",
                    "last_attempt_at": now(),
                    "error_type": type(error).__name__,
                    "error_id": error_id,
                    "consecutive_failures": current.get("consecutive_failures", 0) + 1,
                    "next_run_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
                },
            )
    except Exception as persistence_error:
        # If SQLite itself is unavailable, a safe file log is the recovery trail.
        report_exception(persistence_error, "scheduler_state_unavailable", workspace="real")


@asynccontextmanager
async def scheduler_lifespan(app):
    with runtime_lock():
        # A killed process can leave an unfinished status. Record interruption and
        # let the next due run retry idempotent import/reconciliation operations.
        with connect("real") as db:
            interrupted = db.execute(
                "SELECT data FROM records WHERE kind='jobs' AND json_extract(data,'$.status')='running'"
            ).fetchall()
            for row in interrupted:
                job = json.loads(row[0])
                job.update(status="interrupted", finished_at=now())
                put(db, "jobs", job["id"], job)
        stop = asyncio.Event()
        task = asyncio.create_task(scheduler_loop(stop))
        try:
            yield
        finally:
            stop.set()
            await task
