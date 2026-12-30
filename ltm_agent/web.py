"""Lightweight stdlib HTTP server for the ltm-coding-agent console."""

from __future__ import annotations

import json
import secrets
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from ltm_agent.adapters import openai_tool_schemas
from ltm_agent.compaction import CompactionEngine
from ltm_agent.federation import (
    get_accessible_memory,
    grant_memory_access,
    merge_agent_memory,
)
from ltm_agent.memory_manager import MemoryManager
from ltm_agent.metrics import collect_metrics
from ltm_agent.models import EpisodicEvent, utc_now_iso
from ltm_agent.store import MemoryStore

STATIC_DIR = Path(__file__).parent / "static"


def make_handler(store: MemoryStore) -> type[BaseHTTPRequestHandler]:
    """Create a request handler bound to the given MemoryStore."""
    memory = MemoryManager(store)

    class Handler(BaseHTTPRequestHandler):
        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw.decode("utf-8"))

        def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, html: bytes) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

        def do_GET(self) -> None:  # noqa: N802
            if self.path in ("/", "/index.html"):
                index_file = STATIC_DIR / "index.html"
                self._send_html(index_file.read_bytes())
                return
            if self.path == "/api/metrics":
                self._send_json(collect_metrics(store))
                return
            if self.path == "/api/snapshot":
                self._send_json(store.export_snapshot())
                return
            if self.path == "/api/projects":
                rows = store.query_all(
                    "SELECT project_id, name, api_key, created_at FROM projects ORDER BY created_at DESC"
                )
                self._send_json(rows)
                return
            if self.path == "/api/grants":
                rows = store.query_all(
                    "SELECT * FROM memory_grants ORDER BY created_at DESC"
                )
                self._send_json(rows)
                return
            if self.path == "/api/agent/schema":
                self._send_json(openai_tool_schemas())
                return
            if self.path == "/api/agent/memory":
                api_key = self.headers.get("X-API-Key", "")
                proj = store.query_one(
                    "SELECT project_id FROM projects WHERE api_key = ?", (api_key,)
                )
                if proj is None:
                    self._send_json({"error": "Invalid or missing X-API-Key"}, status=HTTPStatus.UNAUTHORIZED)
                    return
                self._send_json(get_accessible_memory(store, proj["project_id"]))
                return
            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            if self.path == "/api/projects":
                data = self._read_json()
                name = str(data.get("name", "")).strip()
                if not name:
                    self._send_json({"error": "Project name is required"}, status=HTTPStatus.BAD_REQUEST)
                    return
                project_id = f"PROJ-{uuid.uuid4().hex[:8].upper()}"
                api_key = f"ltm_live_{secrets.token_hex(16)}"
                created_at = utc_now_iso()
                store.execute(
                    "INSERT INTO projects (project_id, name, api_key, created_at) VALUES (?, ?, ?, ?)",
                    (project_id, name, api_key, created_at),
                )
                self._send_json(
                    {
                        "project_id": project_id,
                        "name": name,
                        "api_key": api_key,
                        "created_at": created_at,
                    },
                    status=HTTPStatus.CREATED,
                )
                return

            if self.path == "/api/agent/ingest":
                api_key = self.headers.get("X-API-Key", "")
                proj = store.query_one(
                    "SELECT project_id, name FROM projects WHERE api_key = ?",
                    (api_key,),
                )
                if proj is None:
                    self._send_json({"error": "Invalid or missing X-API-Key"}, status=HTTPStatus.UNAUTHORIZED)
                    return
                data = self._read_json()
                if "entity" in data and "field" in data and "value" in data:
                    fact = memory.upsert_semantic_fact(
                        entity=str(data["entity"]),
                        field=str(data["field"]),
                        value=str(data["value"]),
                        source=f"agent:{proj['name']}",
                    )
                    self._send_json({"status": "fact_recorded", "fact_id": fact.fact_id, "project_id": proj["project_id"]})
                    return
                evt = memory.record_episodic_event(
                    EpisodicEvent(
                        event_id=f"EVT-{uuid.uuid4().hex[:8].upper()}",
                        project_id=proj["project_id"],
                        event_type=str(data.get("event_type", "agent_event")),
                        description=str(data.get("description", "Agent memory update")),
                        files_affected=list(data.get("files_affected", [])),
                        result=str(data.get("result", "recorded")),
                        important=bool(data.get("important", False)),
                    )
                )
                self._send_json({"status": "event_recorded", "event_id": evt.event_id, "project_id": proj["project_id"]})
                return

            if self.path == "/api/grants":
                data = self._read_json()
                src = str(data.get("source_project_id", "")).strip()
                dst = str(data.get("grantee_project_id", "")).strip()
                if not src or not dst:
                    self._send_json({"error": "source_project_id and grantee_project_id required"}, status=HTTPStatus.BAD_REQUEST)
                    return
                res = grant_memory_access(store, src, dst, scope=str(data.get("scope", "all")))
                self._send_json(res, status=HTTPStatus.CREATED)
                return

            if self.path == "/api/merge":
                data = self._read_json()
                src = str(data.get("source_project_id", "")).strip()
                dst = str(data.get("target_project_id", "")).strip()
                node_id = str(data.get("node_id", "local-node")).strip()
                try:
                    res = merge_agent_memory(store, src, dst, node_id=node_id)
                except PermissionError as exc:
                    self._send_json({"error": str(exc)}, status=HTTPStatus.FORBIDDEN)
                    return
                self._send_json(res)
                return

            if self.path.startswith("/api/compact"):
                data = self._read_json()
                project_id = data.get("project_id", "PROJECT-01")
                res = CompactionEngine(store).compact_raw_events(project_id)
                self._send_json(res)
                return

            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    return Handler


def serve(store: MemoryStore, host: str = "127.0.0.1", port: int = 8080) -> None:
    """Start the HTTP server."""
    server = ThreadingHTTPServer((host, port), make_handler(store))
    print(f"ltm-agent console listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
