#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(row) for row in rows]


def parse_json_list(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


def cmd_runs(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    sql = """
      select run_id, tool, monitor_session_id, cwd, started_at, completed_at, exit_code,
             normalized_count, hook_event_count, run_dir
      from runs
    """
    clauses = []
    params: list[Any] = []
    if args.tool:
        clauses.append("tool = ?")
        params.append(args.tool)
    if clauses:
        sql += " where " + " and ".join(clauses)
    sql += " order by started_at desc limit ?"
    params.append(args.limit)
    rows = rows_to_dicts(conn.execute(sql, tuple(params)).fetchall())
    print(json.dumps({"runs": rows, "count": len(rows)}, ensure_ascii=False, indent=2))
    return 0


def cmd_session(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    sql = """
      select e.run_id, r.tool, e.normalized_at, e.raw_event_type, e.category, e.action, e.status,
             e.monitor_session_id, e.product_session_id, e.parent_product_session_id,
             e.child_product_session_ids_json, e.child_agent_ids_json,
             e.entity_id, e.entity_kind, e.summary
      from events e
      join runs r on r.run_id = e.run_id
      where e.product_session_id = ?
      order by e.normalized_at desc
    """
    rows = rows_to_dicts(conn.execute(sql, (args.product_session_id,)).fetchall())
    raw_counts: dict[str, int] = {}
    run_ids: list[str] = []
    parent_ids: list[str] = []
    child_sessions: list[str] = []
    child_agents: list[str] = []
    recent_events: list[dict[str, Any]] = []

    for row in rows:
        raw_counts[row["raw_event_type"]] = raw_counts.get(row["raw_event_type"], 0) + 1
        if row["run_id"]:
            run_ids.append(row["run_id"])
        if row["parent_product_session_id"]:
            parent_ids.append(row["parent_product_session_id"])
        child_sessions.extend(parse_json_list(row["child_product_session_ids_json"]))
        child_agents.extend(parse_json_list(row["child_agent_ids_json"]))
        if len(recent_events) < args.limit:
            recent_events.append(
                {
                    "run_id": row["run_id"],
                    "tool": row["tool"],
                    "normalized_at": row["normalized_at"],
                    "raw_event_type": row["raw_event_type"],
                    "status": row["status"],
                    "entity": f"{row['entity_kind']}:{row['entity_id']}" if row["entity_id"] else row["entity_kind"],
                    "summary": row["summary"],
                }
            )

    result = {
        "product_session_id": args.product_session_id,
        "event_count": len(rows),
        "run_ids": sorted(set(run_ids)),
        "parent_product_session_ids": sorted(set(parent_ids)),
        "child_product_session_ids": sorted(set(child_sessions)),
        "child_agent_ids": sorted(set(child_agents)),
        "raw_event_types": raw_counts,
        "recent_events": recent_events,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_subagents(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    sql = """
      select e.run_id, r.tool, e.normalized_at, e.raw_event_type, e.status,
             e.product_session_id, e.entity_id as agent_id, e.summary
      from events e
      join runs r on r.run_id = e.run_id
      where e.raw_event_type in ('SubagentStart', 'SubagentStop')
      order by e.normalized_at desc
      limit ?
    """
    rows = rows_to_dicts(conn.execute(sql, (args.limit,)).fetchall())
    print(json.dumps({"subagent_events": rows, "count": len(rows)}, ensure_ascii=False, indent=2))
    return 0


def cmd_events(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    sql = """
      select e.run_id, r.tool, e.normalized_at, e.product, e.surface, e.raw_event_type,
             e.category, e.action, e.status, e.monitor_session_id, e.product_session_id,
             e.parent_product_session_id, e.entity_id, e.entity_kind, e.summary
      from events e
      join runs r on r.run_id = e.run_id
    """
    clauses = []
    params: list[Any] = []
    if args.tool:
        clauses.append("r.tool = ?")
        params.append(args.tool)
    if args.run_id:
        clauses.append("e.run_id = ?")
        params.append(args.run_id)
    if args.raw_event_type:
        clauses.append("e.raw_event_type = ?")
        params.append(args.raw_event_type)
    if args.status:
        clauses.append("e.status = ?")
        params.append(args.status)
    if args.product_session_id:
        clauses.append("e.product_session_id = ?")
        params.append(args.product_session_id)
    if clauses:
        sql += " where " + " and ".join(clauses)
    sql += " order by e.normalized_at desc limit ?"
    params.append(args.limit)
    rows = rows_to_dicts(conn.execute(sql, tuple(params)).fetchall())
    print(json.dumps({"events": rows, "count": len(rows)}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Query agent-monitor SQLite event store")
    parser.add_argument("--db", default=str(Path.cwd() / "data" / "monitor.db"))
    sub = parser.add_subparsers(dest="command", required=True)

    runs = sub.add_parser("runs", help="List recent runs")
    runs.add_argument("--tool")
    runs.add_argument("--limit", type=int, default=20)
    runs.set_defaults(func=cmd_runs)

    session = sub.add_parser("session", help="Show summary for one product session")
    session.add_argument("--product-session-id", required=True)
    session.add_argument("--limit", type=int, default=20)
    session.set_defaults(func=cmd_session)

    subagents = sub.add_parser("subagents", help="List subagent lifecycle events")
    subagents.add_argument("--limit", type=int, default=20)
    subagents.set_defaults(func=cmd_subagents)

    events = sub.add_parser("events", help="List filtered events")
    events.add_argument("--tool")
    events.add_argument("--run-id")
    events.add_argument("--raw-event-type")
    events.add_argument("--status")
    events.add_argument("--product-session-id")
    events.add_argument("--limit", type=int, default=50)
    events.set_defaults(func=cmd_events)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
