"""Multi-node memory federation, cross-agent access grants, and memory merging."""

from __future__ import annotations

import uuid
from typing import Any

from ltm_agent.memory_manager import MemoryManager
from ltm_agent.models import EpisodicEvent, utc_now_iso
from ltm_agent.store import MemoryStore
from ltm_agent.traceability import DecisionTraceabilityEngine


def grant_memory_access(
    store: MemoryStore,
    source_project_id: str,
    grantee_project_id: str,
    scope: str = "all",
) -> dict[str, Any]:
    """Grant grantee_project_id access to source_project_id's memory."""
    grant_id = f"GRT-{uuid.uuid4().hex[:8].upper()}"
    created_at = utc_now_iso()
    store.execute(
        """
        INSERT INTO memory_grants (grant_id, source_project_id, grantee_project_id, scope, created_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(source_project_id, grantee_project_id)
        DO UPDATE SET scope = excluded.scope
        """,
        (grant_id, source_project_id, grantee_project_id, scope, created_at),
    )
    return {
        "grant_id": grant_id,
        "source_project_id": source_project_id,
        "grantee_project_id": grantee_project_id,
        "scope": scope,
        "created_at": created_at,
    }


def get_accessible_memory(store: MemoryStore, grantee_project_id: str) -> dict[str, Any]:
    """Return all semantic facts and episodic events accessible to grantee_project_id."""
    grants = store.query_all(
        "SELECT source_project_id, scope FROM memory_grants WHERE grantee_project_id = ?",
        (grantee_project_id,),
    )
    source_ids = [grantee_project_id] + [g["source_project_id"] for g in grants]
    placeholders = ",".join("?" for _ in source_ids)

    events = store.query_all(
        f"SELECT * FROM episodic_events WHERE project_id IN ({placeholders}) AND archived = 0 ORDER BY timestamp DESC",
        tuple(source_ids),
    )
    facts = store.query_all(
        "SELECT * FROM semantic_facts WHERE superseded_by IS NULL AND verified = 1 ORDER BY entity, field"
    )
    return {
        "project_id": grantee_project_id,
        "accessible_sources": source_ids,
        "semantic_facts": facts,
        "episodic_events": events,
    }


def merge_agent_memory(
    store: MemoryStore,
    source_project_id: str,
    target_project_id: str,
    node_id: str = "local-node",
) -> dict[str, Any]:
    """Merge high-salience episodic events from source_project_id into target_project_id."""
    grant = store.query_one(
        "SELECT * FROM memory_grants WHERE source_project_id = ? AND grantee_project_id = ?",
        (source_project_id, target_project_id),
    )
    if grant is None:
        raise PermissionError(
            f"No memory access grant from {source_project_id} to {target_project_id}"
        )

    mm = MemoryManager(store)
    trace_engine = DecisionTraceabilityEngine(store)

    source_events = store.query_all(
        "SELECT * FROM episodic_events WHERE project_id = ? AND archived = 0",
        (source_project_id,),
    )
    merged_count = 0
    for r in source_events:
        merged_id = f"EVT-MRG-{target_project_id[:6]}-{r['event_id'][-6:]}"
        exists = store.query_one(
            "SELECT 1 FROM episodic_events WHERE event_id = ?", (merged_id,)
        )
        if exists:
            continue
        mm.record_episodic_event(
            EpisodicEvent(
                event_id=merged_id,
                project_id=target_project_id,
                event_type=r["event_type"],
                description=f"[merged from {node_id}:{source_project_id}] {r['description']}",
                files_affected=store.from_json(r["files_affected"]),
                result=r["result"],
                timestamp=r["timestamp"],
                important=bool(r["important"]),
                referenced_by_decision=True,
            )
        )
        merged_count += 1

    trace = trace_engine.record_decision(
        stage="memory_merge",
        inputs_used=[grant["grant_id"], source_project_id, target_project_id],
        action_taken="merge_agent_memory",
        files_affected=[],
        result="merged",
        outcome_status="delivered",
        explanation=f"Merged {merged_count} events from {node_id}:{source_project_id} into {target_project_id}.",
    )

    return {
        "status": "merged",
        "merged_events": merged_count,
        "decision_id": trace.decision_id,
    }
