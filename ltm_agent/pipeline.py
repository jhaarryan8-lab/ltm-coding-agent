"""5-stage coding agent pipeline integrated with 5-layer memory and traceability."""

from __future__ import annotations

import uuid
from typing import Any, Callable

from ltm_agent.memory_manager import MemoryManager
from ltm_agent.models import DecisionTrace, EpisodicEvent, WorkingMemory
from ltm_agent.traceability import DecisionTraceabilityEngine


class CodingAgentPipeline:
    """Orchestrates:
    1. Repository Analysis
    2. Proposed Code Changes
    3. Impact Prediction
    4. Sandbox Validation
    5. Approval & Delivery
    """

    def __init__(
        self,
        memory: MemoryManager,
        traceability: DecisionTraceabilityEngine,
        model_version: str = "ltm-agent-v1",
    ) -> None:
        self.memory = memory
        self.traceability = traceability
        self.model_version = model_version

    def run(
        self,
        project_id: str,
        files_to_analyze: list[str],
        proposed_change: dict[str, Any],
        sandbox_validator: Callable[[dict[str, Any]], dict[str, Any]],
        commit_sha: str = "HEAD",
        require_manual_approval: bool = False,
        manual_approved: bool = True,
    ) -> dict[str, Any]:
        execution_id = f"EXEC-{uuid.uuid4().hex[:8].upper()}"

        # Rebuild Layer 4 Working Memory
        wm: WorkingMemory = self.memory.build_working_memory(
            execution_id=execution_id,
            project_id=project_id,
            trigger="proposed_code_change",
        )

        # Stage 1: Repository Analysis
        wm.repo_analysis = {
            "files_analyzed": files_to_analyze,
            "commit_sha": commit_sha,
        }

        # Stage 2: Proposed Code Changes
        wm.proposed_changes = [proposed_change]
        is_structural = bool(proposed_change.get("structural_refactor", False))

        # Stage 3: Impact Prediction
        wm.impact_predictions = [
            {
                "files": proposed_change.get("files", files_to_analyze),
                "risk": "high" if is_structural else "low",
            }
        ]

        # Stage 4: Sandbox Validation (deterministic)
        sandbox_id = f"SBX-{uuid.uuid4().hex[:6].upper()}"
        wm.sandbox_results = sandbox_validator(proposed_change)
        passed = bool(wm.sandbox_results.get("passed", False))

        input_ids = [f.fact_id for f in wm.relevant_facts if f.fact_id] + [
            r.routine_id for r in wm.active_routines
        ]

        if not passed:
            wm.approval_status = "rejected"
            evt = self.memory.record_episodic_event(
                EpisodicEvent(
                    event_id=f"EVT-{uuid.uuid4().hex[:8].upper()}",
                    project_id=project_id,
                    event_type="sandbox_validation",
                    description=wm.sandbox_results.get("reason", "Sandbox validation failed"),
                    files_affected=proposed_change.get("files", files_to_analyze),
                    result="failed",
                    important=True,
                    referenced_by_decision=True,
                )
            )
            trace: DecisionTrace = self.traceability.record_decision(
                stage="sandbox_validation",
                inputs_used=input_ids + [evt.event_id],
                action_taken="reject_proposed_change",
                files_affected=proposed_change.get("files", files_to_analyze),
                result="behavior_preservation_failed",
                outcome_status="rejected",
                explanation=wm.sandbox_results.get("reason", "Regression test failed"),
                commit_sha=commit_sha,
                patch_hash=proposed_change.get("patch_hash", ""),
                sandbox_id=sandbox_id,
                model_version=self.model_version,
            )
            return {
                "execution_id": execution_id,
                "status": "rejected",
                "trace": trace,
                "event": evt,
            }

        # Stage 5: Approval & Delivery (structural refactoring always requires approval)
        if (is_structural or require_manual_approval) and not manual_approved:
            wm.approval_status = "awaiting_approval"
            trace = self.traceability.record_decision(
                stage="approval_delivery",
                inputs_used=input_ids,
                action_taken="request_manual_approval",
                files_affected=proposed_change.get("files", files_to_analyze),
                result="pending_approval",
                outcome_status="pending",
                explanation="Structural refactoring requires explicit approval.",
                commit_sha=commit_sha,
                patch_hash=proposed_change.get("patch_hash", ""),
                sandbox_id=sandbox_id,
                model_version=self.model_version,
            )
            return {
                "execution_id": execution_id,
                "status": "awaiting_approval",
                "trace": trace,
            }

        wm.approval_status = "delivered"
        evt = self.memory.record_episodic_event(
            EpisodicEvent(
                event_id=f"EVT-{uuid.uuid4().hex[:8].upper()}",
                project_id=project_id,
                event_type="code_change_decision",
                description=proposed_change.get("summary", "Verified change delivered"),
                files_affected=proposed_change.get("files", files_to_analyze),
                result="passed",
                important=True,
                referenced_by_decision=True,
            )
        )
        trace = self.traceability.record_decision(
            stage="approval_delivery",
            inputs_used=input_ids + [evt.event_id],
            action_taken="deliver_verified_change",
            files_affected=proposed_change.get("files", files_to_analyze),
            result="verified_and_delivered",
            outcome_status="delivered",
            explanation="Sandbox validation passed and change delivered.",
            commit_sha=commit_sha,
            patch_hash=proposed_change.get("patch_hash", ""),
            sandbox_id=sandbox_id,
            model_version=self.model_version,
        )

        # Promote verified findings into permanent semantic memory
        verified_facts = proposed_change.get("verified_facts", [])
        self.memory.promote_working_memory(wm, verified_facts=verified_facts)

        return {
            "execution_id": execution_id,
            "status": "delivered",
            "trace": trace,
            "event": evt,
        }
