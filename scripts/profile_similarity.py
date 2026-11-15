"""Isolated, reproducible full-corpus similarity timing and warm-call profile.

No app DBs, external models or providers are used. Reference source is extracted
read-only with git archive; dependencies and fixture seed are shared.
"""

from __future__ import annotations

import argparse
import cProfile
import io
import json
import os
import platform
import pstats
import random
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def worker(root: Path, count: int, repeats: int) -> dict:
    sys.path.insert(0, str(root))
    from backend.app import ml
    from backend.app.db import connect, put

    generator = random.Random(20261115)
    vocabulary = ["半導体", "需要", "市場", "成長", "technology", "earnings", "factory", "exports"]
    start = datetime(2020, 1, 1, tzinfo=timezone.utc)
    with connect() as db:
        for index in range(count):
            stamp = (start + timedelta(minutes=index)).isoformat()
            item = {
                "id": str(index),
                "article_id": str(index),
                "title": f"合成ニュース {index} 半導体市場",
                "body": " ".join(generator.choices(vocabulary, k=150))[:820],
                "source": "合成性能試験",
                "published_at": stamp,
                "observed_at": stamp,
                "feature_at": stamp,
                "created_at": stamp,
                "category": "半導体・AI",
                "symbols": ["TEST"],
            }
            put(db, "news", item["id"], item)
            put(
                db,
                "classification_annotations",
                "annotation-" + str(index),
                {
                    "id": "annotation-" + str(index),
                    "news_id": str(index),
                    "annotated_at": stamp,
                    "classifier_version": "rules-v2",
                    "origin": "auto",
                    "category": "半導体・AI",
                    "sentiment": "unknown",
                    "symbols": ["TEST"],
                    "symbol_evidence": [],
                },
            )
        query = item

    cutoff = datetime(2026, 11, 15, tzinfo=timezone.utc)

    def run(offset=0):
        with connect() as db:
            return ml.similar(db, query, (cutoff + timedelta(seconds=offset)).isoformat())

    began = time.perf_counter()
    first = run()
    cold = time.perf_counter() - began
    samples = []
    for index in range(repeats):
        began = time.perf_counter()
        result = run(index + 1)
        samples.append(time.perf_counter() - began)
        if result != first:
            raise AssertionError("warm result changed")
    statements = []
    with connect() as db:
        db.set_trace_callback(statements.append)
        profile = cProfile.Profile()
        profile.enable()
        result = ml.similar(db, query, (cutoff + timedelta(seconds=repeats + 2)).isoformat())
        profile.disable()
    stream = io.StringIO()
    pstats.Stats(profile, stream=stream).strip_dirs().sort_stats("cumulative").print_stats(18)
    return {
        "articles": count,
        "seed": 20261115,
        "body_max_chars": 820,
        "annotations_per_article": 1,
        "prices": 0,
        "cold_seconds": cold,
        "warm_median_seconds": statistics.median(samples),
        "warm_samples_seconds": samples,
        "warm_sql_statement_count": len(statements),
        "warm_profile": stream.getvalue(),
        "top_ids": [row["id"] for row in result["items"]],
        "top_scores": [row["similarity"] for row in result["items"]],
    }


def snapshot(root: Path, count: int, repeats: int) -> dict:
    with tempfile.TemporaryDirectory(prefix="ni-similarity-data-") as directory:
        env = {**os.environ, "NI_DATA_DIR": directory}
        for key in ["NI_EMBEDDING_MODEL", "GROQ_API_KEY", "ALPHAVANTAGE_API_KEY", "PYTHONPATH"]:
            env.pop(key, None)
        result = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "--worker-root",
                str(root),
                "--counts",
                str(count),
                "--repeats",
                str(repeats),
            ],
            cwd=root,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        return json.loads(result.stdout)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--counts", nargs="+", type=int, default=[2000, 8000])
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--ref")
    parser.add_argument("--worker-root", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--output", default="artifacts/similarity-profile.json")
    args = parser.parse_args()
    if args.worker_root:
        print(json.dumps(worker(args.worker_root, args.counts[0], args.repeats)))
        return
    if min(args.counts) < 2 or args.repeats < 1:
        parser.error("counts>=2/repeats>=1 required")
    result = {
        "kind": "synthetic_similarity_profile",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cpus": os.cpu_count(),
        },
        "method": "Identical seeded corpus with one saved annotation per article; cold call, warm calls advancing asof by one second, separate warm cProfile/SQL trace. Dependencies shared; no market data or semantic model.",
        "current": [snapshot(ROOT, count, args.repeats) for count in args.counts],
    }
    if args.ref:
        with tempfile.TemporaryDirectory(prefix="ni-similarity-ref-") as directory:
            archive = Path(directory) / "source.tar"
            with archive.open("wb") as stream:
                subprocess.run(
                    ["git", "archive", "--format=tar", args.ref],
                    cwd=ROOT,
                    stdout=stream,
                    check=True,
                )
            source = Path(directory) / "source"
            source.mkdir()
            with tarfile.open(archive) as stream:
                stream.extractall(source, filter="data")
            result["reference_revision"] = args.ref
            result["reference"] = [snapshot(source, count, args.repeats) for count in args.counts]
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "output": str(target),
                "current": [
                    {
                        key: item[key]
                        for key in [
                            "articles",
                            "cold_seconds",
                            "warm_median_seconds",
                            "warm_sql_statement_count",
                        ]
                    }
                    for item in result["current"]
                ],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
