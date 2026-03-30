#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def list_run_dirs(runs_dir: Path) -> list[Path]:
    run_dirs: list[Path] = []
    for child in runs_dir.iterdir():
        if not child.is_dir():
            continue
        if (child / "meta" / "metadata.json").exists():
            run_dirs.append(child)
    return sorted(run_dirs, key=lambda p: p.name, reverse=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Prune old .monitor-runs directories")
    parser.add_argument("--runs-dir", default=str(Path.cwd() / ".monitor-runs"))
    parser.add_argument("--keep", type=int, default=20)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    runs_dir = Path(args.runs_dir)
    runs_dir.mkdir(parents=True, exist_ok=True)
    run_dirs = list_run_dirs(runs_dir)
    keep = max(args.keep, 0)
    to_delete = run_dirs[keep:]

    summary = {
        "runs_dir": str(runs_dir),
        "total_runs": len(run_dirs),
        "keep": keep,
        "delete_count": len(to_delete),
        "deleted": [],
        "dry_run": args.dry_run,
    }

    for run_dir in to_delete:
        summary["deleted"].append(str(run_dir))
        if not args.dry_run:
            shutil.rmtree(run_dir)

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
