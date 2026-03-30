#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from codex_state_adapter import normalize_edge
from codex_state_adapter import normalize_log
from codex_state_adapter import normalize_thread


def read_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return default
    return json.loads(path.read_text())


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def dict_rows(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    cur = conn.execute(sql, params)
    return [dict(row) for row in cur.fetchall()]


def load_parent_lookup(conn: sqlite3.Connection) -> dict[str, str]:
    rows = dict_rows(conn, "select child_thread_id, parent_thread_id from thread_spawn_edges")
    return {row["child_thread_id"]: row["parent_thread_id"] for row in rows}


def fetch_new_threads(conn: sqlite3.Connection, after_rowid: int) -> list[dict[str, Any]]:
    return dict_rows(
        conn,
        """
        select rowid as _rowid, id, rollout_path, created_at, updated_at, source, model_provider, cwd, title,
               sandbox_policy, approval_mode, tokens_used, archived, archived_at, git_sha,
               git_branch, git_origin_url, cli_version, first_user_message, agent_nickname,
               agent_role, memory_mode, model, reasoning_effort, agent_path
        from threads
        where rowid > ?
        order by rowid asc
        """,
        (after_rowid,),
    )


def fetch_new_edges(conn: sqlite3.Connection, after_rowid: int) -> list[dict[str, Any]]:
    return dict_rows(
        conn,
        """
        select rowid as _rowid, parent_thread_id, child_thread_id, status
        from thread_spawn_edges
        where rowid > ?
        order by rowid asc
        """,
        (after_rowid,),
    )


def fetch_new_logs(conn: sqlite3.Connection, after_id: int) -> list[dict[str, Any]]:
    return dict_rows(
        conn,
        """
        select id, ts, ts_nanos, level, target, feedback_log_body, module_path, file, line,
               thread_id, process_uuid
        from logs
        where id > ? and thread_id is not null
        order by id asc
        """,
        (after_id,),
    )


def append_events(output_path: Path, events: list[dict[str, Any]]) -> None:
    if not events:
        return
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("a", encoding="utf-8") as fh:
        for event in events:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")


def run_once(
    *,
    state_db: Path,
    logs_db: Path,
    cursor_path: Path,
    output_path: Path,
    monitor_session_id: str | None,
) -> dict[str, Any]:
    cursor = read_json(
        cursor_path,
        {
            "threads_rowid": 0,
            "edges_rowid": 0,
            "logs_id": 0,
        },
    )

    state_conn = sqlite3.connect(f"file:{state_db}?mode=ro", uri=True)
    logs_conn = sqlite3.connect(f"file:{logs_db}?mode=ro", uri=True)

    parent_lookup = load_parent_lookup(state_conn)
    threads = fetch_new_threads(state_conn, cursor["threads_rowid"])
    edges = fetch_new_edges(state_conn, cursor["edges_rowid"])
    logs = fetch_new_logs(logs_conn, cursor["logs_id"])

    events: list[dict[str, Any]] = []
    for row in threads:
        event = normalize_thread(row, parent_lookup.get(row["id"]))
        if monitor_session_id:
            event["session"]["monitor_session_id"] = monitor_session_id
        events.append(event)
        cursor["threads_rowid"] = max(cursor["threads_rowid"], row["_rowid"])

    for row in edges:
        event = normalize_edge(row)
        if monitor_session_id:
            event["session"]["monitor_session_id"] = monitor_session_id
        events.append(event)
        cursor["edges_rowid"] = max(cursor["edges_rowid"], row["_rowid"])

    for row in logs:
        event = normalize_log(row)
        if monitor_session_id:
            event["session"]["monitor_session_id"] = monitor_session_id
        events.append(event)
        cursor["logs_id"] = max(cursor["logs_id"], row["id"])

    append_events(output_path, events)
    write_json(cursor_path, cursor)

    summary = {
        "threads": len(threads),
        "edges": len(edges),
        "logs": len(logs),
        "events_written": len(events),
        "cursor": cursor,
        "output": str(output_path),
    }
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Live tail Codex SQLite state/log DB into normalized JSONL")
    parser.add_argument("--state-db", required=True)
    parser.add_argument("--logs-db", required=True)
    parser.add_argument("--cursor", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--monitor-session-id")
    parser.add_argument("--poll-interval", type=float, default=1.0)
    parser.add_argument("--max-polls", type=int, default=1)
    parser.add_argument("--follow", action="store_true")
    args = parser.parse_args()

    state_db = Path(args.state_db).expanduser()
    logs_db = Path(args.logs_db).expanduser()
    cursor_path = Path(args.cursor)
    output_path = Path(args.output)

    polls = 0
    while True:
        summary = run_once(
            state_db=state_db,
            logs_db=logs_db,
            cursor_path=cursor_path,
            output_path=output_path,
            monitor_session_id=args.monitor_session_id,
        )
        print(json.dumps(summary, ensure_ascii=False), flush=True)
        polls += 1
        if polls >= args.max_polls:
            break
        if not args.follow:
            break
        time.sleep(args.poll_interval)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
