"""Tests for the 5-layer memory architecture, compaction, traceability, and pipeline."""

from ltm_agent.compaction import CompactionEngine
from ltm_agent.memory_manager import MemoryManager
from ltm_agent.models import CompactionTier, EpisodicEvent
from ltm_agent.pipeline import CodingAgentPipeline
from ltm_agent.store import MemoryStore
from ltm_agent.traceability import DecisionTraceabilityEngine


def test_semantic_memory_supersedes_without_duplicates() -> None:
    store = MemoryStore(":memory:")
    mm = MemoryManager(store)

    f1 = mm.upsert_semantic_fact("PaymentService", "responsibility", "Old desc", "repo_analysis")
    f2 = mm.upsert_semantic_fact("PaymentService", "responsibility", "Handles payments", "repo_analysis")

    assert f1.version == 1
    assert f2.version == 2

    latest = mm.get_latest_semantic_facts(entity="PaymentService")
    assert len(latest) == 1
    assert latest[0].value == "Handles payments"
    assert latest[0].version == 2
    store.close()


def test_procedural_memory_single_active_version() -> None:
    store = MemoryStore(":memory:")
    mm = MemoryManager(store)

    mm.upsert_procedural_routine(
        "ROUTINE-001", "Sandbox Validation", "proposed_code_change", "Run unit tests", "init"
    )
    r2 = mm.upsert_procedural_routine(
        "ROUTINE-001", "Sandbox Validation", "proposed_code_change", "Run unit + integration tests", "strengthened"
    )

    active = mm.get_active_routines("proposed_code_change")
    assert len(active) == 1
    assert active[0].version == 2
    assert len(r2.history) == 1
    store.close()


def test_compaction_archives_and_retains_high_salience() -> None:
    store = MemoryStore(":memory:")
    mm = MemoryManager(store)
    compactor = CompactionEngine(store)

    mm.record_episodic_event(
        EpisodicEvent(
            event_id="EVT-LOW",
            project_id="P1",
            event_type="analysis",
            description="Routine scan",
            files_affected=["a.py"],
            result="info",
            important=False,
        )
    )
    mm.record_episodic_event(
        EpisodicEvent(
            event_id="EVT-HIGH",
            project_id="P1",
            event_type="sandbox_validation",
            description="Regression detected",
            files_affected=["payment.py"],
            result="failed",
            important=True,
            referenced_by_decision=True,
        )
    )

    stats = compactor.compact_raw_events("P1")
    assert stats["archived"] == 2
    assert stats["promoted_permanent"] == 1

    remaining = mm.get_episodic_events("P1", include_archived=False)
    # 1 permanent high-salience event + 1 Tier 1 daily summary
    assert len(remaining) == 2
    ids = {e.event_id for e in remaining}
    assert "EVT-HIGH" in ids
    assert any(e.event_type == "daily_summary" for e in remaining)
    store.close()


def test_traceability_hash_chain_detects_tampering() -> None:
    store = MemoryStore(":memory:")
    engine = DecisionTraceabilityEngine(store)

    engine.record_decision(
        stage="sandbox_validation",
        inputs_used=["MEM-1"],
        action_taken="reject_proposed_change",
        files_affected=["payment.py"],
        result="behavior_preservation_failed",
        outcome_status="rejected",
        explanation="Regression test failed",
        commit_sha="abc123",
        patch_hash="def456",
        sandbox_id="SBX-1",
        model_version="v1",
    )
    engine.record_decision(
        stage="approval_delivery",
        inputs_used=["MEM-1"],
        action_taken="deliver_verified_change",
        files_affected=["payment.py"],
        result="verified_and_delivered",
        outcome_status="delivered",
        explanation="All tests passed",
        commit_sha="abc124",
        patch_hash="ghi789",
        sandbox_id="SBX-2",
        model_version="v1",
    )

    assert engine.verify_chain() is True

    # Simulate tampering
    store.execute("UPDATE decision_traces SET explanation = 'Tampered' WHERE stage = 'sandbox_validation'")
    assert engine.verify_chain() is False
    store.close()


def test_pipeline_rejected_vs_delivered_memory_promotion() -> None:
    store = MemoryStore(":memory:")
    mm = MemoryManager(store)
    trace_engine = DecisionTraceabilityEngine(store)
    pipeline = CodingAgentPipeline(mm, trace_engine)

    # 1. Failed sandbox validation must NOT promote semantic facts
    res_fail = pipeline.run(
        project_id="P1",
        files_to_analyze=["services/payment.py"],
        proposed_change={
            "files": ["services/payment.py"],
            "verified_facts": [("PaymentService", "status", "optimized", "sandbox")],
        },
        sandbox_validator=lambda _: {"passed": False, "reason": "Regression test failed"},
    )
    assert res_fail["status"] == "rejected"
    assert mm.get_latest_semantic_facts("PaymentService") == []

    # 2. Passed sandbox validation promotes verified facts
    res_ok = pipeline.run(
        project_id="P1",
        files_to_analyze=["services/payment.py"],
        proposed_change={
            "files": ["services/payment.py"],
            "summary": "Safe optimization",
            "verified_facts": [("PaymentService", "status", "optimized", "sandbox")],
        },
        sandbox_validator=lambda _: {"passed": True},
    )
    assert res_ok["status"] == "delivered"
    facts = mm.get_latest_semantic_facts("PaymentService")
    assert len(facts) == 1
    assert facts[0].value == "optimized"
    assert trace_engine.verify_chain() is True
    store.close()


def test_metrics_and_cli(tmp_path) -> None:
    from ltm_agent.cli import main
    from ltm_agent.metrics import collect_metrics

    db_file = tmp_path / "prod.db"
    assert main(["--db", str(db_file), "init"]) == 0
    assert main(["--db", str(db_file), "verify-traces"]) == 0
    assert main(["--db", str(db_file), "stats"]) == 0

    store = MemoryStore(db_file)
    m = collect_metrics(store)
    assert m["decision_chain_valid"] is True
    assert m["semantic_facts_total"] == 0
    store.close()


def test_federation_grant_and_merge() -> None:
    from ltm_agent.federation import (
        get_accessible_memory,
        grant_memory_access,
        merge_agent_memory,
    )

    store = MemoryStore(":memory:")
    mm = MemoryManager(store)
    mm.record_episodic_event(
        EpisodicEvent(
            event_id="EVT-SRC-1",
            project_id="PROJ-A",
            event_type="sandbox_validation",
            description="Fixed race condition",
            files_affected=["worker.py"],
            result="passed",
            important=True,
        )
    )

    grant_memory_access(store, "PROJ-A", "PROJ-B", scope="all")
    accessible = get_accessible_memory(store, "PROJ-B")
    assert "PROJ-A" in accessible["accessible_sources"]
    assert len(accessible["episodic_events"]) == 1

    res = merge_agent_memory(store, "PROJ-A", "PROJ-B", node_id="node-2")
    assert res["status"] == "merged"
    assert res["merged_events"] == 1
    assert DecisionTraceabilityEngine(store).verify_chain() is True
    store.close()


def test_chatbot_adapter_and_http_regression() -> None:
    import json
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer

    from ltm_agent.adapters import ChatbotMemoryAdapter, openai_tool_schemas
    from ltm_agent.web import make_handler

    store = MemoryStore(":memory:")
    adapter = ChatbotMemoryAdapter(store, "PROJ-GPT")
    adapter.remember_fact("AuthService", "token_ttl", "3600s", source="gpt-agent")
    adapter.log_interaction("Verified JWT rotation", result="passed", important=True)
    ctx = adapter.build_system_context()
    assert "AuthService.token_ttl = 3600s" in ctx
    assert "Verified JWT rotation" in ctx

    schema = openai_tool_schemas()
    assert schema["openapi"] == "3.1.0"
    assert "/api/agent/ingest" in schema["paths"]

    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store))
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/projects",
            data=json.dumps({"name": "gpt-bot"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 201
            proj = json.loads(resp.read().decode("utf-8"))

        ingest_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/agent/ingest",
            data=json.dumps({"entity": "GPT", "field": "mode", "value": "strict"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-API-Key": proj["api_key"]},
            method="POST",
        )
        with urllib.request.urlopen(ingest_req) as resp:
            assert resp.status == 200

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/agent/schema") as resp:
            assert resp.status == 200
    finally:
        server.shutdown()
        server.server_close()
        store.close()
