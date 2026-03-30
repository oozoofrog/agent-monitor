#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any


ROOT = Path("/Volumes/eyedisk/develop/oozoofrog/agent-monitor")
VERSION_FILE = ROOT / "VERSION"
GITIGNORE = ROOT / ".gitignore"

REQUIRED_FILES = [
    ROOT / "README.md",
    ROOT / "VERSION",
    ROOT / "docs" / "operations.md",
    ROOT / "schemas" / "monitor-event.schema.json",
    ROOT / "prototype" / "monitor_wrap.py",
    ROOT / "prototype" / "collector.py",
    ROOT / "prototype" / "sqlite_event_store.py",
    ROOT / "prototype" / "build_timeline_viewer.py",
    ROOT / "prototype" / "serve_monitor.py",
    ROOT / "prototype" / "query_event_store.py",
    ROOT / "prototype" / "smoke_check.py",
]

REQUIRED_BINS = [
    ROOT / "bin" / "codexm",
    ROOT / "bin" / "claudem",
    ROOT / "bin" / "monitor-sync-db",
    ROOT / "bin" / "monitor-db-stats",
    ROOT / "bin" / "monitor-query",
    ROOT / "bin" / "monitor-viewer",
    ROOT / "bin" / "monitor-serve",
    ROOT / "bin" / "monitor-prune",
    ROOT / "bin" / "monitor-smoke",
]

IGNORED_PATTERNS = [
    ".monitor-runs/",
    "data/",
    "viewer/",
]


def run(cmd: list[str]) -> dict[str, Any]:
    proc = subprocess.run(cmd, cwd=str(ROOT), text=True, capture_output=True)
    return {
        "cmd": cmd,
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


def check_version() -> dict[str, Any]:
    if not VERSION_FILE.exists():
        return {"ok": False, "reason": "VERSION file missing"}
    version = VERSION_FILE.read_text().strip()
    ok = re.fullmatch(r"\d+\.\d+\.\d+", version) is not None
    return {
        "ok": ok,
        "version": version,
        "tag": f"v{version}" if ok else None,
        "reason": None if ok else "VERSION must be semver like X.Y.Z",
    }


def check_files(paths: list[Path]) -> list[dict[str, Any]]:
    out = []
    for path in paths:
        out.append(
            {
                "path": str(path.relative_to(ROOT)),
                "ok": path.exists(),
            }
        )
    return out


def check_executables(paths: list[Path]) -> list[dict[str, Any]]:
    out = []
    for path in paths:
        out.append(
            {
                "path": str(path.relative_to(ROOT)),
                "ok": path.exists() and os.access(path, os.X_OK),
            }
        )
    return out


def check_gitignore() -> dict[str, Any]:
    if not GITIGNORE.exists():
        return {"ok": False, "missing": IGNORED_PATTERNS}
    text = GITIGNORE.read_text()
    missing = [pattern for pattern in IGNORED_PATTERNS if pattern not in text]
    return {
        "ok": not missing,
        "missing": missing,
    }


def check_git_repo() -> dict[str, Any]:
    result = run(["git", "rev-parse", "--show-toplevel"])
    if not result["ok"]:
        return {
            "ok": False,
            "reason": "not a git repository from current path",
        }
    status = run(["git", "status", "--short"])
    return {
        "ok": status["ok"],
        "repo_root": result["stdout"],
        "git_status": status["stdout"],
    }


def build_artifact_plan(version: str) -> dict[str, Any]:
    tag = f"v{version}"
    archive = f"agent-monitor-{tag}.tar.gz"
    return {
        "tag": tag,
        "source_archive": archive,
        "suggested_tar_command": f"tar -czf {archive} --exclude='.monitor-runs' --exclude='data' --exclude='viewer' --exclude='prototype/__pycache__' .",
        "excluded_generated_paths": [".monitor-runs", "data", "viewer", "prototype/__pycache__"],
    }


def main() -> int:
    version_info = check_version()
    version = version_info.get("version") or "0.0.0"

    py_compile = run(
        [
            "python3",
            "-m",
            "py_compile",
            "prototype/monitor_wrap.py",
            "prototype/collector.py",
            "prototype/sqlite_event_store.py",
            "prototype/build_timeline_viewer.py",
            "prototype/serve_monitor.py",
            "prototype/query_event_store.py",
            "prototype/smoke_check.py",
        ]
    )
    smoke = run([str(ROOT / "bin" / "monitor-smoke")])

    file_checks = check_files(REQUIRED_FILES)
    bin_checks = check_executables(REQUIRED_BINS)
    gitignore_check = check_gitignore()
    git_repo_check = check_git_repo()
    artifact_plan = build_artifact_plan(version)

    checks = {
        "version": version_info,
        "required_files": file_checks,
        "bin_executables": bin_checks,
        "gitignore": gitignore_check,
        "python_compile": py_compile,
        "smoke": smoke,
        "git_repo": git_repo_check,
        "artifact_plan": artifact_plan,
    }

    required_files_ok = all(item["ok"] for item in file_checks)
    bin_ok = all(item["ok"] for item in bin_checks)
    overall_ok = all(
        [
            version_info["ok"],
            required_files_ok,
            bin_ok,
            gitignore_check["ok"],
            py_compile["ok"],
            smoke["ok"],
        ]
    )

    result = {
        "mode": "dry-run release prep",
        "project_type": "CLI / local tooling",
        "version": version,
        "overall_ok": overall_ok,
        "checks": checks,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
