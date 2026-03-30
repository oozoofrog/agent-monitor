#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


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


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_bound(value: str | None, *, end: bool = False) -> str | None:
    if not value:
        return None
    value = value.strip()
    if len(value) == 10 and value.count("-") == 2:
        return f"{value}T23:59:59.999999+00:00" if end else f"{value}T00:00:00+00:00"
    if "T" in value and all(token not in value for token in ["+", "Z", "-00:"]):
        return value + "+00:00"
    return value


def normalize_multi_values(values: list[str] | None = None, single: str | None = None) -> list[str]:
    out: list[str] = []
    for value in (values or []):
        for part in value.split(","):
            part = part.strip()
            if part:
                out.append(part)
    if single:
        for part in single.split(","):
            part = part.strip()
            if part:
                out.append(part)
    return sorted(set(out))


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def event_sort_key(event: dict[str, Any]) -> tuple[str, str]:
    return (event.get("normalized_at") or "", event.get("raw_event_type") or "")


def unique_sorted(values: list[str]) -> list[str]:
    return sorted({value for value in values if value})


def is_important_event(event: dict[str, Any]) -> bool:
    if event.get("raw_event_type") in IMPORTANT_RAW_EVENT_TYPES:
        return True
    if event.get("category") in {"session", "agent"}:
        return True
    lineage = event.get("lineage", {})
    if lineage.get("child_product_session_ids") or lineage.get("child_agent_ids"):
        return True
    return False


def lineage_summary(events: list[dict[str, Any]]) -> dict[str, Any]:
    parent_sessions: list[str] = []
    product_sessions: list[str] = []
    child_sessions: list[str] = []
    child_agents: list[str] = []
    entities: list[str] = []
    for event in events:
        session = event.get("session", {})
        lineage = event.get("lineage", {})
        entity = event.get("entity", {})
        product_sessions.append(session.get("product_session_id"))
        parent_sessions.append(session.get("parent_product_session_id"))
        child_sessions.extend(lineage.get("child_product_session_ids", []))
        child_agents.extend(lineage.get("child_agent_ids", []))
        if entity.get("kind") and entity.get("id"):
            entities.append(f"{entity['kind']}:{entity['id']}")
    return {
        "product_session_ids": unique_sorted(product_sessions),
        "parent_product_session_ids": unique_sorted(parent_sessions),
        "child_product_session_ids": unique_sorted(child_sessions),
        "child_agent_ids": unique_sorted(child_agents),
        "entities": unique_sorted(entities),
    }


def summarize_run(meta: dict[str, Any], events: list[dict[str, Any]], hook_events: list[dict[str, Any]]) -> dict[str, Any]:
    stream_events = list(events)
    hook_only_events = list(hook_events)
    all_events = sorted(stream_events + hook_only_events, key=event_sort_key)

    raw_event_types: dict[str, int] = {}
    category_counts: dict[str, int] = {}
    status_counts: dict[str, int] = {}
    important_count = 0

    for event in all_events:
        raw_event_types[event["raw_event_type"]] = raw_event_types.get(event["raw_event_type"], 0) + 1
        category = event.get("category") or "unknown"
        category_counts[category] = category_counts.get(category, 0) + 1
        status = event.get("status") or "unknown"
        status_counts[status] = status_counts.get(status, 0) + 1
        event["is_important"] = is_important_event(event)
        if event["is_important"]:
            important_count += 1

    lineage = lineage_summary(all_events)
    subagent_ids = [
        event["entity"]["id"]
        for event in all_events
        if event.get("raw_event_type") in {"SubagentStart", "SubagentStop"} and event.get("entity", {}).get("id")
    ]

    return {
        "run_id": Path(meta.get("run_dir") or "").name or meta.get("monitor_session_id"),
        "tool": meta.get("tool"),
        "monitor_session_id": meta.get("monitor_session_id"),
        "cwd": meta.get("cwd"),
        "started_at": meta.get("started_at"),
        "completed_at": meta.get("completed_at"),
        "exit_code": meta.get("exit_code"),
        "run_dir": meta.get("run_dir"),
        "normalized_count": len(stream_events),
        "hook_event_count": len(hook_only_events),
        "event_count": len(all_events),
        "important_count": important_count,
        "lineage": lineage,
        "raw_event_types": raw_event_types,
        "category_counts": category_counts,
        "status_counts": status_counts,
        "subagent_ids": unique_sorted(subagent_ids),
        "events": all_events,
    }


def event_matches_filters(
    event: dict[str, Any],
    *,
    raw_event_types: list[str] | None = None,
    status: str | None = None,
    product_session_id: str | None = None,
    since: str | None = None,
    until: str | None = None,
    important_only: bool = False,
) -> bool:
    if raw_event_types and event.get("raw_event_type") not in raw_event_types:
        return False
    if status and event.get("status") != status:
        return False
    if product_session_id and event.get("session", {}).get("product_session_id") != product_session_id:
        return False
    normalized_at = event.get("normalized_at")
    if since and normalized_at and normalized_at < since:
        return False
    if until and normalized_at and normalized_at > until:
        return False
    if important_only and not is_important_event(event):
        return False
    return True


def load_runs(runs_dir: Path) -> list[dict[str, Any]]:
    runs: list[dict[str, Any]] = []
    for run_dir in sorted(runs_dir.glob("*")):
        meta_path = run_dir / "meta" / "metadata.json"
        if not meta_path.exists():
            continue
        meta = read_json(meta_path)
        events = read_jsonl(run_dir / "normalized" / "events.jsonl")
        hook_events = read_jsonl(run_dir / "hooks" / "hooks.normalized.jsonl")
        runs.append(summarize_run(meta, events, hook_events))
    runs.sort(key=lambda run: run.get("started_at") or "", reverse=True)
    return runs


def load_runs_from_db(
    db_path: Path,
    *,
    tool: str | None = None,
    raw_event_types: list[str] | None = None,
    status: str | None = None,
    product_session_id: str | None = None,
    since: str | None = None,
    until: str | None = None,
    important_only: bool = False,
) -> list[dict[str, Any]]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    run_sql = """
        select run_id, tool, monitor_session_id, cwd, started_at, completed_at, exit_code,
               run_dir, normalized_count, hook_event_count, metadata_json
        from runs
    """
    run_clauses = []
    run_params: list[Any] = []
    if tool:
        run_clauses.append("tool = ?")
        run_params.append(tool)
    if run_clauses:
        run_sql += " where " + " and ".join(run_clauses)
    run_sql += " order by started_at desc"
    run_rows = conn.execute(run_sql, tuple(run_params)).fetchall()

    event_sql = """
        select run_id, stream_kind, stream_index, normalized_at, product, surface, raw_event_type,
               category, action, status, monitor_session_id, product_session_id, parent_product_session_id,
               child_product_session_ids_json, child_agent_ids_json, entity_id, entity_kind,
               agent_id, agent_type, agent_role, agent_nickname, tool_name, process_id, cwd,
               model, transcript_path, permission_mode, hook_event_name, summary, important,
               data_json, raw_json
        from events
    """
    event_clauses = []
    event_params: list[Any] = []
    if tool:
        event_clauses.append("run_id in (select run_id from runs where tool = ?)")
        event_params.append(tool)
    if raw_event_types:
        placeholders = ",".join("?" for _ in raw_event_types)
        event_clauses.append(f"raw_event_type in ({placeholders})")
        event_params.extend(raw_event_types)
    if status:
        event_clauses.append("status = ?")
        event_params.append(status)
    if product_session_id:
        event_clauses.append("product_session_id = ?")
        event_params.append(product_session_id)
    if since:
        event_clauses.append("normalized_at >= ?")
        event_params.append(since)
    if until:
        event_clauses.append("normalized_at <= ?")
        event_params.append(until)
    if important_only:
        event_clauses.append("important = 1")
    if event_clauses:
        event_sql += " where " + " and ".join(event_clauses)
    event_sql += " order by run_id asc, normalized_at asc, stream_kind asc, stream_index asc"
    event_rows = conn.execute(event_sql, tuple(event_params)).fetchall()

    events_by_run: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for row in event_rows:
        event = {
            "normalized_at": row["normalized_at"],
            "product": row["product"],
            "surface": row["surface"],
            "raw_event_type": row["raw_event_type"],
            "category": row["category"],
            "action": row["action"],
            "status": row["status"],
            "session": {
                "monitor_session_id": row["monitor_session_id"],
                "product_session_id": row["product_session_id"],
                "parent_product_session_id": row["parent_product_session_id"],
            },
            "lineage": {
                "parent_agent_id": None,
                "child_product_session_ids": json.loads(row["child_product_session_ids_json"] or "[]"),
                "child_agent_ids": json.loads(row["child_agent_ids_json"] or "[]"),
            },
            "entity": {
                "id": row["entity_id"],
                "kind": row["entity_kind"],
            },
            "actor": {
                "agent_id": row["agent_id"],
                "agent_type": row["agent_type"],
                "agent_role": row["agent_role"],
                "agent_nickname": row["agent_nickname"],
            },
            "context": {
                "turn_id": None,
                "tool_name": row["tool_name"],
                "process_id": row["process_id"],
                "cwd": row["cwd"],
                "model": row["model"],
                "transcript_path": row["transcript_path"],
                "permission_mode": row["permission_mode"],
                "hook_event_name": row["hook_event_name"],
            },
            "summary": row["summary"],
            "data": json.loads(row["data_json"] or "{}"),
            "raw": json.loads(row["raw_json"] or "{}"),
            "is_important": bool(row["important"]),
        }
        events_by_run.setdefault(row["run_id"], {"stream": [], "hook": []})
        events_by_run[row["run_id"]][row["stream_kind"]].append(event)

    runs: list[dict[str, Any]] = []
    for row in run_rows:
        meta = {
            "tool": row["tool"],
            "monitor_session_id": row["monitor_session_id"],
            "cwd": row["cwd"],
            "started_at": row["started_at"],
            "completed_at": row["completed_at"],
            "exit_code": row["exit_code"],
            "run_dir": row["run_dir"],
            "normalized_count": row["normalized_count"],
            "hook_event_count": row["hook_event_count"],
        }
        grouped = events_by_run.get(row["run_id"], {"stream": [], "hook": []})
        if (raw_event_types or status or product_session_id or since or until or important_only) and not grouped["stream"] and not grouped["hook"]:
            continue
        run = summarize_run(meta, grouped["stream"], grouped["hook"])
        run["run_id"] = row["run_id"]
        runs.append(run)

    runs.sort(key=lambda run: run.get("started_at") or "", reverse=True)
    return runs


def build_payload(
    *,
    runs_dir: Path | None = None,
    db_path: Path | None = None,
    tool: str | None = None,
    raw_event_type: str | None = None,
    raw_event_types: list[str] | None = None,
    status: str | None = None,
    product_session_id: str | None = None,
    since: str | None = None,
    until: str | None = None,
    important_only: bool = False,
) -> dict[str, Any]:
    since = normalize_bound(since, end=False)
    until = normalize_bound(until, end=True)
    raw_event_types = normalize_multi_values(raw_event_types, raw_event_type)
    if db_path and db_path.exists():
        runs = load_runs_from_db(
            db_path,
            tool=tool,
            raw_event_types=raw_event_types,
            status=status,
            product_session_id=product_session_id,
            since=since,
            until=until,
            important_only=important_only,
        )
        source = f"sqlite:{db_path}"
    elif runs_dir:
        runs = load_runs(runs_dir)
        if tool:
            runs = [run for run in runs if run.get("tool") == tool]
        if raw_event_types or status or product_session_id or since or until or important_only:
            filtered_runs = []
            for run in runs:
                filtered_events = [
                    event
                    for event in run["events"]
                    if event_matches_filters(
                        event,
                        raw_event_types=raw_event_types,
                        status=status,
                        product_session_id=product_session_id,
                        since=since,
                        until=until,
                        important_only=important_only,
                    )
                ]
                if not filtered_events:
                    continue
                hook_events = [e for e in filtered_events if e.get("surface") == "claude_hook_json"]
                stream_events = [e for e in filtered_events if e.get("surface") != "claude_hook_json"]
                meta = {
                    "tool": run.get("tool"),
                    "monitor_session_id": run.get("monitor_session_id"),
                    "cwd": run.get("cwd"),
                    "started_at": run.get("started_at"),
                    "completed_at": run.get("completed_at"),
                    "exit_code": run.get("exit_code"),
                    "run_dir": run.get("run_dir"),
                }
                rerun = summarize_run(meta, stream_events, hook_events)
                rerun["run_id"] = run.get("run_id")
                filtered_runs.append(rerun)
            runs = filtered_runs
        source = f"runs_dir:{runs_dir}"
    else:
        runs = []
        source = "empty"
    return {
        "generated_at": iso_now(),
        "source": source,
        "filters": {
            "tool": tool,
            "raw_event_type": raw_event_types[0] if len(raw_event_types) == 1 else None,
            "raw_event_types": raw_event_types,
            "status": status,
            "product_session_id": product_session_id,
            "since": since,
            "until": until,
            "important_only": important_only,
        },
        "run_count": len(runs),
        "tools": unique_sorted([run.get("tool") for run in runs]),
        "product_session_ids_available": unique_sorted([
            session_id
            for run in runs
            for session_id in (run.get("lineage", {}).get("product_session_ids") or [])
        ]),
        "agent_ids_available": unique_sorted([
            agent_id
            for run in runs
            for agent_id in (run.get("lineage", {}).get("child_agent_ids") or [])
        ]),
        "raw_event_types_available": unique_sorted([
            raw_type
            for run in runs
            for raw_type in (run.get("raw_event_types") or {}).keys()
        ]),
        "status_values_available": unique_sorted([
            status_value
            for run in runs
            for status_value in (run.get("status_counts") or {}).keys()
        ]),
        "runs": runs,
    }


HTML_TEMPLATE = """<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Agent Monitor Timeline</title>
  <style>
    :root {{
      --bg: #0b1020;
      --panel: #131a2b;
      --panel-2: #1a2237;
      --panel-3: #101728;
      --text: #e8edf7;
      --muted: #9fb0d0;
      --line: #2b3550;
      --accent: #6ea8fe;
      --ok: #3fb950;
      --warn: #d29922;
      --err: #f85149;
      --important: rgba(110, 168, 254, 0.12);
      --important-border: rgba(110, 168, 254, 0.45);
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: var(--bg);
      color: var(--text);
    }}
    header {{
      padding: 16px 20px;
      border-bottom: 1px solid var(--line);
      background: rgba(19,26,43,.96);
      position: sticky;
      top: 0;
      z-index: 3;
      backdrop-filter: blur(10px);
    }}
    header h1 {{ margin: 0 0 8px; font-size: 20px; }}
    header .meta {{ color: var(--muted); display: flex; gap: 16px; flex-wrap: wrap; }}
    .layout {{
      display: grid;
      grid-template-columns: 360px 1fr;
      min-height: calc(100vh - 78px);
    }}
    .sidebar {{
      border-right: 1px solid var(--line);
      background: var(--panel);
      padding: 16px;
      overflow: auto;
    }}
    .content {{
      padding: 16px;
      overflow: auto;
    }}
    .toolbar {{
      display: flex;
      gap: 8px;
      margin-bottom: 12px;
      flex-wrap: wrap;
    }}
    select, input {{
      background: var(--panel-2);
      color: var(--text);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 8px 10px;
      min-height: 38px;
    }}
    .run-card {{
      background: var(--panel-2);
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 12px;
      margin-bottom: 10px;
      cursor: pointer;
    }}
    .run-card.active {{ outline: 2px solid var(--accent); }}
    .run-card .title {{
      font-weight: 700;
      margin-bottom: 4px;
      display: flex;
      justify-content: space-between;
      gap: 8px;
      align-items: center;
    }}
    .run-card .sub {{ color: var(--muted); font-size: 12px; }}
    .chips {{
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
      margin-top: 8px;
    }}
    .chip {{
      border: 1px solid var(--line);
      background: rgba(255,255,255,.03);
      border-radius: 999px;
      padding: 2px 8px;
      font-size: 12px;
      color: var(--muted);
    }}
    button.chip {{
      cursor: pointer;
      font: inherit;
    }}
    .chip.important {{
      color: var(--accent);
      border-color: var(--important-border);
      background: var(--important);
    }}
    .stats {{
      display: grid;
      grid-template-columns: repeat(5, minmax(120px,1fr));
      gap: 12px;
      margin-bottom: 16px;
    }}
    .stat {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 12px;
    }}
    .stat .label {{ color: var(--muted); font-size: 12px; }}
    .stat .value {{ font-size: 20px; font-weight: 700; margin-top: 4px; }}
    .two-col {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 12px;
      margin-bottom: 16px;
    }}
    .panel {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 12px;
    }}
    .panel h2 {{
      margin: 0 0 10px;
      font-size: 16px;
    }}
    .panel h3 {{
      margin: 12px 0 6px;
      font-size: 13px;
      color: var(--muted);
    }}
    .panel h4 {{
      margin: 10px 0 6px;
      font-size: 12px;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: .04em;
    }}
    .list {{
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
      margin-bottom: 8px;
    }}
    .tree {{
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      background: var(--panel-3);
      border: 1px solid var(--line);
      border-radius: 10px;
      padding: 10px;
      margin-top: 8px;
      overflow: auto;
      max-height: 260px;
    }}
    .tree ul {{
      list-style: none;
      padding-left: 18px;
      margin: 4px 0;
      border-left: 1px dashed var(--line);
    }}
    .tree li {{
      margin: 4px 0;
      position: relative;
    }}
    .tree li::before {{
      content: "└─ ";
      color: var(--muted);
      position: absolute;
      left: -18px;
    }}
    .tree .node-root {{ color: var(--accent); font-weight: 700; }}
    .tree .node-session {{ color: var(--text); }}
    .tree .node-child-session {{ color: #7ee787; }}
    .tree .node-agent {{ color: #ffa657; }}
    .tree .node-parent {{ color: #d2a8ff; }}
    .tree-node-btn {{
      background: transparent;
      border: 0;
      padding: 0;
      color: inherit;
      cursor: pointer;
      font: inherit;
      text-align: left;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
    }}
    th, td {{
      text-align: left;
      padding: 10px 8px;
      border-bottom: 1px solid var(--line);
      vertical-align: top;
    }}
    th {{
      color: var(--muted);
      font-weight: 600;
      position: sticky;
      top: 0;
      background: var(--bg);
      z-index: 2;
    }}
    tr:hover td {{ background: rgba(255,255,255,.02); }}
    tr.important td {{
      background: var(--important);
      box-shadow: inset 0 0 0 1px var(--important-border);
    }}
    tr.selected td {{
      background: rgba(210, 168, 255, 0.12);
      box-shadow: inset 0 0 0 1px rgba(210, 168, 255, 0.35);
    }}
    .muted {{ color: var(--muted); }}
    .status-completed {{ color: var(--ok); }}
    .status-in_progress {{ color: var(--warn); }}
    .status-failed, .status-declined, .status-interrupted {{ color: var(--err); }}
    details {{ margin-top: 4px; }}
    summary {{ cursor: pointer; color: var(--accent); }}
    pre {{
      white-space: pre-wrap;
      word-break: break-word;
      background: #0a0f1c;
      padding: 10px;
      border-radius: 8px;
      border: 1px solid var(--line);
    }}
    .compare-grid {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
    }}
    .compare-box {{
      background: var(--panel-3);
      border: 1px solid var(--line);
      border-radius: 10px;
      padding: 10px;
    }}
    .compare-box h4 {{
      margin: 0 0 8px;
      font-size: 13px;
      color: var(--muted);
    }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }}
  </style>
</head>
<body>
  <header>
    <h1>Agent Monitor Timeline</h1>
    <div class="meta">
      <span id="generatedAt"></span>
      <span id="runCount"></span>
      <span id="sourceMeta"></span>
      <span id="filterMeta"></span>
      <span>lineage + compare viewer</span>
    </div>
  </header>
  <div class="layout">
    <aside class="sidebar">
      <div class="toolbar">
        <select id="toolFilter"></select>
        <input id="searchInput" placeholder="Search run / event">
      </div>
      <div class="toolbar">
        <select id="statusFilter"></select>
        <select id="sessionFilter"></select>
        <label class="chip"><input type="checkbox" id="importantOnlyCheckbox" style="margin-right:6px;">important only</label>
      </div>
      <div class="toolbar">
        <input id="sinceInput" type="datetime-local" title="since">
        <input id="untilInput" type="datetime-local" title="until">
      </div>
      <div class="panel" style="margin-bottom: 12px;">
        <h2 style="font-size:14px;">Raw event types</h2>
        <select id="rawTypeFilter" multiple size="8" style="width:100%; min-height: 180px;"></select>
      </div>
      <div id="runList"></div>
    </aside>
    <main class="content">
      <div class="stats">
        <div class="stat"><div class="label">Tool</div><div class="value" id="statTool">-</div></div>
        <div class="stat"><div class="label">Events</div><div class="value" id="statEvents">0</div></div>
        <div class="stat"><div class="label">Hook events</div><div class="value" id="statHooks">0</div></div>
        <div class="stat"><div class="label">Important</div><div class="value" id="statImportant">0</div></div>
        <div class="stat"><div class="label">Exit code</div><div class="value" id="statExit">-</div></div>
      </div>

      <section class="panel" style="margin-bottom: 16px;">
        <h2>Permalink</h2>
        <div class="toolbar">
          <input id="permalinkInput" readonly style="flex:1; min-width: 320px;">
          <button id="copyPermalinkBtn" class="chip important">Copy</button>
        </div>
        <div class="toolbar">
          <button id="exportCsvBtn" class="chip">Export CSV</button>
          <button id="exportMdBtn" class="chip">Export Markdown</button>
        </div>
        <div class="toolbar">
          <button id="refreshNowBtn" class="chip">Refresh now</button>
          <label class="chip"><input type="checkbox" id="autoRefreshCheckbox" style="margin-right:6px;">auto refresh</label>
          <select id="refreshIntervalSelect">
            <option value="5">5s</option>
            <option value="15" selected>15s</option>
            <option value="30">30s</option>
            <option value="60">60s</option>
          </select>
          <span id="refreshMeta" class="muted"></span>
        </div>
      </section>

      <div class="muted" id="runMeta" style="margin-bottom: 12px;"></div>

      <div class="two-col">
        <section class="panel">
          <h2>Lineage</h2>
          <h4>Tree</h4>
          <div id="lineageTree" class="tree"></div>
          <h4>Quick sets</h4>
          <h3>Product sessions</h3>
          <div class="list" id="lineageSessions"></div>
          <h3>Parent sessions</h3>
          <div class="list" id="lineageParents"></div>
          <h3>Child sessions</h3>
          <div class="list" id="lineageChildren"></div>
          <h3>Child agents</h3>
          <div class="list" id="lineageAgents"></div>
          <h3>Focused node</h3>
          <div class="list" id="lineageFocus"></div>
        </section>

        <section class="panel">
          <h2>Compare runs</h2>
          <div class="toolbar">
            <select id="compareRunSelect"></select>
          </div>
          <div id="compareSummary" class="compare-grid"></div>
        </section>
      </div>

      <section class="panel" style="margin-bottom: 16px;">
        <h2>Selected event</h2>
        <div id="eventDetail" class="muted">Select an event row.</div>
      </section>

      <section class="panel">
        <h2>Event timeline</h2>
        <table>
          <thead>
            <tr>
              <th>time</th>
              <th>product</th>
              <th>raw type</th>
              <th>category</th>
              <th>status</th>
              <th>session</th>
              <th>entity</th>
              <th>summary</th>
            </tr>
          </thead>
          <tbody id="eventBody"></tbody>
        </table>
      </section>
    </main>
  </div>
  <script id="payload" type="application/json">__PAYLOAD_JSON__</script>
  <script>
    let payload = JSON.parse(document.getElementById('payload').textContent);
    const state = {
      toolFilter: 'all',
      search: '',
      status: payload.filters?.status || 'all',
      rawEventTypes: payload.filters?.raw_event_types || [],
      productSessionId: payload.filters?.product_session_id || 'all',
      selectedAgentId: '',
      since: payload.filters?.since ? payload.filters.since.slice(0, 16) : '',
      until: payload.filters?.until ? payload.filters.until.slice(0, 16) : '',
      importantOnly: Boolean(payload.filters?.important_only),
      selectedRunId: payload.runs[0]?.run_id || null,
      compareRunId: '',
      selectedEventIndex: 0,
      autoRefreshEnabled: false,
      autoRefreshIntervalSec: 15,
      lastRefreshAt: null,
    };

    const runListEl = document.getElementById('runList');
    const eventBodyEl = document.getElementById('eventBody');
    const toolFilterEl = document.getElementById('toolFilter');
    const searchInputEl = document.getElementById('searchInput');
    const compareRunSelectEl = document.getElementById('compareRunSelect');
    const eventDetailEl = document.getElementById('eventDetail');
    const statusFilterEl = document.getElementById('statusFilter');
    const sessionFilterEl = document.getElementById('sessionFilter');
    const rawTypeFilterEl = document.getElementById('rawTypeFilter');
    const sinceInputEl = document.getElementById('sinceInput');
    const untilInputEl = document.getElementById('untilInput');
    const importantOnlyCheckboxEl = document.getElementById('importantOnlyCheckbox');
    const permalinkInputEl = document.getElementById('permalinkInput');
    const copyPermalinkBtnEl = document.getElementById('copyPermalinkBtn');
    const exportCsvBtnEl = document.getElementById('exportCsvBtn');
    const exportMdBtnEl = document.getElementById('exportMdBtn');
    const refreshNowBtnEl = document.getElementById('refreshNowBtn');
    const autoRefreshCheckboxEl = document.getElementById('autoRefreshCheckbox');
    const refreshIntervalSelectEl = document.getElementById('refreshIntervalSelect');
    const refreshMetaEl = document.getElementById('refreshMeta');
    let refreshTimer = null;

    function renderHeaderMeta() {
      document.getElementById('generatedAt').textContent = `generated_at: ${payload.generated_at}`;
      document.getElementById('runCount').textContent = `runs: ${payload.run_count}`;
      document.getElementById('sourceMeta').textContent = `source: ${payload.source}`;
      const activeFilters = Object.entries(payload.filters || {}).filter(([_, v]) => Array.isArray(v) ? v.length : Boolean(v));
      document.getElementById('filterMeta').textContent =
        activeFilters.length ? `filters: ${activeFilters.map(([k,v]) => `${k}=${Array.isArray(v) ? v.join('|') : v}`).join(', ')}` : 'filters: none';
      const serverMode = window.location.protocol.startsWith('http');
      const refreshState = serverMode
        ? `server mode · last refresh: ${state.lastRefreshAt || 'initial'}`
        : 'static file mode';
      refreshMetaEl.textContent = refreshState;
      refreshNowBtnEl.disabled = !serverMode;
      autoRefreshCheckboxEl.disabled = !serverMode;
      refreshIntervalSelectEl.disabled = !serverMode;
      autoRefreshCheckboxEl.checked = state.autoRefreshEnabled && serverMode;
      refreshIntervalSelectEl.value = String(state.autoRefreshIntervalSec);
    }

    function readStateFromHash() {
      const raw = window.location.hash.replace(/^#/, '');
      if (!raw) return;
      const params = new URLSearchParams(raw);
      if (params.get('tool')) state.toolFilter = params.get('tool');
      if (params.get('search')) state.search = params.get('search');
      if (params.get('status')) state.status = params.get('status');
      if (params.get('session')) state.productSessionId = params.get('session');
      if (params.get('agent')) state.selectedAgentId = params.get('agent');
      if (params.get('since')) state.since = params.get('since');
      if (params.get('until')) state.until = params.get('until');
      if (params.get('importantOnly')) state.importantOnly = params.get('importantOnly') === '1';
      if (params.get('run')) state.selectedRunId = params.get('run');
      if (params.get('compare')) state.compareRunId = params.get('compare');
      if (params.get('raw')) state.rawEventTypes = params.get('raw').split(',').filter(Boolean);
    }

    function writeStateToHash() {
      const params = new URLSearchParams();
      if (state.toolFilter && state.toolFilter !== 'all') params.set('tool', state.toolFilter);
      if (state.search) params.set('search', state.search);
      if (state.status && state.status !== 'all') params.set('status', state.status);
      if (state.productSessionId && state.productSessionId !== 'all') params.set('session', state.productSessionId);
      if (state.selectedAgentId) params.set('agent', state.selectedAgentId);
      if (state.since) params.set('since', state.since);
      if (state.until) params.set('until', state.until);
      if (state.importantOnly) params.set('importantOnly', '1');
      if (state.selectedRunId) params.set('run', state.selectedRunId);
      if (state.compareRunId) params.set('compare', state.compareRunId);
      if (state.rawEventTypes.length) params.set('raw', state.rawEventTypes.join(','));
      const url = new URL(window.location.href);
      const hash = params.toString();
      history.replaceState(null, '', `${url.pathname}${url.search}${hash ? '#' + hash : ''}`);
      permalinkInputEl.value = window.location.href;
    }

    function buildServerQuery() {
      const params = new URLSearchParams();
      if (state.toolFilter && state.toolFilter !== 'all') params.set('tool', state.toolFilter);
      if (state.status && state.status !== 'all') params.set('status', state.status);
      if (state.productSessionId && state.productSessionId !== 'all') params.set('product_session_id', state.productSessionId);
      if (state.rawEventTypes.length) {
        state.rawEventTypes.forEach((value) => params.append('raw_event_type', value));
      }
      if (state.since) params.set('since', state.since);
      if (state.until) params.set('until', state.until);
      if (state.importantOnly) params.set('important_only', '1');
      return params.toString();
    }

    async function refreshPayload() {
      if (!window.location.protocol.startsWith('http')) return;
      const qs = buildServerQuery();
      const url = `/api/payload${qs ? '?' + qs : ''}`;
      const response = await fetch(url, { cache: 'no-store' });
      if (!response.ok) throw new Error(`refresh failed: ${response.status}`);
      payload = await response.json();
      state.lastRefreshAt = new Date().toISOString();
      render();
    }

    function scheduleAutoRefresh() {
      if (refreshTimer) {
        clearInterval(refreshTimer);
        refreshTimer = null;
      }
      if (!state.autoRefreshEnabled || !window.location.protocol.startsWith('http')) return;
      refreshTimer = setInterval(() => {
        refreshPayload().catch((err) => {
          refreshMetaEl.textContent = `refresh error: ${err.message}`;
        });
      }, state.autoRefreshIntervalSec * 1000);
    }

    function currentFiltersSummary() {
      const parts = [];
      if (state.toolFilter !== 'all') parts.push(`tool=${state.toolFilter}`);
      if (state.search) parts.push(`search=${state.search}`);
      if (state.status !== 'all') parts.push(`status=${state.status}`);
      if (state.productSessionId !== 'all') parts.push(`session=${state.productSessionId}`);
      if (state.selectedAgentId) parts.push(`agent=${state.selectedAgentId}`);
      if (state.rawEventTypes.length) parts.push(`raw=${state.rawEventTypes.join('|')}`);
      if (state.since) parts.push(`since=${state.since}`);
      if (state.until) parts.push(`until=${state.until}`);
      if (state.importantOnly) parts.push('important_only=1');
      return parts.length ? parts.join(', ') : 'none';
    }

    function exportRuns() {
      return filteredRuns();
    }

    function safeFilenamePart(value) {
      return String(value || 'all')
        .replace(/[^a-zA-Z0-9._-]+/g, '-')
        .replace(/-+/g, '-')
        .replace(/^-|-$/g, '')
        .slice(0, 60) || 'all';
    }

    function exportFilename(ext) {
      const parts = [
        'agent-monitor',
        safeFilenamePart(state.toolFilter),
        safeFilenamePart(state.status),
        state.rawEventTypes.length ? safeFilenamePart(state.rawEventTypes.join('-')) : 'all-events',
        state.importantOnly ? 'important' : 'all',
      ];
      return `${parts.join('_')}.${ext}`;
    }

    function csvEscape(value) {
      const text = String(value ?? '');
      if (/[",\n]/.test(text)) return `"${text.replaceAll('"', '""')}"`;
      return text;
    }

    function downloadText(filename, content, mimeType) {
      const blob = new Blob([content], { type: mimeType });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }

    function buildCsvExport() {
      const runs = exportRuns();
      const header = [
        'run_id','tool','monitor_session_id','normalized_at','product','raw_event_type',
        'category','action','status','product_session_id','parent_product_session_id',
        'entity_kind','entity_id','summary'
      ];
      const lines = [header.join(',')];
      runs.forEach((run) => {
        run.events.forEach((event) => {
          const row = [
            run.run_id,
            run.tool,
            run.monitor_session_id,
            event.normalized_at,
            event.product,
            event.raw_event_type,
            event.category,
            event.action,
            event.status,
            event.session?.product_session_id || '',
            event.session?.parent_product_session_id || '',
            event.entity?.kind || '',
            event.entity?.id || '',
            event.summary || '',
          ].map(csvEscape);
          lines.push(row.join(','));
        });
      });
      return lines.join('\n');
    }

    function buildMarkdownExport() {
      const runs = exportRuns();
      const lines = [];
      lines.push('# Agent Monitor Export');
      lines.push('');
      lines.push(`- generated_at: ${payload.generated_at}`);
      lines.push(`- source: ${payload.source}`);
      lines.push(`- filters: ${currentFiltersSummary()}`);
      lines.push(`- run_count: ${runs.length}`);
      lines.push('');
      lines.push('## Runs');
      lines.push('');
      lines.push('| run_id | tool | events | hooks | important | started_at | exit |');
      lines.push('|---|---|---:|---:|---:|---|---:|');
      runs.forEach((run) => {
        lines.push(`| ${run.run_id} | ${run.tool} | ${run.event_count} | ${run.hook_event_count} | ${run.important_count} | ${run.started_at || ''} | ${run.exit_code} |`);
      });
      runs.forEach((run) => {
        lines.push('');
        lines.push(`## ${run.run_id}`);
        lines.push('');
        lines.push(`- tool: ${run.tool}`);
        lines.push(`- monitor_session_id: ${run.monitor_session_id}`);
        lines.push(`- cwd: ${run.cwd}`);
        lines.push(`- lineage child agents: ${(run.lineage.child_agent_ids || []).join(', ') || '-'}`);
        lines.push(`- lineage child sessions: ${(run.lineage.child_product_session_ids || []).join(', ') || '-'}`);
        lines.push('');
        lines.push('| time | raw_event_type | category | status | session | entity | summary |');
        lines.push('|---|---|---|---|---|---|---|');
        run.events.forEach((event) => {
          const entity = event.entity?.id ? `${event.entity.kind}:${event.entity.id}` : (event.entity?.kind || '');
          lines.push(`| ${String(event.normalized_at || '').replaceAll('|','\\|')} | ${String(event.raw_event_type || '').replaceAll('|','\\|')} | ${String(event.category || '').replaceAll('|','\\|')} | ${String(event.status || '').replaceAll('|','\\|')} | ${String(event.session?.product_session_id || '').replaceAll('|','\\|')} | ${String(entity).replaceAll('|','\\|')} | ${String(event.summary || '').replaceAll('|','\\|')} |`);
        });
      });
      return lines.join('\n');
    }

    function escapeHtml(value) {
      return String(value)
        .replaceAll('&', '&amp;')
        .replaceAll('<', '&lt;')
        .replaceAll('>', '&gt;');
    }

    function normalizeInputDate(value, end=false) {
      if (!value) return null;
      return end ? `${value}:59.999+00:00` : `${value}:00+00:00`;
    }

    function eventMatchesClientFilters(event) {
      if (state.rawEventTypes.length && !state.rawEventTypes.includes(event.raw_event_type)) return false;
      if (state.status !== 'all' && event.status !== state.status) return false;
      if (state.productSessionId !== 'all' && event.session?.product_session_id !== state.productSessionId) return false;
      if (state.selectedAgentId) {
        const entityId = event.entity?.id || '';
        const actorId = event.actor?.agent_id || '';
        const childAgents = event.lineage?.child_agent_ids || [];
        if (entityId !== state.selectedAgentId && actorId !== state.selectedAgentId && !childAgents.includes(state.selectedAgentId)) {
          return false;
        }
      }
      if (state.importantOnly && !event.is_important) return false;
      const since = normalizeInputDate(state.since, false);
      const until = normalizeInputDate(state.until, true);
      const eventTs = event.normalized_at ? Date.parse(event.normalized_at) : null;
      if (since && eventTs != null && eventTs < Date.parse(since)) return false;
      if (until && eventTs != null && eventTs > Date.parse(until)) return false;
      return true;
    }

    function computeLineage(events) {
      const sessions = new Set();
      const parents = new Set();
      const childSessions = new Set();
      const childAgents = new Set();
      events.forEach((event) => {
        if (event.session?.product_session_id) sessions.add(event.session.product_session_id);
        if (event.session?.parent_product_session_id) parents.add(event.session.parent_product_session_id);
        (event.lineage?.child_product_session_ids || []).forEach((v) => childSessions.add(v));
        (event.lineage?.child_agent_ids || []).forEach((v) => childAgents.add(v));
      });
      return {
        product_session_ids: Array.from(sessions).sort(),
        parent_product_session_ids: Array.from(parents).sort(),
        child_product_session_ids: Array.from(childSessions).sort(),
        child_agent_ids: Array.from(childAgents).sort(),
      };
    }

    function deriveRun(run) {
      const visibleEvents = (run.events || []).filter((event) => eventMatchesClientFilters(event));
      const rawEventTypes = {};
      const statusCounts = {};
      let importantCount = 0;
      visibleEvents.forEach((event) => {
        rawEventTypes[event.raw_event_type] = (rawEventTypes[event.raw_event_type] || 0) + 1;
        statusCounts[event.status] = (statusCounts[event.status] || 0) + 1;
        if (event.is_important) importantCount += 1;
      });
      return {
        ...run,
        events: visibleEvents,
        event_count: visibleEvents.length,
        hook_event_count: visibleEvents.filter((e) => e.surface === 'claude_hook_json').length,
        normalized_count: visibleEvents.filter((e) => e.surface !== 'claude_hook_json').length,
        important_count: importantCount,
        raw_event_types: rawEventTypes,
        status_counts: statusCounts,
        lineage: computeLineage(visibleEvents),
      };
    }

    function filteredRuns() {
      return payload.runs
        .filter((run) => {
          if (state.toolFilter !== 'all' && run.tool !== state.toolFilter) return false;
          if (!state.search) return true;
          const haystack = JSON.stringify(run).toLowerCase();
          return haystack.includes(state.search.toLowerCase());
        })
        .map((run) => deriveRun(run))
        .filter((run) => run.events.length > 0 || (!state.rawEventTypes.length && state.status === 'all' && !state.since && !state.until && !state.importantOnly));
    }

    function selectedRun(runs) {
      return runs.find((run) => run.run_id === state.selectedRunId) || runs[0] || null;
    }

    function compareRun(runs) {
      if (!state.compareRunId) return null;
      return runs.find((run) => run.run_id === state.compareRunId) || null;
    }

    function renderToolFilter() {
      toolFilterEl.innerHTML = '';
      const allOption = document.createElement('option');
      allOption.value = 'all';
      allOption.textContent = 'All tools';
      toolFilterEl.appendChild(allOption);
      payload.tools.forEach((tool) => {
        const option = document.createElement('option');
        option.value = tool;
        option.textContent = tool;
        toolFilterEl.appendChild(option);
      });
      toolFilterEl.value = state.toolFilter;
      statusFilterEl.innerHTML = '';
      const statusAll = document.createElement('option');
      statusAll.value = 'all';
      statusAll.textContent = 'All status';
      statusFilterEl.appendChild(statusAll);
      (payload.status_values_available || []).forEach((value) => {
        const option = document.createElement('option');
        option.value = value;
        option.textContent = value;
        statusFilterEl.appendChild(option);
      });
      statusFilterEl.value = state.status;

      sessionFilterEl.innerHTML = '';
      const sessionAll = document.createElement('option');
      sessionAll.value = 'all';
      sessionAll.textContent = 'All sessions';
      sessionFilterEl.appendChild(sessionAll);
      (payload.product_session_ids_available || []).forEach((value) => {
        const option = document.createElement('option');
        option.value = value;
        option.textContent = value;
        sessionFilterEl.appendChild(option);
      });
      sessionFilterEl.value = state.productSessionId;

      rawTypeFilterEl.innerHTML = '';
      (payload.raw_event_types_available || []).forEach((value) => {
        const option = document.createElement('option');
        option.value = value;
        option.textContent = value;
        option.selected = state.rawEventTypes.includes(value);
        rawTypeFilterEl.appendChild(option);
      });

      sinceInputEl.value = state.since;
      untilInputEl.value = state.until;
      importantOnlyCheckboxEl.checked = state.importantOnly;
      searchInputEl.value = state.search;
    }

    function chip(label, important=false) {
      return `<span class="chip${important ? ' important' : ''}">${escapeHtml(label)}</span>`;
    }

    function renderRuns() {
      const runs = filteredRuns();
      runListEl.innerHTML = '';
      const current = selectedRun(runs);
      if (current) state.selectedRunId = current.run_id;
      runs.forEach((run) => {
        const card = document.createElement('div');
        card.className = 'run-card' + (run.run_id === state.selectedRunId ? ' active' : '');
        const lineageChip = run.lineage.child_agent_ids.length || run.lineage.child_product_session_ids.length;
        card.innerHTML = `
          <div class="title">
            <span>${escapeHtml(run.tool)}</span>
            <span class="muted mono">${escapeHtml(run.exit_code)}</span>
          </div>
          <div class="sub mono">${escapeHtml(run.monitor_session_id || '')}</div>
          <div class="sub">${escapeHtml(run.started_at || '')}</div>
          <div class="chips">
            ${chip(`events ${run.event_count}`)}
            ${chip(`hooks ${run.hook_event_count}`)}
            ${chip(`important ${run.important_count}`, run.important_count > 0)}
            ${lineageChip ? chip(`lineage ${lineageChip}`, true) : ''}
          </div>
        `;
        card.onclick = () => {
          state.selectedRunId = run.run_id;
          state.selectedEventIndex = 0;
          render();
        };
        runListEl.appendChild(card);
      });
    }

    function renderStats(run) {
      document.getElementById('statTool').textContent = run ? run.tool : '-';
      document.getElementById('statEvents').textContent = run ? String(run.event_count) : '0';
      document.getElementById('statHooks').textContent = run ? String(run.hook_event_count) : '0';
      document.getElementById('statImportant').textContent = run ? String(run.important_count) : '0';
      document.getElementById('statExit').textContent = run ? String(run.exit_code) : '-';
      document.getElementById('runMeta').textContent = run
        ? `cwd: ${run.cwd} · run_dir: ${run.run_dir}`
        : 'No matching runs';
    }

    function renderLineage(run) {
      const targets = {
        lineageSessions: run?.lineage.product_session_ids || [],
        lineageParents: run?.lineage.parent_product_session_ids || [],
        lineageChildren: run?.lineage.child_product_session_ids || [],
        lineageAgents: run?.lineage.child_agent_ids || [],
      };
      Object.entries(targets).forEach(([id, values]) => {
        const el = document.getElementById(id);
        el.innerHTML = values.length ? values.map((value) => clickableChip(value, id === 'lineageAgents' ? 'agent' : 'session')).join('') : '<span class="muted">-</span>';
      });
      renderLineageFocus();
      renderLineageTree(run);
    }

    function clickableChip(value, kind) {
      return `<button class="chip important" data-kind="${kind}" data-value="${escapeHtml(value)}">${escapeHtml(value)}</button>`;
    }

    function renderLineageFocus() {
      const el = document.getElementById('lineageFocus');
      const chips = [];
      if (state.productSessionId !== 'all') chips.push(chip(`session ${state.productSessionId}`, true));
      if (state.selectedAgentId) chips.push(chip(`agent ${state.selectedAgentId}`, true));
      if (!chips.length) {
        el.innerHTML = '<span class="muted">none</span>';
        return;
      }
      el.innerHTML = chips.join('') + ' <button class="chip" id="clearLineageFocusBtn">clear</button>';
      const btn = document.getElementById('clearLineageFocusBtn');
      if (btn) {
        btn.onclick = () => {
          state.productSessionId = 'all';
          state.selectedAgentId = '';
          state.selectedRunId = null;
          state.compareRunId = '';
          render();
        };
      }
    }

    function renderLineageTree(run) {
      const el = document.getElementById('lineageTree');
      if (!run) {
        el.innerHTML = '<span class="muted">-</span>';
        return;
      }
      const monitorId = run.monitor_session_id || 'unknown-monitor-session';
      const sessionNodes = new Set(run.lineage.product_session_ids || []);
      const parentMap = new Map();
      const childMap = new Map();
      const childAgents = new Map();

      function ensureList(map, key) {
        if (!map.has(key)) map.set(key, []);
        return map.get(key);
      }

      (run.events || []).forEach((event) => {
        const session = event.session?.product_session_id;
        const parent = event.session?.parent_product_session_id;
        if (session) sessionNodes.add(session);
        if (session && parent) {
          parentMap.set(session, parent);
          ensureList(childMap, parent).push(session);
        }
        if (session && event.lineage?.child_product_session_ids?.length) {
          event.lineage.child_product_session_ids.forEach((child) => {
            sessionNodes.add(child);
            parentMap.set(child, session);
            ensureList(childMap, session).push(child);
          });
        }
        if (session && event.lineage?.child_agent_ids?.length) {
          event.lineage.child_agent_ids.forEach((agentId) => ensureList(childAgents, session).push(agentId));
        }
      });

      const roots = Array.from(sessionNodes).filter((session) => !parentMap.get(session));
      const seen = new Set();

      function uniq(values) {
        return Array.from(new Set(values || []));
      }

      function renderSession(sessionId, cssClass='node-session') {
        if (seen.has(sessionId)) return '';
        seen.add(sessionId);
        const childSessions = uniq(childMap.get(sessionId));
        const agents = uniq(childAgents.get(sessionId));
        const childHtml = [];
        childSessions.forEach((child) => {
          childHtml.push(`<li><button class="node-child-session tree-node-btn" data-kind="session" data-value="${escapeHtml(child)}">session:${escapeHtml(child)}</button>${renderSession(child, 'node-child-session')}</li>`);
        });
        agents.forEach((agentId) => {
          childHtml.push(`<li><button class="node-agent tree-node-btn" data-kind="agent" data-value="${escapeHtml(agentId)}">agent:${escapeHtml(agentId)}</button></li>`);
        });
        return childHtml.length ? `<ul>${childHtml.join('')}</ul>` : '';
      }

      const rootChildren = roots.length ? roots : Array.from(sessionNodes);
      const rootHtml = rootChildren.map((sessionId) => {
        const parentTag = (run.lineage.parent_product_session_ids || []).includes(sessionId) ? ' node-parent' : '';
        return `<li><button class="node-session${parentTag} tree-node-btn" data-kind="session" data-value="${escapeHtml(sessionId)}">session:${escapeHtml(sessionId)}</button>${renderSession(sessionId)}</li>`;
      }).join('');
      el.innerHTML = `<div class="node-root">monitor:${escapeHtml(monitorId)}</div>${rootHtml ? `<ul>${rootHtml}</ul>` : ''}`;
      el.querySelectorAll('.tree-node-btn').forEach((node) => {
        node.addEventListener('click', () => {
          const kind = node.getAttribute('data-kind');
          const value = node.getAttribute('data-value');
          if (kind === 'session') {
            state.productSessionId = value;
            state.selectedAgentId = '';
          } else if (kind === 'agent') {
            state.selectedAgentId = value;
          }
          state.selectedRunId = null;
          state.compareRunId = '';
          render();
        });
      });
    }

    function renderCompareOptions(runs, current) {
      compareRunSelectEl.innerHTML = '<option value="">No compare</option>';
      runs.filter((run) => !current || run.run_id !== current.run_id).forEach((run) => {
        const option = document.createElement('option');
        option.value = run.run_id;
        option.textContent = `${run.tool} · ${run.monitor_session_id}`;
        compareRunSelectEl.appendChild(option);
      });
      compareRunSelectEl.value = state.compareRunId;
    }

    function compareSection(title, body) {
      return `<div class="compare-box"><h4>${escapeHtml(title)}</h4>${body}</div>`;
    }

    function renderCompare(run, other) {
      const el = document.getElementById('compareSummary');
      if (!run) {
        el.innerHTML = '';
        return;
      }
      if (!other) {
        el.innerHTML = compareSection('Current run', `
          <div class="muted">Select another run to compare.</div>
          <div class="list">${Object.entries(run.raw_event_types).map(([k, v]) => chip(`${k} (${v})`, IMPORTANT_TYPES.has(k))).join('')}</div>
        `);
        return;
      }
      const keys = new Set([...Object.keys(run.raw_event_types), ...Object.keys(other.raw_event_types)]);
      const deltas = Array.from(keys)
        .map((key) => ({ key, a: run.raw_event_types[key] || 0, b: other.raw_event_types[key] || 0 }))
        .filter((row) => row.a !== row.b)
        .sort((x, y) => Math.abs(y.a - y.b) - Math.abs(x.a - x.b));

      el.innerHTML = [
        compareSection('Run A', `
          <div class="mono">${escapeHtml(run.monitor_session_id)}</div>
          <div class="muted">events ${run.event_count} · hooks ${run.hook_event_count} · important ${run.important_count}</div>
        `),
        compareSection('Run B', `
          <div class="mono">${escapeHtml(other.monitor_session_id)}</div>
          <div class="muted">events ${other.event_count} · hooks ${other.hook_event_count} · important ${other.important_count}</div>
        `),
        compareSection('Lineage delta', `
          <div class="muted">A child agents: ${escapeHtml(run.lineage.child_agent_ids.join(', ') || '-')}</div>
          <div class="muted">B child agents: ${escapeHtml(other.lineage.child_agent_ids.join(', ') || '-')}</div>
          <div class="muted">A child sessions: ${escapeHtml(run.lineage.child_product_session_ids.join(', ') || '-')}</div>
          <div class="muted">B child sessions: ${escapeHtml(other.lineage.child_product_session_ids.join(', ') || '-')}</div>
        `),
        compareSection('Event type delta', deltas.length
          ? `<div class="list">${deltas.slice(0, 20).map((row) => chip(`${row.key}: ${row.a} vs ${row.b}`, IMPORTANT_TYPES.has(row.key))).join('')}</div>`
          : '<div class="muted">No delta</div>')
      ].join('');
    }

    const IMPORTANT_TYPES = new Set([
      'SubagentStart', 'SubagentStop', 'db.thread_spawn_edge', 'db.thread', 'thread.started', 'turn.started', 'turn.completed', 'turn.failed', 'SessionStart', 'SessionEnd', 'TaskCreated', 'TaskCompleted'
    ]);

    function renderEvents(run) {
      eventBodyEl.innerHTML = '';
      if (!run) {
        eventDetailEl.innerHTML = '<span class="muted">Select an event row.</span>';
        return;
      }
      if (state.selectedEventIndex == null || state.selectedEventIndex >= run.events.length) {
        state.selectedEventIndex = 0;
      }
      run.events.forEach((event, index) => {
        const tr = document.createElement('tr');
        if (event.is_important) tr.className = 'important';
        if (index === state.selectedEventIndex) tr.className += (tr.className ? ' ' : '') + 'selected';
        const session = event.session?.product_session_id || '-';
        const entity = event.entity?.id
          ? `${event.entity.kind}:${event.entity.id}`
          : (event.entity?.kind || '-');
        const raw = JSON.stringify(event.raw, null, 2);
        const lineageBits = [];
        if (event.lineage?.child_product_session_ids?.length) {
          lineageBits.push(`child sessions: ${event.lineage.child_product_session_ids.join(', ')}`);
        }
        if (event.lineage?.child_agent_ids?.length) {
          lineageBits.push(`child agents: ${event.lineage.child_agent_ids.join(', ')}`);
        }
        tr.innerHTML = `
          <td class="mono">${escapeHtml(event.normalized_at || '')}</td>
          <td>${escapeHtml(event.product || '')}</td>
          <td>${IMPORTANT_TYPES.has(event.raw_event_type) ? chip(event.raw_event_type, true) : escapeHtml(event.raw_event_type)}</td>
          <td>${escapeHtml(event.category || '')}</td>
          <td class="status-${escapeHtml(event.status || 'unknown')}">${escapeHtml(event.status || '')}</td>
          <td class="mono">${escapeHtml(session)}</td>
          <td class="mono">${escapeHtml(entity)}</td>
          <td>
            <div>${escapeHtml(event.summary || '')}</div>
            ${lineageBits.length ? `<div class="muted">${escapeHtml(lineageBits.join(' · '))}</div>` : ''}
            <details>
              <summary>raw</summary>
              <pre>${escapeHtml(raw)}</pre>
            </details>
          </td>
        `;
        tr.onclick = () => {
          state.selectedEventIndex = index;
          renderEvents(run);
        };
        eventBodyEl.appendChild(tr);
      });
      renderEventDetail(run.events[state.selectedEventIndex]);
    }

    function renderEventDetail(event) {
      if (!event) {
        eventDetailEl.innerHTML = '<span class="muted">Select an event row.</span>';
        return;
      }
      const dataJson = JSON.stringify(event.data || {}, null, 2);
      const rawJson = JSON.stringify(event.raw || {}, null, 2);
      eventDetailEl.innerHTML = `
        <div><strong>${escapeHtml(event.summary || '')}</strong></div>
        <div class="muted" style="margin-top:6px;">
          ${escapeHtml(event.product || '')} · ${escapeHtml(event.raw_event_type || '')} · ${escapeHtml(event.status || '')}
        </div>
        <div class="two-col" style="margin-top:12px;">
          <div>
            <h4>Context</h4>
            <pre>${escapeHtml(JSON.stringify(event.context || {}, null, 2))}</pre>
          </div>
          <div>
            <h4>Lineage</h4>
            <pre>${escapeHtml(JSON.stringify(event.lineage || {}, null, 2))}</pre>
          </div>
        </div>
        <div class="two-col" style="margin-top:12px;">
          <div>
            <h4>Data</h4>
            <pre>${escapeHtml(dataJson)}</pre>
          </div>
          <div>
            <h4>Raw</h4>
            <pre>${escapeHtml(rawJson)}</pre>
          </div>
        </div>
      `;
    }

    function render() {
      renderHeaderMeta();
      const runs = filteredRuns();
      const run = selectedRun(runs);
      renderToolFilter();
      renderRuns();
      renderStats(run);
      renderLineage(run);
      renderCompareOptions(runs, run);
      renderCompare(run, compareRun(runs));
      renderEvents(run);
      writeStateToHash();
    }

    toolFilterEl.addEventListener('change', (e) => {
      state.toolFilter = e.target.value;
      state.selectedRunId = null;
      state.compareRunId = '';
      render();
    });

    searchInputEl.addEventListener('input', (e) => {
      state.search = e.target.value;
      state.selectedRunId = null;
      state.compareRunId = '';
      render();
    });

    statusFilterEl.addEventListener('change', (e) => {
      state.status = e.target.value;
      state.selectedRunId = null;
      state.compareRunId = '';
      render();
    });

    sessionFilterEl.addEventListener('change', (e) => {
      state.productSessionId = e.target.value;
      state.selectedAgentId = '';
      state.selectedRunId = null;
      state.compareRunId = '';
      render();
    });

    rawTypeFilterEl.addEventListener('change', () => {
      state.rawEventTypes = Array.from(rawTypeFilterEl.selectedOptions).map((o) => o.value);
      state.selectedRunId = null;
      state.compareRunId = '';
      render();
    });

    sinceInputEl.addEventListener('change', (e) => {
      state.since = e.target.value;
      state.selectedRunId = null;
      state.compareRunId = '';
      render();
    });

    untilInputEl.addEventListener('change', (e) => {
      state.until = e.target.value;
      state.selectedRunId = null;
      state.compareRunId = '';
      render();
    });

    importantOnlyCheckboxEl.addEventListener('change', (e) => {
      state.importantOnly = e.target.checked;
      state.selectedRunId = null;
      state.compareRunId = '';
      render();
    });

    compareRunSelectEl.addEventListener('change', (e) => {
      state.compareRunId = e.target.value;
      render();
    });

    copyPermalinkBtnEl.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(permalinkInputEl.value);
        copyPermalinkBtnEl.textContent = 'Copied';
        setTimeout(() => { copyPermalinkBtnEl.textContent = 'Copy'; }, 1000);
      } catch (_) {
        permalinkInputEl.select();
      }
    });

    refreshNowBtnEl.addEventListener('click', () => {
      refreshPayload().catch((err) => {
        refreshMetaEl.textContent = `refresh error: ${err.message}`;
      });
    });

    autoRefreshCheckboxEl.addEventListener('change', (e) => {
      state.autoRefreshEnabled = e.target.checked;
      scheduleAutoRefresh();
      renderHeaderMeta();
    });

    refreshIntervalSelectEl.addEventListener('change', (e) => {
      state.autoRefreshIntervalSec = Number(e.target.value || '15');
      scheduleAutoRefresh();
      renderHeaderMeta();
    });

    exportCsvBtnEl.addEventListener('click', () => {
      downloadText(exportFilename('csv'), buildCsvExport(), 'text/csv;charset=utf-8');
    });

    exportMdBtnEl.addEventListener('click', () => {
      downloadText(exportFilename('md'), buildMarkdownExport(), 'text/markdown;charset=utf-8');
    });

    window.addEventListener('hashchange', () => {
      readStateFromHash();
      render();
    });

    readStateFromHash();
    renderHeaderMeta();
    scheduleAutoRefresh();
    render();
  </script>
</body>
</html>
"""


def build_html(payload: dict[str, Any]) -> str:
    payload_json = json.dumps(payload, ensure_ascii=False)
    html = HTML_TEMPLATE.replace("__PAYLOAD_JSON__", payload_json)
    return html.replace("{{", "{").replace("}}", "}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build standalone HTML timeline viewer from .monitor-runs")
    parser.add_argument("--runs-dir", default=str(Path.cwd() / ".monitor-runs"))
    parser.add_argument("--db")
    parser.add_argument("--output", default=str(Path.cwd() / "viewer" / "index.html"))
    parser.add_argument("--tool")
    parser.add_argument("--raw-event-type")
    parser.add_argument("--status")
    parser.add_argument("--product-session-id")
    parser.add_argument("--since")
    parser.add_argument("--until")
    parser.add_argument("--important-only", action="store_true")
    args = parser.parse_args()

    runs_dir = Path(args.runs_dir)
    db_path = Path(args.db) if args.db else None
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    payload = build_payload(
        runs_dir=runs_dir,
        db_path=db_path,
        tool=args.tool,
        raw_event_type=args.raw_event_type,
        status=args.status,
        product_session_id=args.product_session_id,
        since=args.since,
        until=args.until,
        important_only=args.important_only,
    )
    html = build_html(payload)
    output_path.write_text(html, encoding="utf-8")
    print(json.dumps({"runs": payload["run_count"], "output": str(output_path)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
