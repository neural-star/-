"""Versioned, deterministic news annotations; no network or learned confidence.

Original article versions and predictions are never rewritten. An annotation is a
separate observation, and consumers can resolve it as of a particular instant.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .db import all_records, now, put, uid
from .errors import DomainError

CLASSIFIER_VERSION = "rules-v2"
LEGACY_VERSION = "rules-v1"
CATEGORIES = {
    "金融政策": [
        "金利",
        "日銀",
        "利上げ",
        "利下げ",
        "金融政策",
        "federal",
        "Fed",
        "interest rate",
        "inflation",
        "central bank",
    ],
    "半導体・AI": [
        "半導体",
        "人工知能",
        "AI",
        "chip",
        "chips",
        "semiconductor",
        "semiconductors",
        "artificial intelligence",
    ],
    "企業決算": ["決算", "利益", "増益", "減益", "earnings", "profit", "profits"],
    "エネルギー": ["原油", "石油", "oil", "energy"],
    "地政学": ["戦争", "紛争", "軍事", "war", "conflict", "military"],
    "M&A": ["買収", "合併", "acquisition", "merger"],
    "規制・法律": ["規制", "関税", "tariff", "tariffs", "regulation"],
}
LEGACY_CATEGORIES = {
    "金融政策": ["金利", "日銀", "利上げ", "利下げ", "federal", "interest rate"],
    "半導体・AI": ["半導体", "ai", "chip", "semiconductor"],
    "企業決算": ["決算", "利益", "earnings", "profit"],
    "エネルギー": ["原油", "石油", "oil", "energy"],
    "地政学": ["戦争", "軍", "war", "conflict"],
    "M&A": ["買収", "合併", "acquisition", "merger"],
    "規制・法律": ["規制", "関税", "tariff", "regulation"],
}
POSITIVE = ["利益拡大", "増益", "好調", "成長", "受注増加", "profit rises", "growth", "surge"]
NEGATIVE = ["利益減少", "減益", "不調", "減速", "受注低下", "loss", "decline", "slump"]


def content(news: dict[str, Any]) -> str:
    return str(news.get("title", "")) + "\n" + str(news.get("body", ""))


def matches_phrase(text: str, phrase: str, *, case_sensitive: bool = False) -> bool:
    """Latin tokens must have boundaries; Japanese dictionary phrases may concatenate.

    NFKC handles full-width Latin input. Whitespace/hyphen variations are accepted
    between English words. Latin letters, including accented letters, cannot be
    the boundary of an English keyword; adjacent Japanese is permitted.
    """
    text = unicodedata.normalize("NFKC", text)
    phrase = unicodedata.normalize("NFKC", phrase)
    if not re.search(r"[A-Za-z]", phrase):
        return phrase in text
    pattern = r"[\s\-]+".join(re.escape(part) for part in phrase.split())
    flags = 0 if case_sensitive else re.IGNORECASE
    for match in re.finditer(pattern, text, flags):
        neighbors = []
        if match.start():
            neighbors.append(text[match.start() - 1])
        if match.end() < len(text):
            neighbors.append(text[match.end()])
        if any(c.isdigit() or c == "_" or "LATIN" in unicodedata.name(c, "") for c in neighbors):
            continue
        return True
    return False


def classify(news: dict[str, Any], version: str = CLASSIFIER_VERSION) -> str:
    text = content(news)
    if version == LEGACY_VERSION:
        scores = {
            category: sum(word in text.lower() for word in words)
            for category, words in LEGACY_CATEGORIES.items()
        }
    else:
        scores = {
            category: sum(matches_phrase(text, word, case_sensitive=word == "AI") for word in words)
            for category, words in CATEGORIES.items()
        }
    # Dictionary order is the documented, deterministic tie breaker.
    return max(scores, key=lambda key: scores[key]) if max(scores.values()) else "その他"


def sentiment(news: dict[str, Any], version: str = CLASSIFIER_VERSION) -> str:
    text = content(news)

    def score(words: list[str]) -> int:
        if version == LEGACY_VERSION:
            return sum(word in text.lower() for word in words)
        return sum(matches_phrase(text, word) for word in words)

    positive, negative = score(POSITIVE), score(NEGATIVE)
    return "positive" if positive > negative else "negative" if negative > positive else "unknown"


def _confirmed(stock: dict[str, Any]) -> bool:
    if stock.get("status") != "confirmed":
        return False
    expiry = stock.get("verification_expires_at")
    if expiry:
        try:
            if datetime.fromisoformat(expiry.replace("Z", "+00:00")) <= datetime.now(timezone.utc):
                return False
        except (ValueError, TypeError):
            return False
    return True


def related_evidence(
    news: dict[str, Any], stocks: list[dict[str, Any]], version: str = CLASSIFIER_VERSION
) -> list[dict[str, str]]:
    text = content(news)
    results = []
    for stock in stocks:
        if not _confirmed(stock):
            continue
        symbol, name = stock["symbol"], stock.get("name", "")
        reason = None
        if symbol in news.get("symbols", []):
            reason = "explicit"
        elif version == LEGACY_VERSION:
            if re.search(
                r"(?<![a-z0-9])" + re.escape(symbol.lower()) + r"(?![a-z0-9])", text.lower()
            ) or (name and name.lower() in text.lower()):
                reason = "legacy_match"
        else:
            # One/two-letter tickers are common words; require explicit ticker syntax.
            ticker_forms = ["$" + symbol, str(stock.get("market", "")) + ":" + symbol]
            if len(symbol) > 2 or symbol.isdigit():
                ticker_forms.append(symbol)
            if any(matches_phrase(text, form, case_sensitive=True) for form in ticker_forms):
                reason = "ticker"
            elif name and matches_phrase(
                text, name, case_sensitive=len(name) <= 3 and name.isascii()
            ):
                reason = "company_name"
        if reason:
            results.append({"symbol": symbol, "reason": reason})
    return results


def related(
    news: dict[str, Any], stocks: list[dict[str, Any]], version: str = CLASSIFIER_VERSION
) -> list[str]:
    return [item["symbol"] for item in related_evidence(news, stocks, version)]


def _instant(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def resolve_annotation(db: Any, news: dict[str, Any], asof: str | None = None) -> dict[str, Any]:
    """Resolve only available annotations; old article payloads remain immutable."""
    candidates = db.execute(
        "SELECT data FROM records WHERE kind='classification_annotations' AND json_extract(data,'$.news_id')=? ORDER BY rowid DESC",
        (news["id"],),
    )
    has_annotations = False
    for row in candidates:
        has_annotations = True
        annotation = json.loads(row[0])
        if asof is None or _instant(annotation["annotated_at"]) <= _instant(asof):
            return annotation
    return _fallback_annotation(news, retrospective=has_annotations and asof is not None)


def _fallback_annotation(news: dict[str, Any], *, retrospective: bool) -> dict[str, Any]:
    if retrospective:
        # A category manually supplied today is not evidence it was known at a
        # backdated article feature time. Apply the frozen deterministic rules
        # to the article text instead of leaking that later manual annotation.
        return {
            "id": None,
            "news_id": news["id"],
            "classifier_version": CLASSIFIER_VERSION,
            "annotated_at": None,
            "origin": "rules_retrospective",
            "category": classify(news),
            "sentiment": sentiment(news),
            "symbols": news.get("symbols", []),
            "symbol_evidence": [],
        }
    category = news.get("category")
    return {
        "id": None,
        "news_id": news["id"],
        "classifier_version": LEGACY_VERSION,
        "annotated_at": news.get("observed_at") or news.get("created_at"),
        "origin": "legacy_unverified",
        "category": category
        if category and category != "未分類"
        else classify(news, LEGACY_VERSION),
        "sentiment": sentiment(news, LEGACY_VERSION),
        "symbols": news.get("symbols", []),
        "symbol_evidence": [],
    }


def retrospective_annotation(news: dict[str, Any]) -> dict[str, Any]:
    """Frozen rules from article text when no evidenced annotation was available."""
    return _fallback_annotation(news, retrospective=True)


@dataclass(frozen=True)
class AnnotationSnapshot:
    annotations: dict[str, dict[str, Any]]
    valid_until: datetime | None


def resolve_annotations(db: Any, news_items: list[dict[str, Any]], asof: str) -> AnnotationSnapshot:
    """Resolve a corpus in one indexed query, retaining exact timestamp semantics.

    json_each avoids SQLite's variable-count limit. Future annotations are not
    selected; their earliest timestamp bounds reuse for forward-moving queries.
    Fallback behavior is exactly the single-article resolver's legacy policy.
    """
    news_by_id = {item["id"]: item for item in news_items}
    if not news_by_id:
        return AnnotationSnapshot({}, None)
    cutoff = _instant(asof)
    resolved: dict[str, dict[str, Any]] = {}
    annotated: set[str] = set()
    valid_until = None
    rows = db.execute(
        """SELECT data FROM records WHERE kind='classification_annotations'
           AND json_extract(data,'$.news_id') IN (SELECT value FROM json_each(?))
           ORDER BY rowid DESC""",
        (json.dumps(list(news_by_id)),),
    )
    for row in rows:
        annotation = json.loads(row[0])
        news_id = annotation["news_id"]
        annotated.add(news_id)
        available = _instant(annotation["annotated_at"])
        if available <= cutoff:
            resolved.setdefault(news_id, annotation)
        elif valid_until is None or available < valid_until:
            valid_until = available
    for news_id, news in news_by_id.items():
        if news_id not in resolved:
            resolved[news_id] = _fallback_annotation(news, retrospective=news_id in annotated)
    return AnnotationSnapshot(resolved, valid_until)


def annotate_news(db: Any, news: dict[str, Any], origin: str = "manual") -> dict[str, Any]:
    """Append a rule/manual annotation. Explicit imported categories take precedence."""
    if origin not in {"manual", "auto", "reclassification"}:
        raise DomainError("分類の由来が不正です")
    explicit = origin == "manual" and news.get("category") not in (None, "", "未分類")
    evidence = related_evidence(news, all_records(db, "stocks"))
    annotation = {
        "news_id": news["id"],
        "classifier_version": CLASSIFIER_VERSION,
        "origin": origin,
        "category": news["category"] if explicit else classify(news),
        "category_source": "manual" if explicit else "rules",
        "sentiment": sentiment(news),
        "symbols": sorted(set(news.get("symbols", [])) | {item["symbol"] for item in evidence}),
        "symbol_evidence": evidence,
    }
    latest = resolve_annotation(db, news)
    if latest.get("id") and all(latest.get(key) == value for key, value in annotation.items()):
        return latest
    annotation.update(id=uid(), annotated_at=now())
    put(db, "classification_annotations", annotation["id"], annotation)
    return annotation
