"""Production CLI for operating and auditing ltm-coding-agent."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ltm_agent.compaction import CompactionEngine
from ltm_agent.config import AgentConfig, configure_logging
from ltm_agent.metrics import collect_metrics
from ltm_agent.store import MemoryStore
from ltm_agent.traceability import DecisionTraceabilityEngine


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ltm-agent",
        description="Operate and audit the LTM 5-layer memory & decision traceability store.",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=AgentConfig().db_path,
        help="Path to SQLite database (default: LTM_DB_PATH or ltm_agent.db)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="Initialize database schema")
    sub.add_parser("stats", help="Print memory and traceability metrics as JSON")
    sub.add_parser("verify-traces", help="Verify cryptographic hash chain of decision traces")
    sub.add_parser("export", help="Export full JSON audit snapshot")

    compact_p = sub.add_parser("compact", help="Run episodic memory compaction for a project")
    compact_p.add_argument("--project-id", required=True, help="Project identifier")

    serve_p = sub.add_parser("serve", help="Start the web console")
    serve_p.add_argument("--host", default="127.0.0.1", help="Bind host")
    serve_p.add_argument("--port", type=int, default=8080, help="Bind port")

    return parser


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = build_parser().parse_args(argv)
    store = MemoryStore(args.db)
    try:
        if args.command == "init":
            print(json.dumps({"status": "initialized", "db": str(args.db)}))
            return 0
        if args.command == "stats":
            print(json.dumps(collect_metrics(store), indent=2))
            return 0
        if args.command == "verify-traces":
            valid = DecisionTraceabilityEngine(store).verify_chain()
            print(json.dumps({"decision_chain_valid": valid}))
            return 0 if valid else 1
        if args.command == "export":
            print(json.dumps(store.export_snapshot(), indent=2))
            return 0
        if args.command == "compact":
            res = CompactionEngine(store).compact_raw_events(args.project_id)
            print(json.dumps(res, indent=2))
            return 0
        if args.command == "serve":
            from ltm_agent.web import serve

            serve(store, host=args.host, port=args.port)
            return 0
    finally:
        store.close()
    return 1


if __name__ == "__main__":
    sys.exit(main())
