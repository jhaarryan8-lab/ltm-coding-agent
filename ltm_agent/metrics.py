"""Evaluation and observability metrics for the memory & traceability system."""

from __future__ import annotations

from typing import Any

from ltm_agent.store import MemoryStore
from ltm_agent.traceability import DecisionTraceabilityEngine


def collect_metrics(store: MemoryStore) -> dict[str, Any]:
    """Compute memory health, compaction, and traceability metrics."""
    total_facts = store.query_one("SELECT COUNT(*) AS c FROM semantic_facts")["c"]
    active_facts = store.query_one(
        "SELECT COUNT(*) AS c FROM semantic_facts WHERE superseded_by IS NULL AND verified = 1"
    )["c"]
    stale_facts = total_facts - active_facts

    total_events = store.query_one("SELECT COUNT(*) AS c FROM episodic_events")["c"]
    archived_events = store.query_one("SELECT COUNT(*) AS c FROM episodic_archive")["c"]
    permanent_events = store.query_one(
        "SELECT COUNT(*) AS c FROM episodic_events WHERE tier = 3"
    )["c"]

    total_traces = store.query_one("SELECT COUNT(*) AS c FROM decision_traces")["c"]
    chain_valid = DecisionTraceabilityEngine(store).verify_chain()

    return {
        "semantic_facts_total": total_facts,
        "semantic_facts_active": active_facts,
        "stale_fact_rate": round(stale_facts / total_facts, 4) if total_facts else 0.0,
        "episodic_events_total": total_events,
        "episodic_archived_total": archived_events,
        "episodic_permanent_total": permanent_events,
        "decision_traces_total": total_traces,
        "decision_chain_valid": chain_valid,
    }
