"""Local SQLite backup tools. Run via uv run --locked --no-sync python scripts/manage.py."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.operations import (
    create_backup,
    data_root,
    integrity_check,
    restore_backup,
    verify_backup,
)


def main():
    parser = argparse.ArgumentParser(
        description="NEWS INTELLIGENCE: verified local database backup / restore"
    )
    parser.add_argument("action", choices=["backup", "check", "restore"])
    parser.add_argument("--workspace", choices=["real", "demo"], default="real")
    parser.add_argument("--backup-id", help="backups directory manifest id; mandatory for restore")
    args = parser.parse_args()
    try:
        if args.action == "backup":
            result = create_backup(args.workspace)
        elif args.action == "restore":
            if not args.backup_id:
                parser.error("restoreには --backup-id が必要です")
            result = restore_backup(args.backup_id, args.workspace)
        elif args.backup_id:
            path, manifest = verify_backup(args.backup_id, args.workspace)
            result = {"manifest": manifest, "integrity": integrity_check(path)}
        else:
            result = integrity_check(data_root() / f"{args.workspace}.sqlite")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("status") != "error" else 1
    except (ValueError, RuntimeError) as e:
        print(str(e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
