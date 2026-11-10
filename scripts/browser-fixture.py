"""Prepare a genuinely fitted synthetic model in an isolated browser-test DEMO DB.

This is test scaffolding: 400 manufactured labeled events, not market validation.
The path must be a test-created ni-e2e-* directory; never touches the real workspace.
"""

import argparse
import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import ml
from backend.app.db import connect, get, now
from backend.tests.test_ml_evaluation import samples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True)
    args = parser.parse_args()
    root = Path(args.data_dir).resolve()
    if not root.name.startswith("ni-e2e-") or not (root / "demo.sqlite").is_file():
        raise SystemExit("An isolated initialized ni-e2e-* workspace is required")
    os.environ["NI_DATA_DIR"] = str(root)
    with connect("demo") as db:
        if not get(db, "meta", "seeded"):
            raise SystemExit("Synthetic demo must be initialized explicitly")
    with patch.object(ml, "dataset", return_value=samples()):
        with connect("demo") as db:
            db.execute("BEGIN IMMEDIATE")
            model = ml.train(db, get(db, "stocks", "DEMO"), now())
    if not model["eligible"]:
        raise SystemExit("Synthetic signal did not satisfy the actual evaluation gate")
    print("Prepared synthetic test-only candidate:", model["id"])


if __name__ == "__main__":
    main()
