"""Data models for the 5-layer memory architecture and Decision Traceability Engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class CompactionTier(int, Enum):
    """Episodic memory compaction tiers."""

    RAW = 0  # ~7 days: complete execution records
    DAILY = 1  # Daily activity summaries
    WEEKLY = 2  # Weekly project summaries
    PERMANENT = 3  # Permanent important events and decisions


@dataclass(frozen=True)
class IdentityRule:
    """Layer 0: Immutable agent identity and system rules (manual config only)."""

    rule_id: str
    description: str
    enforced: bool = True


DEFAULT_IDENTITY_RULES: tuple[IdentityRule, ...] = (
    IdentityRule("ID-001", "Never directly overwrite the user's source code."),
    IdentityRule("ID-002", "Always analyze before proposing changes."),
    IdentityRule("ID-003", "Validate changes inside an isolated sandbox."),
    IdentityRule("ID-004", "Never automatically approve structural refactoring."),
    IdentityRule("ID-005", "Follow project security policies."),
    IdentityRule("ID-006", "Use deterministic validation results to determine safety."),
)


@dataclass
class SemanticFact:
    """Layer 1: Versioned project semantic memory fact."""

    entity: str
    field: str
    value: str
    source: str
    updated_at: str = field(default_factory=utc_now_iso)
    version: int = 1
    superseded_by: int | None = None
    verified: bool = True
    fact_id: str | None = None


@dataclass
class EpisodicEvent:
    """Layer 2: Execution history event."""

    event_id: str
    project_id: str
    event_type: str
    description: str
    files_affected: list[str]
    result: str
    timestamp: str = field(default_factory=utc_now_iso)
    tier: CompactionTier = CompactionTier.RAW
    important: bool = False
    archived: bool = False
    referenced_by_decision: bool = False


@dataclass
class ProceduralRoutine:
    """Layer 3: Reusable instruction/workflow with single-active-version policy."""

    routine_id: str
    name: str
    trigger: str
    instruction: str
    version: int = 1
    status: str = "active"  # "active" | "archived"
    change_reason: str = "initial"
    history: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class WorkingMemory:
    """Layer 4: Ephemeral per-execution working memory."""

    execution_id: str
    identity_rules: tuple[IdentityRule, ...]
    repo_analysis: dict[str, Any] = field(default_factory=dict)
    relevant_facts: list[SemanticFact] = field(default_factory=list)
    relevant_history: list[EpisodicEvent] = field(default_factory=list)
    active_routines: list[ProceduralRoutine] = field(default_factory=list)
    proposed_changes: list[dict[str, Any]] = field(default_factory=list)
    impact_predictions: list[dict[str, Any]] = field(default_factory=list)
    sandbox_results: dict[str, Any] = field(default_factory=dict)
    approval_status: str = "pending"


@dataclass
class DecisionTrace:
    """Tamper-evident decision trace entry with cryptographic hash chaining."""

    decision_id: str
    timestamp: str
    stage: str
    inputs_used: list[str]
    action_taken: str
    files_affected: list[str]
    result: str
    outcome_status: str
    explanation: str
    prior_decision_id: str | None = None
    commit_sha: str = ""
    patch_hash: str = ""
    sandbox_id: str = ""
    model_version: str = ""
    prev_hash: str = ""
    entry_hash: str = ""
