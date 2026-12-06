"""Read-only preflight: no fitting, holdout scoring or evaluation-budget use."""

import math
from collections import Counter
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel

from . import ml
from . import model_evaluation as policy
from .db import connect, get, now, settings
from .errors import DomainError
from .market import ts
from .services import confirmed_stock, workspace

router = APIRouter(prefix="/api/training", tags=["Training readiness"])


class ReadinessCheck(BaseModel):
    code: str
    label: str
    current: int
    required: int
    passed: bool
    progress: float


class CountEstimate(BaseModel):
    date: str
    days: int
    note: str


class CampaignStatus(BaseModel):
    used: int
    limit: int
    remaining: int
    shared_across_symbols: bool


class EvaluationWindow(BaseModel):
    start: str | None
    end: str | None
    minimum_span_sessions: int


class TrainingReadiness(BaseModel):
    symbol: str
    asof: str
    policy_version: str
    status: Literal["data_accumulating", "ready_for_training"]
    checks: list[ReadinessCheck]
    blockers: list[str]
    category_counts: dict[str, int]
    campaign: CampaignStatus
    evaluation_window: EvaluationWindow
    count_estimate: CountEstimate | None
    recent_30_calendar_days: int
    adoption_eta: None
    note: str


def readiness(db: Any, stock: dict, cutoff: str) -> dict:
    cfg = settings(db)
    rows = ml.dataset(db, stock, cutoff)
    fitting, calibration, test, development = ml.training_partition(rows)
    blocks = len(set(policy.block_ids(test, stock["market"])))
    folds = len(ml.diagnostic_partitions(development))
    minimum = max(policy.TRAIN_MINIMUM, cfg["minimum"])
    checks = []
    for code, label, count, required in (
        ("events", "来歴・全6期間の実績・品質を満たすイベント", len(rows), minimum),
        ("fitting", "パージ後の学習イベント", len(fitting), policy.FIT_MINIMUM),
        ("calibration", "パージ後の校正イベント", len(calibration), policy.CALIBRATION_MINIMUM),
        ("test", "評価側のイベント（成績は未評価）", len(test), policy.TEST_MINIMUM),
        ("blocks", "評価側の40営業日ブロック", blocks, policy.MIN_BLOCKS),
        ("diagnostics", "開発診断を計算可能な分割", folds, 3),
    ):
        checks.append(
            {
                "code": code,
                "label": label,
                "current": count,
                "required": required,
                "passed": count >= required,
                "progress": min(1.0, count / required),
            }
        )
    campaign = get(db, "evaluation_campaign", policy.POLICY_VERSION) or {}
    used = campaign.get("used", 0)
    limit = campaign.get("limit", policy.CAMPAIGN_LIMIT)
    checks.append(
        {
            "code": "budget",
            "label": "銘柄共通の未使用評価予算",
            "current": max(0, limit - used),
            "required": 1,
            "passed": used < limit,
            "progress": float(used < limit),
        }
    )
    blockers = []
    if test:
        boundary = min(ts(row["feature_at"]) for row in test)
        active_id = get(db, "active", stock["symbol"])
        active = get(db, "models", active_id) if active_id else None
        if active and ts(active["data_end"]) >= boundary:
            blockers.append("既存モデルの学習範囲と現在の評価期間が重複しています")
        try:
            ml.check_unused_evaluation(db, stock, test)
        except DomainError as error:
            blockers.append(error.message)
    blockers.extend(check["label"] for check in checks if not check["passed"])
    cutoff_time = ts(cutoff)
    recent = [
        row
        for row in rows
        if cutoff_time - timedelta(days=30) <= ts(row["label_available_at"]) <= cutoff_time
    ]
    observed_span = (
        (
            (
                max(ts(r["label_available_at"]) for r in recent)
                - min(ts(r["label_available_at"]) for r in recent)
            ).total_seconds()
            / 86400
        )
        if recent
        else 0
    )
    estimate = None
    deficit = max(0, minimum - len(rows))
    if deficit and len(recent) >= 10 and observed_span >= 14:
        days = math.ceil(deficit / (len(recent) / 30))
        estimate = {
            "date": (cutoff_time + timedelta(days=days)).date().isoformat(),
            "days": days,
            "note": "直近30暦日の実績確定イベント数が一定と仮定した件数だけの推定。ブロック・来歴・未使用期間・性能の条件は別で、採用予定日ではありません。",
        }
    return {
        "symbol": stock["symbol"],
        "asof": cutoff,
        "policy_version": policy.POLICY_VERSION,
        "status": "data_accumulating" if blockers else "ready_for_training",
        "checks": checks,
        "blockers": blockers,
        "category_counts": dict(Counter(r["category"] for r in rows)),
        "campaign": {
            "used": used,
            "limit": limit,
            "remaining": max(0, limit - used),
            "shared_across_symbols": True,
        },
        "evaluation_window": {
            "start": test[0]["feature_at"] if test else None,
            "end": test[-1]["feature_at"] if test else None,
            "minimum_span_sessions": (policy.MIN_BLOCKS - 1) * policy.BLOCK_SESSIONS,
        },
        "count_estimate": estimate,
        "recent_30_calendar_days": len(recent),
        "adoption_eta": None,
        "note": "データ条件の事前確認です。学習・予測精度の評価は行わず、評価予算も消費しません。採用到達日は、将来の事例・評価窓・未使用期間・性能に依存するため算出しません。",
    }


@router.get("/readiness/{symbol}", response_model=TrainingReadiness)
def training_readiness(symbol: str, x_workspace: str = Header("real")) -> dict:
    with connect(workspace(x_workspace)) as db:
        return readiness(db, confirmed_stock(db, symbol), now())
