#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


IMPORTANT_RAW_EVENT_TYPES = {
    "thread.started",
    "turn.started",
    "turn.completed",
    "turn.failed",
    "db.thread",
    "db.thread_spawn_edge",
    "SubagentStart",
    "SubagentStop",
    "TaskCreated",
    "TaskCompleted",
    "SessionStart",
    "SessionEnd",
}


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def is_important_event(event: dict[str, Any]) -> bool:
    if event.get("raw_event_type") in IMPORTANT_RAW_EVENT_TYPES:
        return True
    if event.get("category") in {"session", "agent"}:
        return True
    lineage = event.get("lineage", {})
    if lineage.get("child_product_session_ids") or lineage.get("child_agent_ids"):
        return True
    return False


SCHEMA_SQL = """
create table if not exists runs (
  run_id text primary key,
  tool text not null,
  monitor_session_id text,
  cwd text,
  started_at text,
  completed_at text,
  exit_code integer,
  run_dir text not null,
  normalized_count integer not null default 0,
  hook_event_count integer not null default 0,
  metadata_json text not null,
  ingested_at text not null
);

create table if not exists events (
  run_id text not null,
  stream_kind text not null,
  stream_index integer not null,
  normalized_at text,
  product text,
  surface text,
  raw_event_type text,
  category text,
  action text,
  status text,
  monitor_session_id text,
  product_session_id text,
  parent_product_session_id text,
  child_product_session_ids_json text,
  child_agent_ids_json text,
  entity_id text,
  entity_kind text,
  agent_id text,
  agent_type text,
  agent_role text,
  agent_nickname text,
  tool_name text,
  process_id text,
  cwd text,
  model text,
  transcript_path text,
  permission_mode text,
  hook_event_name text,
  summary text,
  important integer not null default 0,
  data_json text not null,
  raw_json text not null,
  primary key (run_id, stream_kind, stream_index),
  foreign key (run_id) references runs(run_id) on delete cascade
);

create index if not exists idx_events_run_id on events(run_id);
create index if not exists idx_events_product_session on events(product_session_id);
create index if not exists idx_events_raw_type on events(raw_event_type);
create index if not exists idx_events_normalized_at on events(normalized_at);
"""


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    conn.commit()


def run_dirs(runs_dir: Path) -> list[Path]:
    dirs: list[Path] = []
    for child in runs_dir.iterdir():
        if (child / "meta" / "metadata.json").exists():
            dirs.append(child)
    return sorted(dirs)


def bool_to_int(value: Any) -> int:
    return 1 if value else 0


def ingest_run(conn: sqlite3.Connection, run_dir: Path) -> tuple[int, int]:
    meta = read_json(run_dir / "meta" / "metadata.json")
    stream_events = read_jsonl(run_dir / "normalized" / "events.jsonl")
    hook_events = read_jsonl(run_dir / "hooks" / "hooks.normalized.jsonl")
    run_id = run_dir.name

    conn.execute("delete from events where run_id = ?", (run_id,))
    conn.execute("delete from runs where run_id = ?", (run_id,))
    conn.execute(
        """
        insert into runs (
          run_id, tool, monitor_session_id, cwd, started_at, completed_at, exit_code,
          run_dir, normalized_count, hook_event_count, metadata_json, ingested_at
        ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
          run_id,
          meta.get("tool"),
          meta.get("monitor_session_id"),
          meta.get("cwd"),
          meta.get("started_at"),
          meta.get("completed_at"),
          meta.get("exit_code"),
          meta.get("run_dir"),
          meta.get("normalized_count", len(stream_events)),
          meta.get("hook_event_count", len(hook_events)),
          json.dumps(meta, ensure_ascii=False),
          iso_now(),
        ),
    )

    def insert_events(stream_kind: str, events: list[dict[str, Any]]) -> None:
        for idx, event in enumerate(events, start=1):
            session = event.get("session", {})
            lineage = event.get("lineage", {})
            entity = event.get("entity", {})
            actor = event.get("actor", {})
            context = event.get("context", {})
            conn.execute(
                """
                insert into events (
                  run_id, stream_kind, stream_index, normalized_at, product, surface, raw_event_type,
                  category, action, status, monitor_session_id, product_session_id, parent_product_session_id,
                  child_product_session_ids_json, child_agent_ids_json, entity_id, entity_kind,
                  agent_id, agent_type, agent_role, agent_nickname, tool_name, process_id, cwd,
                  model, transcript_path, permission_mode, hook_event_name, summary, important,
                  data_json, raw_json
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                  run_id,
                  stream_kind,
                  idx,
                  event.get("normalized_at"),
                  event.get("product"),
                  event.get("surface"),
                  event.get("raw_event_type"),
                  event.get("category"),
                  event.get("action"),
                  event.get("status"),
                  session.get("monitor_session_id"),
                  session.get("product_session_id"),
                  session.get("parent_product_session_id"),
                  json.dumps(lineage.get("child_product_session_ids", []), ensure_ascii=False),
                  json.dumps(lineage.get("child_agent_ids", []), ensure_ascii=False),
                  entity.get("id"),
                  entity.get("kind"),
                  actor.get("agent_id"),
                  actor.get("agent_type"),
                  actor.get("agent_role"),
                  actor.get("agent_nickname"),
                  context.get("tool_name"),
                  context.get("process_id"),
                  context.get("cwd"),
                  context.get("model"),
                  context.get("transcript_path"),
                  context.get("permission_mode"),
                  context.get("hook_event_name"),
                  event.get("summary"),
                  bool_to_int(event.get("is_important") or is_important_event(event)),
                  json.dumps(event.get("data", {}), ensure_ascii=False),
                  json.dumps(event.get("raw", {}), ensure_ascii=False),
                ),
            )

    insert_events("stream", stream_events)
    insert_events("hook", hook_events)
    return len(stream_events), len(hook_events)


def cmd_ingest(args: argparse.Namespace) -> int:
    db_path = Path(args.db)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    init_db(conn)

    runs = run_dirs(Path(args.runs_dir))
    total_stream = 0
    total_hook = 0
    for run_dir in runs:
        stream_count, hook_count = ingest_run(conn, run_dir)
        total_stream += stream_count
        total_hook += hook_count
    conn.commit()

    summary = {
      "db": str(db_path),
      "runs": len(runs),
      "stream_events": total_stream,
      "hook_events": total_hook,
      "ingested_at": iso_now(),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    conn = sqlite3.connect(args.db)
    cur = conn.cursor()
    runs = cur.execute("select count(*) from runs").fetchone()[0]
    events = cur.execute("select count(*) from events").fetchone()[0]
    important = cur.execute("select count(*) from events where important = 1").fetchone()[0]
    by_tool = dict(cur.execute("select tool, count(*) from runs group by tool").fetchall())
    by_raw = dict(cur.execute("select raw_event_type, count(*) from events group by raw_event_type order by count(*) desc limit 20").fetchall())
    summary = {
      "db": args.db,
      "runs": runs,
      "events": events,
      "important_events": important,
      "by_tool": by_tool,
      "top_raw_event_types": by_raw,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="SQLite event store for agent-monitor")
    sub = parser.add_subparsers(dest="command", required=True)

    ingest = sub.add_parser("ingest", help="Ingest .monitor-runs into SQLite")
    ingest.add_argument("--runs-dir", default=str(Path.cwd() / ".monitor-runs"))
    ingest.add_argument("--db", default=str(Path.cwd() / "data" / "monitor.db"))
    ingest.set_defaults(func=cmd_ingest)

    stats = sub.add_parser("stats", help="Show SQLite event store stats")
    stats.add_argument("--db", default=str(Path.cwd() / "data" / "monitor.db"))
    stats.set_defaults(func=cmd_stats)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
