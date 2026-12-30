"""Memory manager enforcing write policies across all 5 memory layers."""

from __future__ import annotations

import uuid
from typing import Any

from ltm_agent.models import (
    DEFAULT_IDENTITY_RULES,
    CompactionTier,
    EpisodicEvent,
    IdentityRule,
    ProceduralRoutine,
    SemanticFact,
    WorkingMemory,
    utc_now_iso,
)
from ltm_agent.store import MemoryStore


class MemoryManager:
    """Coordinates Layer 0-4 memory operations with strict write policies."""

    def __init__(
        self,
        store: MemoryStore,
        identity_rules: tuple[IdentityRule, ...] = DEFAULT_IDENTITY_RULES,
    ) -> None:
        self.store = store
        # Layer 0 is immutable; agent cannot modify it at runtime.
        self._identity_rules = identity_rules

    # --- Layer 0: Identity & System Rules ---
    @property
    def identity_rules(self) -> tuple[IdentityRule, ...]:
        return self._identity_rules

    # --- Layer 1: Project Semantic Memory ---
    def upsert_semantic_fact(
        self,
        entity: str,
        field: str,
        value: str,
        source: str,
        verified: bool = True,
    ) -> SemanticFact:
        """Update existing fact by superseding prior version rather than duplicating."""
        latest = self.store.query_one(
            """
            SELECT * FROM semantic_facts
            WHERE entity = ? AND field = ? AND superseded_by IS NULL
            ORDER BY version DESC LIMIT 1
            """,
            (entity, field),
        )
        next_version = 1 if latest is None else int(latest["version"]) + 1
        fact_id = f"MEM-{uuid.uuid4().hex[:8].upper()}"
        now = utc_now_iso()

        self.store.execute(
            """
            INSERT INTO semantic_facts
            (fact_id, entity, field, value, source, updated_at, version, superseded_by, verified)
            VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?)
            """,
            (fact_id, entity, field, value, source, now, next_version, int(verified)),
        )

        if latest is not None:
            self.store.execute(
                "UPDATE semantic_facts SET superseded_by = ? WHERE id = ?",
                (next_version, latest["id"]),
            )

        return SemanticFact(
            fact_id=fact_id,
            entity=entity,
            field=field,
            value=value,
            source=source,
            updated_at=now,
            version=next_version,
            superseded_by=None,
            verified=verified,
        )

    def get_latest_semantic_facts(
        self, entity: str | None = None, verified_only: bool = True
    ) -> list[SemanticFact]:
        """Retrieve only the latest non-superseded (and by default verified) facts."""
        clauses = ["superseded_by IS NULL"]
        params: list[Any] = []
        if verified_only:
            clauses.append("verified = 1")
        if entity is not None:
            clauses.append("entity = ?")
            params.append(entity)

        where = " AND ".join(clauses)
        rows = self.store.query_all(
            f"SELECT * FROM semantic_facts WHERE {where} ORDER BY entity, field",
            tuple(params),
        )
        return [
            SemanticFact(
                fact_id=r["fact_id"],
                entity=r["entity"],
                field=r["field"],
                value=r["value"],
                source=r["source"],
                updated_at=r["updated_at"],
                version=r["version"],
                superseded_by=r["superseded_by"],
                verified=bool(r["verified"]),
            )
            for r in rows
        ]

    # --- Layer 2: Episodic Memory ---
    def record_episodic_event(self, event: EpisodicEvent) -> EpisodicEvent:
        """Record an execution event in episodic memory."""
        self.store.execute(
            """
            INSERT INTO episodic_events
            (event_id, project_id, event_type, description, files_affected, result,
             timestamp, tier, important, archived, referenced_by_decision)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event.event_id,
                event.project_id,
                event.event_type,
                event.description,
                self.store.to_json(event.files_affected),
                event.result,
                event.timestamp,
                int(event.tier),
                int(event.important),
                int(event.archived),
                int(event.referenced_by_decision),
            ),
        )
        return event

    def get_episodic_events(
        self, project_id: str | None = None, include_archived: bool = False
    ) -> list[EpisodicEvent]:
        clauses: list[str] = []
        params: list[Any] = []
        if project_id is not None:
            clauses.append("project_id = ?")
            params.append(project_id)
        if not include_archived:
            clauses.append("archived = 0")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.store.query_all(
            f"SELECT * FROM episodic_events {where} ORDER BY timestamp DESC",
            tuple(params),
        )
        return [
            EpisodicEvent(
                event_id=r["event_id"],
                project_id=r["project_id"],
                event_type=r["event_type"],
                description=r["description"],
                files_affected=self.store.from_json(r["files_affected"]),
                result=r["result"],
                timestamp=r["timestamp"],
                tier=CompactionTier(r["tier"]),
                important=bool(r["important"]),
                archived=bool(r["archived"]),
                referenced_by_decision=bool(r["referenced_by_decision"]),
            )
            for r in rows
        ]

    # --- Layer 3: Procedural Memory ---
    def upsert_procedural_routine(
        self,
        routine_id: str,
        name: str,
        trigger: str,
        instruction: str,
        change_reason: str = "update",
    ) -> ProceduralRoutine:
        """Maintain one active version per routine; archive previous versions."""
        active = self.store.query_one(
            """
            SELECT * FROM procedural_routines
            WHERE routine_id = ? AND status = 'active'
            ORDER BY version DESC LIMIT 1
            """,
            (routine_id,),
        )
        history: list[dict[str, Any]] = []
        next_version = 1
        if active is not None:
            history = self.store.from_json(active["history"])
            history.append(
                {
                    "version": active["version"],
                    "instruction": active["instruction"],
                    "change_reason": active["change_reason"],
                }
            )
            next_version = int(active["version"]) + 1
            self.store.execute(
                "UPDATE procedural_routines SET status = 'archived' WHERE id = ?",
                (active["id"],),
            )

        self.store.execute(
            """
            INSERT INTO procedural_routines
            (routine_id, name, trigger, instruction, version, status, change_reason, history)
            VALUES (?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (
                routine_id,
                name,
                trigger,
                instruction,
                next_version,
                change_reason,
                self.store.to_json(history),
            ),
        )
        return ProceduralRoutine(
            routine_id=routine_id,
            name=name,
            trigger=trigger,
            instruction=instruction,
            version=next_version,
            status="active",
            change_reason=change_reason,
            history=history,
        )

    def get_active_routines(self, trigger: str | None = None) -> list[ProceduralRoutine]:
        if trigger is not None:
            rows = self.store.query_all(
                "SELECT * FROM procedural_routines WHERE status = 'active' AND trigger = ?",
                (trigger,),
            )
        else:
            rows = self.store.query_all(
                "SELECT * FROM procedural_routines WHERE status = 'active'"
            )
        return [
            ProceduralRoutine(
                routine_id=r["routine_id"],
                name=r["name"],
                trigger=r["trigger"],
                instruction=r["instruction"],
                version=r["version"],
                status=r["status"],
                change_reason=r["change_reason"],
                history=self.store.from_json(r["history"]),
            )
            for r in rows
        ]

    # --- Layer 4: Working Memory ---
    def build_working_memory(
        self,
        execution_id: str,
        project_id: str,
        trigger: str | None = None,
    ) -> WorkingMemory:
        """Rebuild temporary working memory for a single execution."""
        return WorkingMemory(
            execution_id=execution_id,
            identity_rules=self._identity_rules,
            relevant_facts=self.get_latest_semantic_facts(verified_only=True),
            relevant_history=self.get_episodic_events(project_id=project_id),
            active_routines=self.get_active_routines(trigger=trigger),
        )

    def promote_working_memory(
        self,
        wm: WorkingMemory,
        verified_facts: list[tuple[str, str, str, str]] | None = None,
    ) -> None:
        """Promote verified findings from working memory into permanent layers.

        Critical rule: Failed or rejected changes must NOT become successful
        semantic knowledge.
        """
        if wm.approval_status not in ("approved", "delivered"):
            return

        if verified_facts:
            for entity, field, value, source in verified_facts:
                self.upsert_semantic_fact(
                    entity=entity,
                    field=field,
                    value=value,
                    source=source,
                    verified=True,
                )
