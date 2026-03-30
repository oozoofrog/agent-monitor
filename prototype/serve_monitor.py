#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sqlite3
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs
from urllib.parse import urlparse

from build_timeline_viewer import build_html
from build_timeline_viewer import build_payload


def parse_bool(value: str | None) -> bool:
    if value is None:
        return False
    return value.lower() in {"1", "true", "yes", "on"}


def first(query: dict[str, list[str]], key: str) -> str | None:
    values = query.get(key)
    if not values:
        return None
    return values[0]


def values(query: dict[str, list[str]], key: str) -> list[str]:
    return query.get(key, [])


def db_stats(db_path: Path) -> dict[str, Any]:
    if not db_path.exists():
        return {
            "db": str(db_path),
            "exists": False,
            "runs": 0,
            "events": 0,
            "important_events": 0,
        }
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    return {
        "db": str(db_path),
        "exists": True,
        "runs": cur.execute("select count(*) from runs").fetchone()[0],
        "events": cur.execute("select count(*) from events").fetchone()[0],
        "important_events": cur.execute("select count(*) from events where important = 1").fetchone()[0],
    }


class MonitorHandler(BaseHTTPRequestHandler):
    server: "MonitorHTTPServer"

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_html(self, html: str, status: int = 200) -> None:
        data = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _payload_from_query(self, query: dict[str, list[str]]) -> dict[str, Any]:
        return build_payload(
            runs_dir=self.server.runs_dir,
            db_path=self.server.db_path,
            tool=first(query, "tool"),
            raw_event_type=first(query, "raw_event_type"),
            raw_event_types=values(query, "raw_event_type"),
            status=first(query, "status"),
            product_session_id=first(query, "product_session_id"),
            since=first(query, "since"),
            until=first(query, "until"),
            important_only=parse_bool(first(query, "important_only")),
        )

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        if parsed.path in {"/", "/index.html"}:
            payload = self._payload_from_query(query)
            html = build_html(payload)
            self._send_html(html)
            return

        if parsed.path == "/healthz":
            self._send_json({"ok": True})
            return

        if parsed.path == "/api/payload":
            payload = self._payload_from_query(query)
            self._send_json(payload)
            return

        if parsed.path == "/api/stats":
            self._send_json(db_stats(self.server.db_path))
            return

        if parsed.path == "/api/config":
            self._send_json(
                {
                    "db": str(self.server.db_path),
                    "runs_dir": str(self.server.runs_dir),
                    "host": self.server.server_address[0],
                    "port": self.server.server_address[1],
                }
            )
            return

        self._send_json(
            {
                "error": "not_found",
                "path": parsed.path,
                "available": ["/", "/api/payload", "/api/stats", "/api/config", "/healthz"],
            },
            status=HTTPStatus.NOT_FOUND,
        )

    def log_message(self, format: str, *args: Any) -> None:
        return


class MonitorHTTPServer(ThreadingHTTPServer):
    def __init__(self, server_address: tuple[str, int], handler_cls: type[BaseHTTPRequestHandler], *, runs_dir: Path, db_path: Path):
        super().__init__(server_address, handler_cls)
        self.runs_dir = runs_dir
        self.db_path = db_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Serve agent-monitor timeline viewer over HTTP")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--runs-dir", default=str(Path.cwd() / ".monitor-runs"))
    parser.add_argument("--db", default=str(Path.cwd() / "data" / "monitor.db"))
    args = parser.parse_args()

    runs_dir = Path(args.runs_dir)
    db_path = Path(args.db)

    server = MonitorHTTPServer((args.host, args.port), MonitorHandler, runs_dir=runs_dir, db_path=db_path)
    print(
        json.dumps(
            {
                "listening": f"http://{args.host}:{args.port}",
                "db": str(db_path),
                "runs_dir": str(runs_dir),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
