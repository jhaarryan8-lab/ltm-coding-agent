"""Tamper-evident Decision Traceability Engine with SHA-256 hash chaining."""

from __future__ import annotations

import hashlib
import json
import uuid

from ltm_agent.models import DecisionTrace, utc_now_iso
from ltm_agent.store import MemoryStore


def _compute_entry_hash(trace: DecisionTrace) -> str:
    payload = {
        "decision_id": trace.decision_id,
        "timestamp": trace.timestamp,
        "stage": trace.stage,
        "inputs_used": trace.inputs_used,
        "action_taken": trace.action_taken,
        "files_affected": trace.files_affected,
        "result": trace.result,
        "outcome_status": trace.outcome_status,
        "explanation": trace.explanation,
        "prior_decision_id": trace.prior_decision_id,
        "commit_sha": trace.commit_sha,
        "patch_hash": trace.patch_hash,
        "sandbox_id": trace.sandbox_id,
        "model_version": trace.model_version,
        "prev_hash": trace.prev_hash,
    }
    encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class DecisionTraceabilityEngine:
    """Append-only, hash-chained decision trace store."""

    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    def record_decision(
        self,
        stage: str,
        inputs_used: list[str],
        action_taken: str,
        files_affected: list[str],
        result: str,
        outcome_status: str,
        explanation: str,
        commit_sha: str = "",
        patch_hash: str = "",
        sandbox_id: str = "",
        model_version: str = "",
    ) -> DecisionTrace:
        """Append a new decision trace linked to the previous decision."""
        last = self.store.query_one(
            "SELECT decision_id, entry_hash FROM decision_traces ORDER BY rowid DESC LIMIT 1"
        )
        prior_id = last["decision_id"] if last else None
        prev_hash = last["entry_hash"] if last else "GENESIS"

        trace = DecisionTrace(
            decision_id=f"DEC-{uuid.uuid4().hex[:8].upper()}",
            timestamp=utc_now_iso(),
            stage=stage,
            inputs_used=inputs_used,
            action_taken=action_taken,
            files_affected=files_affected,
            result=result,
            outcome_status=outcome_status,
            explanation=explanation,
            prior_decision_id=prior_id,
            commit_sha=commit_sha,
            patch_hash=patch_hash,
            sandbox_id=sandbox_id,
            model_version=model_version,
            prev_hash=prev_hash,
        )
        trace.entry_hash = _compute_entry_hash(trace)

        self.store.execute(
            """
            INSERT INTO decision_traces
            (decision_id, timestamp, stage, inputs_used, action_taken, files_affected,
             result, outcome_status, explanation, prior_decision_id, commit_sha,
             patch_hash, sandbox_id, model_version, prev_hash, entry_hash)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trace.decision_id,
                trace.timestamp,
                trace.stage,
                self.store.to_json(trace.inputs_used),
                trace.action_taken,
                self.store.to_json(trace.files_affected),
                trace.result,
                trace.outcome_status,
                trace.explanation,
                trace.prior_decision_id,
                trace.commit_sha,
                trace.patch_hash,
                trace.sandbox_id,
                trace.model_version,
                trace.prev_hash,
                trace.entry_hash,
            ),
        )
        return trace

    def verify_chain(self) -> bool:
        """Verify integrity of the entire decision hash chain."""
        rows = self.store.query_all("SELECT * FROM decision_traces ORDER BY rowid ASC")
        expected_prev = "GENESIS"
        for r in rows:
            trace = DecisionTrace(
                decision_id=r["decision_id"],
                timestamp=r["timestamp"],
                stage=r["stage"],
                inputs_used=self.store.from_json(r["inputs_used"]),
                action_taken=r["action_taken"],
                files_affected=self.store.from_json(r["files_affected"]),
                result=r["result"],
                outcome_status=r["outcome_status"],
                explanation=r["explanation"],
                prior_decision_id=r["prior_decision_id"],
                commit_sha=r["commit_sha"],
                patch_hash=r["patch_hash"],
                sandbox_id=r["sandbox_id"],
                model_version=r["model_version"],
                prev_hash=r["prev_hash"],
                entry_hash=r["entry_hash"],
            )
            if trace.prev_hash != expected_prev:
                return False
            if _compute_entry_hash(trace) != trace.entry_hash:
                return False
            expected_prev = trace.entry_hash
        return True
