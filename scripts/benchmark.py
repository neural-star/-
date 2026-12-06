"""Reproducible isolated synthetic before/after measurements, never real DBs.

Usage: uv run --locked --no-sync python scripts/benchmark.py --ref fbfbfec
The reference is extracted into a temporary directory; no branches are changed.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import sqlite3
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def measure_worker(root: Path, count: int, repeats: int) -> dict:
    sys.path.insert(0, str(root))
    from backend.app import main, ml
    from backend.app.db import connect, put

    random_generator = random.Random(20261110)
    words = [
        "半導体",
        "市場",
        "成長",
        "経済",
        "technology",
        "demand",
        "supply",
        "factory",
        "earnings",
        "exports",
    ]
    beginning = datetime(2020, 1, 1, tzinfo=timezone.utc)
    stock = {
        "symbol": "TEST",
        "name": "測定企業",
        "market": "XNYS",
        "country": "米国",
        "currency": "USD",
        "sector": "半導体",
        "benchmark": "INDEX",
        "status": "confirmed",
        "verified_at": "2020-01-01T00:00:00Z",
        "verification_source": "合成性能測定",
    }
    with connect() as db:
        put(db, "stocks", "TEST", stock)
        for number in range(count):
            date = (beginning + timedelta(minutes=number)).isoformat()
            body = " ".join(random_generator.choices(words, k=150))[:820]
            news = {
                "id": str(number),
                "article_id": str(number),
                "title": f"合成ニュース {number} 半導体の市場",
                "body": body,
                "source": "合成性能測定",
                "country": "米国",
                "sector": "半導体",
                "category": "半導体・AI",
                "published_at": date,
                "created_at": date,
                "feature_at": date,
                "observed_at": date,
                "symbols": ["TEST"] if number % 5 == 0 else [],
            }
            put(db, "news", str(number), news)
        query = news

    def timing(function):
        start = time.perf_counter()
        function()
        cold = time.perf_counter() - start
        samples = []
        for _ in range(repeats):
            start = time.perf_counter()
            function()
            samples.append(time.perf_counter() - start)
        return {
            "cold_seconds": cold,
            "warm_median_seconds": statistics.median(samples),
            "samples_seconds": samples,
        }

    def similarity():
        with connect() as db:
            return ml.similar(db, query, "2026-11-10T08:00:00Z")

    measurements = {
        "state": timing(lambda: main.state(x_workspace="real")),
        "similarity": timing(similarity),
        "timeline": timing(
            lambda: main.timeline(symbol="TEST", category="", direction="all", x_workspace="real")
        ),
    }
    if hasattr(main, "dashboard"):
        measurements["dashboard"] = timing(lambda: main.dashboard(x_workspace="real"))
    path = Path(os.environ["NI_DATA_DIR"]) / "real.sqlite"
    return {
        "articles": count,
        "fixture_seed": 20261110,
        "body_max_chars": 820,
        "related_fraction": 0.2,
        "price_rows": 0,
        "db_bytes": path.stat().st_size,
        "measurements": measurements,
    }


def run_snapshot(root: Path, count: int, repeats: int) -> dict:
    with tempfile.TemporaryDirectory(prefix="ni-perf-data-") as data:
        environment = {**os.environ, "NI_DATA_DIR": data}
        for name in ("GROQ_API_KEY", "ALPHAVANTAGE_API_KEY", "NI_EMBEDDING_MODEL", "PYTHONPATH"):
            environment.pop(name, None)
        command = [
            sys.executable,
            str(Path(__file__).resolve()),
            "--worker-root",
            str(root),
            "--counts",
            str(count),
            "--repeats",
            str(repeats),
        ]
        completed = subprocess.run(
            command, cwd=root, env=environment, check=True, text=True, capture_output=True
        )
        return json.loads(completed.stdout)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", help="Git revision for comparison (read-only git archive).")
    parser.add_argument("--counts", nargs="+", type=int, default=[2000, 8000])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", default="artifacts/performance-review.json")
    parser.add_argument("--worker-root", type=Path, help=argparse.SUPPRESS)
    arguments = parser.parse_args()
    if arguments.worker_root:
        print(
            json.dumps(
                measure_worker(arguments.worker_root, arguments.counts[0], arguments.repeats)
            )
        )
        return 0
    if arguments.repeats < 1 or any(number < 2 for number in arguments.counts):
        parser.error("counts>=2 and repeats>=1 are required")
    result = {
        "kind": "synthetic_performance",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "environment": {
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "platform": platform.platform(),
            "logical_cpus": os.cpu_count(),
        },
        "method": "Identical seed and fixture; one cold call then warm repetitions in isolated subprocesses. No prices. Runtime dependencies shared between revisions.",
        "current": [run_snapshot(ROOT, count, arguments.repeats) for count in arguments.counts],
    }
    if arguments.ref:
        with tempfile.TemporaryDirectory(prefix="ni-perf-ref-") as temporary:
            archive_path = Path(temporary) / "reference.tar"
            with archive_path.open("wb") as archive:
                subprocess.run(
                    ["git", "archive", "--format=tar", arguments.ref],
                    cwd=ROOT,
                    stdout=archive,
                    check=True,
                )
            snapshot = Path(temporary) / "repo"
            snapshot.mkdir()
            with tarfile.open(archive_path) as archive:
                archive.extractall(snapshot, filter="data")
            result["reference_revision"] = arguments.ref
            result["reference"] = [
                run_snapshot(snapshot, count, arguments.repeats) for count in arguments.counts
            ]
    output = Path(arguments.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
