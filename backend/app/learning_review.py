"""Explicit local review queue; machine eligibility never substitutes for quality review.

Scanning is opt-in per button press, makes no external request, and cannot add
training rows. Approval rechecks current evidence under a transaction and requires
an explicit human quality attestation. Existing learning snapshots stay intact.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, Field

from . import ml
from .classification import resolve_annotation
from .db import all_records, connect, get, now, put, uid
from .errors import DomainError
from .market import HORIZONS, actuals, ts
from .services import confirmed_stock, required, workspace

router = APIRouter(prefix="/api/learning-review", tags=["Learning review"])
HUMAN_CHECKS = [
    "記事の出典・本文・カテゴリー・関連銘柄が妥当であること",
    "価格の調整方針・企業行動・銘柄とベンチマークの対応が妥当であること",
    "履歴の入手時刻を申告した場合は、その証拠を実際に確認したこと",
]


class ReviewCheck(BaseModel):
    code: str
    label: str
    passed: bool


class ReviewCounts(BaseModel):
    ready: int
    blocked: int
    approved: int
    excluded: int


class ReviewItem(BaseModel):
    id: str
    news_id: str
    symbol: str
    title: str
    category: str
    status: Literal["ready", "blocked", "approved", "excluded"]
    checked_at: str
    checks: list[ReviewCheck]
    human_checks: list[str]
    block_reasons: list[str]
    provenance_status: str | None = None
    feature_at: str | None = None
    outcomes_complete_count: int
    decision_at: str | None = None
    note: str | None = None
    quality: float | None = None
    quality_source: Literal["human_attested"] | None = None
    approval_source: Literal["existing_learning_record"] | None = None


class ReviewPage(BaseModel):
    items: list[ReviewItem]
    total: int
    limit: int
    offset: int
    counts: ReviewCounts
    note: str


class ScanResult(BaseModel):
    processed_news: int
    evaluated_pairs: int
    counts: ReviewCounts
    next_offset: int
    has_more: bool
    note: str


class ScanIn(BaseModel):
    limit: int = Field(default=100, ge=1, le=500)
    offset: int = Field(default=0, ge=0)
    symbol: str = Field(default="", max_length=30)


class DecisionIn(BaseModel):
    decision: Literal["approve", "exclude", "reset"]
    quality: float | None = Field(default=None, ge=0.8, le=1)
    attest: bool = False
    note: str = Field(default="", max_length=500)


def evaluate(db: Any, news: dict[str, Any], stock: dict[str, Any], stamp: str) -> dict[str, Any]:
    """Return objective checks and a fresh snapshot; never assign a quality score."""
    checks: list[dict[str, Any]] = []

    def check(code: str, label: str, passed: bool) -> None:
        checks.append({"code": code, "label": label, "passed": bool(passed)})

    feature = ml.feature_time(news)
    provenance = news.get("provenance_status")
    is_demo = get(db, "meta", "workspace") == "demo"
    provenance_ok = provenance in {"observed", "user_attested"} or (
        is_demo and provenance == "synthetic"
    )
    if provenance == "user_attested":
        provenance_ok = bool(news.get("provenance_source", "").strip())
    check("provenance", "記事の入手来歴が記録されている（申告の真偽は人が確認）", provenance_ok)
    try:
        confirmed = (
            stock.get("status") == "confirmed"
            and bool(stock.get("verification_source", "").strip())
            and stock.get("verified_at") is not None
            and ts(stock["verified_at"]) <= ts(stamp)
            and (
                not stock.get("verification_expires_at")
                or ts(stock["verification_expires_at"]) > ts(stamp)
            )
        )
    except (ValueError, TypeError):
        confirmed = False
    check("sbi_confirmed", "銘柄のSBI取扱確認と確認元・日時が現在も有効", bool(confirmed))

    latest = db.execute(
        "SELECT news_id FROM news_latest WHERE article_id=?",
        (news.get("article_id") or news["id"],),
    ).fetchone()
    check("latest_revision", "この記事の現在の版である", latest is None or latest[0] == news["id"])
    event = None
    first_close = None
    try:
        event = actuals(db, stock, news, stamp)
        first_close = ts(event["schedule"]["target_closes"]["1"])
        complete = [
            item
            for item in event["outcomes"]
            if item["status"] == "確定"
            and item.get("available_at")
            and ts(item["available_at"]) <= ts(stamp)
        ]
        all_complete = len(complete) == len(HORIZONS) and {
            item["horizon"] for item in complete
        } == set(HORIZONS)
    except (ValueError, KeyError, TypeError):
        all_complete, complete = False, []
    # Share the exact pre-response annotation rule with training. Valid frozen
    # approvals retain their historical classification instead of being relabeled.
    existing_learning = get(db, "learning", news["id"] + ":" + stock["symbol"], {})
    if feature is not None and first_close is not None:
        annotation, feature = ml.learning_annotation(
            db,
            news,
            feature,
            first_close,
            stamp,
            snapshot=existing_learning.get("classification_snapshot"),
        )
    else:
        annotation = resolve_annotation(db, news, asof=feature.isoformat() if feature else stamp)
    if annotation.get("origin") == "rules_retrospective":
        annotation = {
            **annotation,
            "symbols": sorted(set(news.get("symbols", [])) | set(ml.related(news, [stock]))),
        }
    check(
        "related_symbol",
        "入手時点の分類・記事に対象銘柄の関連付けがある",
        stock["symbol"] in annotation.get("symbols", []),
    )
    early = (
        feature is not None
        and first_close is not None
        and feature < first_close
        and feature <= ts(stamp)
    )
    check(
        "feature_before_response", "本文・採用する分類の利用可能時刻が反応初日の終値より前", early
    )
    check("all_horizons_complete", "全6期間の調整済み銘柄・ベンチマーク実績が確定", all_complete)
    ready = all(item["passed"] for item in checks)
    return {
        "id": news["id"] + ":" + stock["symbol"],
        "news_id": news["id"],
        "symbol": stock["symbol"],
        "title": news["title"],
        "category": annotation["category"],
        "status": "ready" if ready else "blocked",
        "checked_at": stamp,
        "checks": checks,
        "human_checks": HUMAN_CHECKS,
        "block_reasons": [item["label"] for item in checks if not item["passed"]],
        "provenance_status": provenance,
        "feature_at": feature.isoformat() if feature else None,
        "outcomes_complete_count": len(complete),
        "snapshot": event,
        "classification": annotation,
    }


def public(candidate: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value for key, value in candidate.items() if key not in {"snapshot", "classification"}
    }


def counts(db: Any) -> dict[str, int]:
    values = {"ready": 0, "blocked": 0, "approved": 0, "excluded": 0}
    for row in db.execute(
        "SELECT json_extract(data,'$.status'),count(*) FROM records WHERE kind='learning_review' GROUP BY 1"
    ):
        if row[0] in values:
            values[row[0]] = row[1]
    return values


@router.get("", response_model=ReviewPage, response_model_exclude_none=True)
def review_page(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    status: Literal["ready", "blocked", "approved", "excluded", ""] = "",
    symbol: str = Query("", max_length=30),
    x_workspace: str = Header("real"),
):
    with connect(workspace(x_workspace)) as db:
        clauses = []
        args = []
        if status:
            clauses.append("json_extract(data,'$.status')=?")
            args.append(status)
        if symbol:
            clauses.append("json_extract(data,'$.symbol')=?")
            args.append(symbol)
        clause = " AND " + " AND ".join(clauses) if clauses else ""
        total = db.execute(
            "SELECT count(*) FROM records WHERE kind='learning_review'" + clause, args
        ).fetchone()[0]
        rows = db.execute(
            "SELECT data FROM records WHERE kind='learning_review'"
            + clause
            + " ORDER BY rowid DESC LIMIT ? OFFSET ?",
            (*args, limit, offset),
        )
        return {
            "items": [public(json.loads(row[0])) for row in rows],
            "total": total,
            "limit": limit,
            "offset": offset,
            "counts": counts(db),
            "note": "表示は最終スキャン時点の機械確認です。品質スコアや学習登録ではありません。登録時に再検証します。",
        }


@router.post("/scan", response_model=ScanResult, response_model_exclude_none=True)
def scan(item: ScanIn, x_workspace: str = Header("real")):
    with connect(workspace(x_workspace)) as db:
        stamp = now()
        stocks = all_records(db, "stocks")
        if item.symbol:
            stocks = [required(db, "stocks", item.symbol)]
        # Only current article revisions are scanned. Old snapshots remain available
        # for audit, but newer revisions are not silently merged into approved rows.
        rows = db.execute(
            "SELECT r.data FROM news_latest n JOIN records r ON r.kind='news' AND r.id=n.news_id JOIN news_index i ON i.id=n.news_id ORDER BY i.ordinal LIMIT ? OFFSET ?",
            (item.limit + 1, item.offset),
        ).fetchall()
        news_items = [json.loads(row[0]) for row in rows[: item.limit]]
        evaluated = 0
        for news in news_items:
            annotation = resolve_annotation(db, news)
            selected = (
                set(annotation.get("symbols", []))
                | set(news.get("symbols", []))
                | set(ml.related(news, stocks))
            )
            for stock in stocks:
                if stock["symbol"] not in selected:
                    continue
                id = news["id"] + ":" + stock["symbol"]
                previous = get(db, "learning_review", id, {})
                if previous.get("status") in {"excluded", "approved"}:
                    continue
                candidate = evaluate(db, news, stock, stamp)
                if get(db, "learning", id):
                    candidate["status"] = "approved"
                    candidate["approval_source"] = "existing_learning_record"
                put(db, "learning_review", id, public(candidate))
                evaluated += 1
        return {
            "processed_news": len(news_items),
            "evaluated_pairs": evaluated,
            "counts": counts(db),
            "next_offset": item.offset + len(news_items),
            "has_more": len(rows) > item.limit,
            "note": "明示操作によるローカル抽出です。機械条件を満たしても人の品質確認まで学習に登録しません。",
        }


@router.post("/{id}/decision", response_model=ReviewItem, response_model_exclude_none=True)
def decide(id: str, item: DecisionIn, x_workspace: str = Header("real")):
    with connect(workspace(x_workspace)) as db:
        db.execute("BEGIN IMMEDIATE")
        old = required(db, "learning_review", id)
        if get(db, "learning", id):
            raise DomainError("既存の学習登録はこのキューから変更・上書きしません。")
        stamp = now()
        if item.decision == "exclude":
            updated = {**old, "status": "excluded", "decision_at": stamp, "note": item.note}
        else:
            news = required(db, "news", old["news_id"])
            stock = required(db, "stocks", old["symbol"])
            candidate = evaluate(db, news, stock, stamp)
            if item.decision == "reset":
                updated = public(candidate)
            else:
                if old.get("status") == "excluded":
                    raise DomainError("除外した候補は、再確認へ戻してから登録してください。")
                if not item.attest or item.quality is None:
                    raise DomainError(
                        "記事・価格・来歴の品質確認に同意し、品質スコアを明示してください。"
                    )
                if candidate["status"] != "ready":
                    raise DomainError(
                        "機械確認条件が現在は揃っていません。再スキャンして不足条件を確認してください。"
                    )
                confirmed_stock(db, old["symbol"])
                put(
                    db,
                    "learning",
                    id,
                    {
                        "id": id,
                        "news_id": old["news_id"],
                        "symbol": old["symbol"],
                        "quality": item.quality,
                        "prediction_id": None,
                        "approved_at": stamp,
                        "outcome_snapshot": candidate["snapshot"],
                        "stock_signature": ml.stock_signature(stock),
                        "classification_snapshot": candidate["classification"],
                        "review_source": "explicit_human_review",
                        "review_note": item.note,
                    },
                )
                updated = {
                    **public(candidate),
                    "status": "approved",
                    "decision_at": stamp,
                    "quality": item.quality,
                    "quality_source": "human_attested",
                    "note": item.note,
                }
        put(db, "learning_review", id, updated)
        put(
            db,
            "learning_review_audit",
            uid(),
            {
                "candidate_id": id,
                "decision": item.decision,
                "at": stamp,
                "previous_status": old.get("status"),
                "status": updated["status"],
                "note": item.note,
                "quality": item.quality if item.decision == "approve" else None,
            },
        )
        return public(updated)
