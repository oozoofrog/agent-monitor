#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from collector import validate_minimal


SCHEMA_VERSION = "0.1.0"


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def compact_preview(value: Any, limit: int = 160) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    value = " ".join(value.split())
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


def dict_rows(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    cur = conn.execute(sql, params)
    return [dict(row) for row in cur.fetchall()]


def normalize_thread(row: dict[str, Any], parent_thread_id: str | None) -> dict[str, Any]:
    status = "completed" if row.get("archived") else "in_progress"
    event = {
        "schema_version": SCHEMA_VERSION,
        "normalized_at": iso_now(),
        "product": "codex",
        "surface": "codex_state_sqlite",
        "raw_event_type": "db.thread",
        "category": "session",
        "action": "observed",
        "status": status,
        "session": {
            "monitor_session_id": None,
            "product_session_id": row["id"],
            "parent_product_session_id": parent_thread_id,
        },
        "lineage": {
            "parent_agent_id": None,
            "child_product_session_ids": [],
            "child_agent_ids": [],
        },
        "entity": {
            "id": row["id"],
            "kind": "thread",
        },
        "actor": {
            "agent_id": None,
            "agent_type": None,
            "agent_role": row.get("agent_role"),
            "agent_nickname": row.get("agent_nickname"),
        },
        "context": {
            "turn_id": None,
            "tool_name": None,
            "process_id": None,
            "cwd": row.get("cwd"),
            "model": row.get("model"),
            "transcript_path": row.get("rollout_path"),
            "permission_mode": row.get("approval_mode"),
            "hook_event_name": None,
        },
        "summary": f"Codex DB thread observed: {row['id']} ({row.get('source')})",
        "data": row,
        "raw": row,
    }
    validate_minimal(event)
    return event


def normalize_edge(row: dict[str, Any]) -> dict[str, Any]:
    event = {
        "schema_version": SCHEMA_VERSION,
        "normalized_at": iso_now(),
        "product": "codex",
        "surface": "codex_state_sqlite",
        "raw_event_type": "db.thread_spawn_edge",
        "category": "agent",
        "action": "created",
        "status": "completed" if row.get("status") == "completed" else "in_progress",
        "session": {
            "monitor_session_id": None,
            "product_session_id": row["parent_thread_id"],
            "parent_product_session_id": None,
        },
        "lineage": {
            "parent_agent_id": None,
            "child_product_session_ids": [row["child_thread_id"]],
            "child_agent_ids": [],
        },
        "entity": {
            "id": f"{row['parent_thread_id']}->{row['child_thread_id']}",
            "kind": "thread_spawn_edge",
        },
        "actor": {
            "agent_id": None,
            "agent_type": None,
            "agent_role": None,
            "agent_nickname": None,
        },
        "context": {
            "turn_id": None,
            "tool_name": "spawn_agent",
            "process_id": None,
            "cwd": None,
            "model": None,
            "transcript_path": None,
            "permission_mode": None,
            "hook_event_name": None,
        },
        "summary": f"Codex DB edge observed: {row['parent_thread_id']} -> {row['child_thread_id']}",
        "data": row,
        "raw": row,
    }
    validate_minimal(event)
    return event


def normalize_log(row: dict[str, Any]) -> dict[str, Any]:
    target = row.get("target") or "log"
    level = (row.get("level") or "").lower()
    status = "failed" if level in {"error", "fatal"} else "completed"
    ts_iso = datetime.fromtimestamp(row["ts"], tz=timezone.utc).isoformat() if row.get("ts") else None
    event = {
        "schema_version": SCHEMA_VERSION,
        "normalized_at": iso_now(),
        "product": "codex",
        "surface": "codex_state_sqlite",
        "raw_event_type": "db.log",
        "category": "tool" if "submission_dispatch" in (row.get("feedback_log_body") or "") else "unknown",
        "action": "observed",
        "status": status,
        "session": {
            "monitor_session_id": None,
            "product_session_id": row.get("thread_id"),
            "parent_product_session_id": None,
        },
        "lineage": {
            "parent_agent_id": None,
            "child_product_session_ids": [],
            "child_agent_ids": [],
        },
        "entity": {
            "id": str(row["id"]),
            "kind": "log_entry",
        },
        "actor": {
            "agent_id": None,
            "agent_type": None,
            "agent_role": None,
            "agent_nickname": None,
        },
        "context": {
            "turn_id": None,
            "tool_name": target,
            "process_id": row.get("process_uuid"),
            "cwd": None,
            "model": None,
            "transcript_path": None,
            "permission_mode": None,
            "hook_event_name": None,
        },
        "summary": f"Codex DB log [{row.get('level')}:{target}]: {compact_preview(row.get('feedback_log_body'))}",
        "data": {
            **row,
            "ts_iso": ts_iso,
        },
        "raw": row,
    }
    validate_minimal(event)
    return event


def main() -> int:
    parser = argparse.ArgumentParser(description="Normalize Codex SQLite state into monitor events")
    parser.add_argument("--state-db", required=True)
    parser.add_argument("--logs-db", required=True)
    parser.add_argument("--thread-limit", type=int, default=20)
    parser.add_argument("--log-limit", type=int, default=50)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    state_conn = sqlite3.connect(args.state_db)
    logs_conn = sqlite3.connect(args.logs_db)

    threads = dict_rows(
        state_conn,
        """
        select id, rollout_path, created_at, updated_at, source, model_provider, cwd, title,
               sandbox_policy, approval_mode, tokens_used, archived, archived_at, git_sha,
               git_branch, git_origin_url, cli_version, first_user_message, agent_nickname,
               agent_role, memory_mode, model, reasoning_effort, agent_path
        from threads
        order by created_at desc
        limit ?
        """,
        (args.thread_limit,),
    )
    thread_ids = [row["id"] for row in threads]

    edge_map: dict[str, list[dict[str, Any]]] = {}
    parent_lookup: dict[str, str] = {}
    if thread_ids:
        placeholders = ",".join("?" for _ in thread_ids)
        edges = dict_rows(
            state_conn,
            f"""
            select parent_thread_id, child_thread_id, status
            from thread_spawn_edges
            where parent_thread_id in ({placeholders}) or child_thread_id in ({placeholders})
            """,
            tuple(thread_ids) + tuple(thread_ids),
        )
        for edge in edges:
            edge_map.setdefault(edge["parent_thread_id"], []).append(edge)
            parent_lookup[edge["child_thread_id"]] = edge["parent_thread_id"]
    else:
        edges = []

    logs = dict_rows(
        logs_conn,
        """
        select id, ts, ts_nanos, level, target, feedback_log_body, module_path, file, line,
               thread_id, process_uuid
        from logs
        where thread_id is not null
        order by id desc
        limit ?
        """,
        (args.log_limit,),
    )

    events: list[dict[str, Any]] = []
    for row in threads:
        event = normalize_thread(row, parent_lookup.get(row["id"]))
        event["lineage"]["child_product_session_ids"] = [edge["child_thread_id"] for edge in edge_map.get(row["id"], [])]
        events.append(event)
    for row in edges:
        events.append(normalize_edge(row))
    for row in logs:
        events.append(normalize_log(row))

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as fh:
        for event in events:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")

    summary = {
        "threads": len(threads),
        "edges": len(edges),
        "logs": len(logs),
        "output": str(output_path),
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
