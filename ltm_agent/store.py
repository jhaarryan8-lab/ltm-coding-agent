"""SQLite-backed persistent storage with WAL mode, indexes, and transactions."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


class MemoryStore:
    """Persistent SQLite store for semantic, episodic, procedural, and trace records."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(
            self.db_path, isolation_level=None, check_same_thread=False
        )
        self.conn.row_factory = sqlite3.Row
        self._configure_pragmas()
        self._init_schema()

    def _configure_pragmas(self) -> None:
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self.conn.execute("PRAGMA busy_timeout = 5000;")
        if self.db_path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL;")

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS semantic_facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fact_id TEXT NOT NULL,
                entity TEXT NOT NULL,
                field TEXT NOT NULL,
                value TEXT NOT NULL,
                source TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                version INTEGER NOT NULL,
                superseded_by INTEGER,
                verified INTEGER NOT NULL DEFAULT 1
            );
            CREATE INDEX IF NOT EXISTS idx_semantic_lookup
                ON semantic_facts(entity, field, superseded_by);

            CREATE TABLE IF NOT EXISTS episodic_events (
                event_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                description TEXT NOT NULL,
                files_affected TEXT NOT NULL,
                result TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                tier INTEGER NOT NULL DEFAULT 0,
                important INTEGER NOT NULL DEFAULT 0,
                archived INTEGER NOT NULL DEFAULT 0,
                referenced_by_decision INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_episodic_project_tier
                ON episodic_events(project_id, tier, archived);

            CREATE TABLE IF NOT EXISTS episodic_archive (
                event_id TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                archived_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS procedural_routines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                routine_id TEXT NOT NULL,
                name TEXT NOT NULL,
                trigger TEXT NOT NULL,
                instruction TEXT NOT NULL,
                version INTEGER NOT NULL,
                status TEXT NOT NULL,
                change_reason TEXT NOT NULL,
                history TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_procedural_active
                ON procedural_routines(routine_id, status);

            CREATE TABLE IF NOT EXISTS decision_traces (
                decision_id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                stage TEXT NOT NULL,
                inputs_used TEXT NOT NULL,
                action_taken TEXT NOT NULL,
                files_affected TEXT NOT NULL,
                result TEXT NOT NULL,
                outcome_status TEXT NOT NULL,
                explanation TEXT NOT NULL,
                prior_decision_id TEXT,
                commit_sha TEXT NOT NULL,
                patch_hash TEXT NOT NULL,
                sandbox_id TEXT NOT NULL,
                model_version TEXT NOT NULL,
                prev_hash TEXT NOT NULL,
                entry_hash TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_traces_timestamp
                ON decision_traces(timestamp);

            CREATE TABLE IF NOT EXISTS projects (
                project_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                api_key TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS memory_grants (
                grant_id TEXT PRIMARY KEY,
                source_project_id TEXT NOT NULL,
                grantee_project_id TEXT NOT NULL,
                scope TEXT NOT NULL DEFAULT 'all',
                created_at TEXT NOT NULL,
                UNIQUE(source_project_id, grantee_project_id)
            );
            """
        )

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Execute a block atomically inside a SQLite transaction."""
        with self._lock:
            self.conn.execute("BEGIN")
            try:
                yield
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self.conn.execute(sql, params)

    def query_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self._lock:
            cur = self.conn.execute(sql, params)
            return [dict(row) for row in cur.fetchall()]

    def query_one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        with self._lock:
            cur = self.conn.execute(sql, params)
            row = cur.fetchone()
            return dict(row) if row else None

    def export_snapshot(self) -> dict[str, Any]:
        """Export all tables as a JSON-serializable audit snapshot."""
        return {
            "semantic_facts": self.query_all("SELECT * FROM semantic_facts ORDER BY id"),
            "episodic_events": self.query_all("SELECT * FROM episodic_events ORDER BY timestamp"),
            "episodic_archive": self.query_all("SELECT * FROM episodic_archive ORDER BY archived_at"),
            "procedural_routines": self.query_all("SELECT * FROM procedural_routines ORDER BY id"),
            "decision_traces": self.query_all("SELECT * FROM decision_traces ORDER BY rowid"),
            "projects": self.query_all("SELECT * FROM projects ORDER BY created_at DESC"),
            "memory_grants": self.query_all("SELECT * FROM memory_grants ORDER BY created_at DESC"),
        }

    @staticmethod
    def to_json(data: Any) -> str:
        return json.dumps(data, sort_keys=True)

    @staticmethod
    def from_json(raw: str) -> Any:
        return json.loads(raw)
