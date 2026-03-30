#!/usr/bin/env python3
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any


ROOT = Path("/Volumes/eyedisk/develop/oozoofrog/agent-monitor")
BIN = ROOT / "bin"
DATA_DB = ROOT / "data" / "monitor.db"
VIEWER = ROOT / "viewer" / "index.html"


def run(cmd: list[str], cwd: Path | None = None) -> dict[str, Any]:
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None, text=True, capture_output=True)
    return {
        "cmd": cmd,
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


def exists(path: Path) -> bool:
    return path.exists()


def main() -> int:
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, details: dict[str, Any] | None = None) -> None:
        checks.append({"name": name, "ok": ok, "details": details or {}})

    # External CLIs
    codex_path = shutil.which("codex")
    claude_path = shutil.which("claude")
    add("codex_cli_installed", codex_path is not None, {"path": codex_path})
    add("claude_cli_installed", claude_path is not None, {"path": claude_path})

    # Local wrappers
    wrappers = [
        BIN / "codexm",
        BIN / "claudem",
        BIN / "monitor-viewer",
        BIN / "monitor-prune",
        BIN / "monitor-sync-db",
        BIN / "monitor-db-stats",
        BIN / "monitor-query",
        BIN / "monitor-serve",
    ]
    for wrapper in wrappers:
        add(f"wrapper_exists:{wrapper.name}", exists(wrapper), {"path": str(wrapper)})

    # Core files
    core_files = [
        ROOT / "README.md",
        ROOT / "docs" / "operations.md",
        ROOT / "schemas" / "monitor-event.schema.json",
        ROOT / "prototype" / "monitor_wrap.py",
        ROOT / "prototype" / "collector.py",
        ROOT / "prototype" / "sqlite_event_store.py",
        ROOT / "prototype" / "build_timeline_viewer.py",
    ]
    for path in core_files:
        add(f"file_exists:{path.relative_to(ROOT)}", exists(path), {"path": str(path)})

    # SQLite DB
    add("monitor_db_exists", DATA_DB.exists(), {"path": str(DATA_DB)})
    if DATA_DB.exists():
        result = run(["sqlite3", str(DATA_DB), ".tables"])
        add("monitor_db_tables", result["ok"], result)

    # Stats command
    stats = run([str(BIN / "monitor-db-stats")], cwd=ROOT)
    add("monitor_db_stats_runs", stats["ok"], stats)

    # Query command
    query_runs = run([str(BIN / "monitor-query"), "runs", "--limit", "1"], cwd=ROOT)
    add("monitor_query_runs", query_runs["ok"], query_runs)

    # Viewer generation
    viewer = run([str(BIN / "monitor-viewer")], cwd=ROOT)
    add("monitor_viewer_generates", viewer["ok"], viewer)
    add("viewer_index_exists", VIEWER.exists(), {"path": str(VIEWER)})

    ok_count = sum(1 for check in checks if check["ok"])
    result = {
        "root": str(ROOT),
        "ok_count": ok_count,
        "total_count": len(checks),
        "all_ok": ok_count == len(checks),
        "checks": checks,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
