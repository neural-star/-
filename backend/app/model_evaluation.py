"""Conservative, local-only model selection protocol.

Calendar blocks preserve overlapping event losses within a block. Weak dependence
between blocks is an assumption, not a guaranteed property of financial returns.
The finite prospective campaign controls repeated comparisons only approximately
under that assumption; it does not erase legacy selection or prove market value.
"""

from collections import defaultdict
from functools import lru_cache

import exchange_calendars as xc
import numpy as np
import pandas as pd

from .db import all_records, get, put
from .errors import DomainError
from .market import ts

POLICY_VERSION = "purged-block-v2"
TRAIN_MINIMUM = 200
FIT_MINIMUM = 80
CALIBRATION_MINIMUM = 30
TEST_MINIMUM = 40
BLOCK_SESSIONS = 40
MIN_BLOCKS = 20
BOOTSTRAP_REPEATS = 20_000
BOOTSTRAP_SEED = 20261110
CAMPAIGN_LIMIT = 10
CAMPAIGN_ALPHA = 0.05
ATTEMPT_ALPHA = CAMPAIGN_ALPHA / CAMPAIGN_LIMIT


@lru_cache(maxsize=16)
def _sessions(market: str, first_year: int, last_year: int):
    return xc.get_calendar(market, start=f"{first_year}-01-01", end=f"{last_year}-12-31").sessions


def block_ids(rows: list[dict], market: str) -> list[int]:
    """Consecutive, fixed-length trading-session blocks, including empty days."""
    if not rows:
        return []
    dates = [ts(row["feature_at"]).tz_localize(None).normalize() for row in rows]
    sessions = _sessions(market, min(d.year for d in dates) - 1, max(d.year for d in dates) + 1)
    offsets = np.asarray(sessions.searchsorted(pd.DatetimeIndex(dates)), dtype=int)
    # The origin is recorded by the caller through its complete evaluation IDs.
    return ((offsets - offsets.min()) // BLOCK_SESSIONS).tolist()


def grouped_means(values, groups: list[int]) -> np.ndarray:
    buckets = defaultdict(list)
    for group, value in zip(groups, values, strict=True):
        buckets[group].append(value)
    return np.asarray([np.mean(buckets[g], axis=0) for g in sorted(buckets)])


def bootstrap_mean_interval(
    values, *, alpha=0.05, repeats=BOOTSTRAP_REPEATS, seed=BOOTSTRAP_SEED, two_sided=False
):
    """Resample whole calendar-block means, in bounded memory.

    Returns an approximate interval, never a claim of exact financial coverage.
    Refuse to estimate a tail with fewer than 50 expected Monte Carlo draws.
    """
    values = np.asarray(values, dtype=float)
    tail = alpha / 2 if two_sided else alpha
    if len(values) < 2 or not np.all(np.isfinite(values)) or repeats * tail < 50:
        raise DomainError("不確実性を評価するブロック数・再標本化の裾解像度が不足しています")
    rng = np.random.default_rng(seed)
    means = np.empty(repeats)
    for offset in range(0, repeats, 500):
        count = min(500, repeats - offset)
        indexes = rng.integers(0, len(values), (count, len(values)))
        means[offset : offset + count] = values[indexes].mean(axis=1)
    return {
        "mean": float(values.mean()),
        "lower_bound": float(np.quantile(means, tail, method="lower")),
        "upper_bound": float(np.quantile(means, 1 - tail, method="higher")),
        "alpha": alpha,
        "repeats": repeats,
        "seed": seed,
        "blocks": len(values),
        "method": "固定40取引営業日ブロック平均の再標本化（弱いブロック間依存を仮定）",
    }


def horizon_scale(y) -> np.ndarray:
    """All scale information is from development fitting outcomes only."""
    y = np.asarray(y, dtype=float)
    return np.maximum(np.mean(np.abs(y - y.mean(axis=0)), axis=0), 1e-6)


def normalized_loss(y, predicted, scale) -> np.ndarray:
    return np.mean(np.abs(np.asarray(y) - np.asarray(predicted)) / scale, axis=1)


def reserve_attempt(db, model_id: str, symbol: str, at: str) -> dict | None:
    """Must be called under the caller's write transaction, before holdout scoring.

    The caller commits the reservation before computation, so a failed or killed
    process cannot re-use its inspection budget. There is no automatic reset API.
    """
    campaign = get(db, "evaluation_campaign", POLICY_VERSION)
    if campaign is None:
        campaign = {
            "id": POLICY_VERSION,
            "created_at": at,
            "limit": CAMPAIGN_LIMIT,
            "family_alpha": CAMPAIGN_ALPHA,
            "attempt_alpha": ATTEMPT_ALPHA,
            "used": 0,
            "legacy_model_count": len(all_records(db, "models")),
            "note": "旧版の選択リスクは未補正。上限到達後は参考診断のみ。自動リセットしません。",
        }
    if campaign["used"] >= campaign["limit"]:
        return None
    campaign["used"] += 1
    put(db, "evaluation_campaign", POLICY_VERSION, campaign)
    attempt = {
        "model_id": model_id,
        "symbol": symbol,
        "at": at,
        "number": campaign["used"],
        "limit": campaign["limit"],
        "alpha": campaign["attempt_alpha"],
        "family_alpha": campaign["family_alpha"],
        "status": "reserved",
        "policy_version": POLICY_VERSION,
    }
    put(db, "evaluation_attempts", model_id, attempt)
    return attempt


def gate(
    y,
    candidate,
    baselines: dict,
    scale,
    groups: list[int],
    diagnostics: dict,
    improvement: float,
    attempt: dict,
) -> dict:
    """Intersection of predeclared comparisons; never select a favorable horizon."""
    reasons = []
    comparisons = {}
    y, candidate = np.asarray(y), np.asarray(candidate)
    if not np.all(np.isfinite(candidate)):
        return {
            "status": "rejected",
            "reasons": ["予測に有限でない値が含まれます"],
            "comparisons": {},
        }
    block_count = len(set(groups))
    if block_count < MIN_BLOCKS:
        return {
            "status": "insufficient_evidence",
            "reasons": [f"独立性を検討する時系列ブロック不足: {block_count}/{MIN_BLOCKS}"],
            "comparisons": {},
            "block_count": block_count,
        }
    folds = diagnostics["folds"]
    wins = sum(f["normalized_candidate"] < f["normalized_past_mean"] for f in folds)
    if len(folds) != 3 or wins < 2:
        reasons.append("3診断分割のうち2分割以上で過去平均に勝つ条件を満たしません")
    if any(f["normalized_candidate"] > 1.1 * f["normalized_past_mean"] for f in folds):
        reasons.append("開発診断に10%を超える悪化があります")
    candidate_mae = np.mean(np.abs(y - candidate), axis=0)
    loss = normalized_loss(y, candidate, scale)
    for name, predictions in baselines.items():
        baseline_loss = normalized_loss(y, predictions, scale)
        differences = (1 - improvement) * baseline_loss - loss
        comparison = bootstrap_mean_interval(
            grouped_means(differences, groups), alpha=attempt["alpha"]
        )
        comparison["passed"] = comparison["lower_bound"] > 0
        baseline_mae = np.mean(np.abs(y - predictions), axis=0)
        comparison["horizon_guard"] = (candidate_mae <= 1.1 * baseline_mae).tolist()
        comparisons[name] = comparison
        if not comparison["passed"]:
            reasons.append(f"{name}: 必要な改善幅の片側下限が正になりません")
        if not all(comparison["horizon_guard"]):
            reasons.append(f"{name}: 期間別の10%悪化制限を満たしません")
    return {
        "status": "rejected" if reasons else "eligible",
        "reasons": reasons,
        "comparisons": comparisons,
        "block_count": block_count,
        "diagnostic_wins": wins,
        "campaign": attempt,
        "assumptions": "ブロック間の弱い依存を仮定した近似評価。実市場の誤採用率・将来性能は未検証。",
    }


def calibration_radius(errors, nominal=0.9):
    errors = np.asarray(errors, dtype=float)
    count = len(errors)
    rank = int(np.ceil((count + 1) * nominal))
    if count < CALIBRATION_MINIMUM or rank > count or not np.all(np.isfinite(errors)):
        return None
    return np.sort(errors, axis=0)[rank - 1]
