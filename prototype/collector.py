#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = "0.1.0"


@dataclass
class CollectorState:
    codex_thread_id: str | None = None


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


def infer_category_from_codex_item(item_type: str) -> str:
    return {
        "agent_message": "message",
        "reasoning": "reasoning",
        "command_execution": "tool",
        "file_change": "file",
        "mcp_tool_call": "tool",
        "collab_tool_call": "agent",
        "web_search": "tool",
        "todo_list": "task",
        "error": "error",
    }.get(item_type, "unknown")


def normalize_codex(obj: dict[str, Any], state: CollectorState) -> dict[str, Any]:
    event_type = obj.get("type", "unknown")
    session_id = state.codex_thread_id
    category = "unknown"
    action = "unknown"
    status = "unknown"
    entity_id = None
    entity_kind = event_type
    summary = event_type
    data: dict[str, Any] = {}
    lineage = {
        "parent_agent_id": None,
        "child_product_session_ids": [],
        "child_agent_ids": [],
    }
    actor = {
        "agent_id": None,
        "agent_type": None,
        "agent_role": None,
        "agent_nickname": None,
    }
    context = {
        "turn_id": None,
        "tool_name": None,
        "process_id": None,
        "cwd": None,
        "model": None,
        "transcript_path": None,
        "permission_mode": None,
        "hook_event_name": None,
    }

    if event_type == "thread.started":
        session_id = obj.get("thread_id")
        state.codex_thread_id = session_id
        category = "session"
        action = "started"
        status = "completed"
        entity_id = session_id
        entity_kind = "thread"
        summary = f"Codex thread started: {session_id}"
    elif event_type == "turn.started":
        category = "turn"
        action = "started"
        status = "in_progress"
        entity_kind = "turn"
        summary = "Codex turn started"
    elif event_type == "turn.completed":
        category = "turn"
        action = "completed"
        status = "completed"
        entity_kind = "turn"
        data = obj.get("usage", {})
        summary = f"Codex turn completed ({data.get('output_tokens', 0)} output tokens)"
    elif event_type == "turn.failed":
        category = "turn"
        action = "failed"
        status = "failed"
        entity_kind = "turn"
        data = obj.get("error", {})
        summary = f"Codex turn failed: {compact_preview(data.get('message'))}"
    elif event_type.startswith("item."):
        item = obj.get("item", {})
        item_type = item.get("type", "unknown")
        entity_id = item.get("id")
        entity_kind = item_type
        category = infer_category_from_codex_item(item_type)
        action = event_type.split(".", 1)[1]
        status_value = item.get("status")
        status = {
            "in_progress": "in_progress",
            "completed": "completed",
            "failed": "failed",
            "declined": "declined",
        }.get(status_value, "completed" if action == "completed" else "in_progress" if action == "started" else "unknown")
        data = item
        if item_type == "agent_message":
            summary = f"Codex agent message: {compact_preview(item.get('text'))}"
        elif item_type == "command_execution":
            context["tool_name"] = "command_execution"
            summary = f"Codex command {action}: {compact_preview(item.get('command'))}"
        elif item_type == "mcp_tool_call":
            context["tool_name"] = item.get("tool")
            summary = f"Codex MCP tool {action}: {item.get('server')}::{item.get('tool')}"
        elif item_type == "collab_tool_call":
            context["tool_name"] = item.get("tool")
            lineage["child_product_session_ids"] = item.get("receiver_thread_ids", []) or []
            summary = f"Codex collab {item.get('tool')}: {len(lineage['child_product_session_ids'])} child thread(s)"
        elif item_type == "file_change":
            summary = f"Codex file change: {len(item.get('changes', []))} path(s)"
        elif item_type == "web_search":
            context["tool_name"] = "web_search"
            summary = f"Codex web search: {compact_preview(item.get('query'))}"
        else:
            summary = f"Codex item {action}: {item_type}"
    elif event_type == "error":
        category = "error"
        action = "observed"
        status = "failed"
        entity_kind = "stream_error"
        data = obj
        summary = f"Codex stream error: {compact_preview(obj.get('message'))}"

    return {
        "schema_version": SCHEMA_VERSION,
        "normalized_at": iso_now(),
        "product": "codex",
        "surface": "codex_exec_jsonl",
        "raw_event_type": event_type,
        "category": category,
        "action": action,
        "status": status,
        "session": {
            "monitor_session_id": None,
            "product_session_id": session_id,
            "parent_product_session_id": None,
        },
        "lineage": lineage,
        "entity": {
            "id": entity_id,
            "kind": entity_kind,
        },
        "actor": actor,
        "context": context,
        "summary": summary,
        "data": data if isinstance(data, dict) else {"value": data},
        "raw": obj,
    }


def normalize_claude_stream(obj: dict[str, Any], _: CollectorState) -> dict[str, Any]:
    event_type = obj.get("type", "unknown")
    subtype = obj.get("subtype")
    raw_event_type = f"{event_type}.{subtype}" if subtype else event_type
    session_id = obj.get("session_id")
    category = "unknown"
    action = "unknown"
    status = "unknown"
    entity_id = None
    entity_kind = raw_event_type
    summary = raw_event_type
    data: dict[str, Any] = {}
    lineage = {
        "parent_agent_id": None,
        "child_product_session_ids": [],
        "child_agent_ids": [],
    }
    actor = {
        "agent_id": None,
        "agent_type": None,
        "agent_role": None,
        "agent_nickname": None,
    }
    context = {
        "turn_id": None,
        "tool_name": None,
        "process_id": None,
        "cwd": obj.get("cwd"),
        "model": obj.get("model"),
        "transcript_path": None,
        "permission_mode": obj.get("permissionMode") or obj.get("permission_mode"),
        "hook_event_name": obj.get("hook_event"),
    }

    if event_type == "system" and subtype == "init":
        entity_kind = "session"
        category = "session"
        action = "started"
        status = "completed"
        data = {
            "tools": obj.get("tools", []),
            "mcp_servers": obj.get("mcp_servers", []),
            "claude_code_version": obj.get("claude_code_version"),
            "api_key_source": obj.get("apiKeySource"),
        }
        summary = f"Claude session initialized: {session_id}"
    elif event_type == "system" and subtype == "hook_started":
        hook_event = obj.get("hook_event")
        entity_id = obj.get("hook_id")
        entity_kind = "hook"
        category = "hook"
        action = "started"
        status = "in_progress"
        data = {
            "hook_id": obj.get("hook_id"),
            "hook_name": obj.get("hook_name"),
            "hook_event": hook_event,
            "uuid": obj.get("uuid"),
        }
        summary = f"Claude hook started: {hook_event}"
    elif event_type == "system" and subtype == "hook_response":
        hook_event = obj.get("hook_event")
        entity_id = obj.get("hook_id")
        entity_kind = "hook"
        category = "hook"
        action = "completed"
        status = "failed" if obj.get("outcome") == "failure" else "completed"
        data = {
            "hook_id": obj.get("hook_id"),
            "hook_name": obj.get("hook_name"),
            "hook_event": hook_event,
            "outcome": obj.get("outcome"),
            "exit_code": obj.get("exit_code"),
            "output_preview": compact_preview(obj.get("output")),
        }
        summary = f"Claude hook response: {hook_event} ({obj.get('outcome', 'unknown')})"
    elif event_type == "assistant":
        message = obj.get("message", {})
        content = message.get("content", [])
        text = " ".join(part.get("text", "") for part in content if part.get("type") == "text")
        entity_id = message.get("id")
        entity_kind = "assistant_message"
        category = "message"
        action = "output"
        status = "completed"
        context["model"] = message.get("model")
        data = {
            "role": message.get("role"),
            "stop_reason": message.get("stop_reason"),
            "usage": message.get("usage"),
        }
        summary = f"Claude assistant output: {compact_preview(text)}"
    elif event_type == "result":
        entity_kind = "result"
        category = "result"
        action = "completed"
        status = "failed" if obj.get("is_error") else "completed"
        data = {
            "subtype": obj.get("subtype"),
            "stop_reason": obj.get("stop_reason"),
            "duration_ms": obj.get("duration_ms"),
            "num_turns": obj.get("num_turns"),
            "total_cost_usd": obj.get("total_cost_usd"),
        }
        summary = f"Claude result: {obj.get('subtype') or obj.get('stop_reason') or 'completed'}"
    else:
        data = obj
        summary = f"Claude event: {raw_event_type}"

    return {
        "schema_version": SCHEMA_VERSION,
        "normalized_at": iso_now(),
        "product": "claude",
        "surface": "claude_stream_json",
        "raw_event_type": raw_event_type,
        "category": category,
        "action": action,
        "status": status,
        "session": {
            "monitor_session_id": None,
            "product_session_id": session_id,
            "parent_product_session_id": None,
        },
        "lineage": lineage,
        "entity": {
            "id": entity_id,
            "kind": entity_kind,
        },
        "actor": actor,
        "context": context,
        "summary": summary,
        "data": data,
        "raw": obj,
    }


def normalize_claude_hook(obj: dict[str, Any], _: CollectorState) -> dict[str, Any]:
    hook_event = obj.get("hook_event_name", "unknown")
    session_id = obj.get("session_id")
    category = "hook"
    action = "observed"
    status = "completed"
    entity_id = None
    entity_kind = "hook_event"
    lineage = {
        "parent_agent_id": None,
        "child_product_session_ids": [],
        "child_agent_ids": [],
    }
    actor = {
        "agent_id": obj.get("agent_id"),
        "agent_type": obj.get("agent_type"),
        "agent_role": obj.get("teammate_name"),
        "agent_nickname": None,
    }
    context = {
        "turn_id": None,
        "tool_name": obj.get("tool_name"),
        "process_id": None,
        "cwd": obj.get("cwd"),
        "model": None,
        "transcript_path": obj.get("transcript_path") or obj.get("agent_transcript_path"),
        "permission_mode": obj.get("permission_mode"),
        "hook_event_name": hook_event,
    }

    if hook_event == "SubagentStart":
        category = "agent"
        action = "started"
        status = "in_progress"
        entity_id = obj.get("agent_id")
        entity_kind = "subagent"
        lineage["child_agent_ids"] = [obj.get("agent_id")] if obj.get("agent_id") else []
        summary = f"Claude subagent started: {obj.get('agent_type')} {obj.get('agent_id')}"
    elif hook_event == "SubagentStop":
        category = "agent"
        action = "stopped"
        status = "completed"
        entity_id = obj.get("agent_id")
        entity_kind = "subagent"
        lineage["child_agent_ids"] = [obj.get("agent_id")] if obj.get("agent_id") else []
        summary = f"Claude subagent stopped: {obj.get('agent_type')} {obj.get('agent_id')}"
    elif hook_event == "TaskCreated":
        category = "task"
        action = "created"
        status = "in_progress"
        entity_id = obj.get("task_id")
        entity_kind = "task"
        summary = f"Claude task created: {compact_preview(obj.get('task_subject'))}"
    elif hook_event == "TaskCompleted":
        category = "task"
        action = "completed"
        status = "completed"
        entity_id = obj.get("task_id")
        entity_kind = "task"
        summary = f"Claude task completed: {compact_preview(obj.get('task_subject'))}"
    elif hook_event == "Notification":
        category = "notification"
        action = "observed"
        status = "completed"
        entity_kind = "notification"
        summary = f"Claude notification: {obj.get('notification_type')}"
    else:
        summary = f"Claude hook payload: {hook_event}"

    return {
        "schema_version": SCHEMA_VERSION,
        "normalized_at": iso_now(),
        "product": "claude",
        "surface": "claude_hook_json",
        "raw_event_type": hook_event,
        "category": category,
        "action": action,
        "status": status,
        "session": {
            "monitor_session_id": None,
            "product_session_id": session_id,
            "parent_product_session_id": None,
        },
        "lineage": lineage,
        "entity": {
            "id": entity_id,
            "kind": entity_kind,
        },
        "actor": actor,
        "context": context,
        "summary": summary,
        "data": obj,
        "raw": obj,
    }


def normalize(format_name: str, obj: dict[str, Any], state: CollectorState) -> dict[str, Any]:
    if format_name == "codex-jsonl":
        return normalize_codex(obj, state)
    if format_name == "claude-stream-json":
        return normalize_claude_stream(obj, state)
    if format_name == "claude-hook-json":
        return normalize_claude_hook(obj, state)
    raise ValueError(f"unsupported format: {format_name}")


REQUIRED_KEYS = {
    "schema_version",
    "normalized_at",
    "product",
    "surface",
    "raw_event_type",
    "category",
    "action",
    "status",
    "session",
    "lineage",
    "entity",
    "actor",
    "context",
    "summary",
    "data",
}


def validate_minimal(event: dict[str, Any]) -> None:
    missing = REQUIRED_KEYS - set(event.keys())
    if missing:
        raise ValueError(f"normalized event missing keys: {sorted(missing)}")
    if "product_session_id" not in event["session"]:
        raise ValueError("session.product_session_id missing")
    if "kind" not in event["entity"]:
        raise ValueError("entity.kind missing")


def read_json_lines(path: Path) -> Iterable[dict[str, Any]]:
    for lineno, raw_line in enumerate(path.read_text().splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"{path}:{lineno}: invalid JSON: {exc}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description="Normalize Codex/Claude monitoring events")
    parser.add_argument("--input-format", required=True, choices=["codex-jsonl", "claude-stream-json", "claude-hook-json"])
    parser.add_argument("--input", required=True, help="Path to raw JSONL file")
    parser.add_argument("--output", help="Path to output normalized JSONL file (defaults to stdout)")
    parser.add_argument("--pretty", action="store_true", help="Pretty-print JSON instead of compact JSONL")
    args = parser.parse_args()

    input_path = Path(args.input)
    state = CollectorState()
    normalized: list[dict[str, Any]] = []
    for obj in read_json_lines(input_path):
        event = normalize(args.input_format, obj, state)
        validate_minimal(event)
        normalized.append(event)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as fh:
            for event in normalized:
                fh.write(json.dumps(event, ensure_ascii=False, indent=2 if args.pretty else None))
                fh.write("\n")
    else:
        for event in normalized:
            print(json.dumps(event, ensure_ascii=False, indent=2 if args.pretty else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
