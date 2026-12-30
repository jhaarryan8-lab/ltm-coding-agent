"""Universal adapter for integrating ltm-coding-agent with any chatbot or GPT agent."""

from __future__ import annotations

from typing import Any

from ltm_agent.federation import get_accessible_memory
from ltm_agent.memory_manager import MemoryManager
from ltm_agent.models import EpisodicEvent
from ltm_agent.store import MemoryStore


def openai_tool_schemas(base_url: str = "http://127.0.0.1:8080") -> dict[str, Any]:
    """Return OpenAI-compatible function/OpenAPI schema for GPT Agents & Custom GPTs."""
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "LTM Coding Agent Memory API",
            "version": "0.1.0",
            "description": "5-layer persistent memory and cross-agent federation API.",
        },
        "servers": [{"url": base_url}],
        "paths": {
            "/api/agent/memory": {
                "get": {
                    "operationId": "getAgentMemory",
                    "summary": "Retrieve verified semantic facts and accessible episodic events.",
                    "security": [{"ApiKeyAuth": []}],
                    "responses": {"200": {"description": "Accessible memory payload"}},
                }
            },
            "/api/agent/ingest": {
                "post": {
                    "operationId": "ingestAgentMemory",
                    "summary": "Store a verified semantic fact or episodic event.",
                    "security": [{"ApiKeyAuth": []}],
                    "responses": {"200": {"description": "Recorded memory item"}},
                }
            },
        },
        "components": {
            "securitySchemes": {
                "ApiKeyAuth": {
                    "type": "apiKey",
                    "in": "header",
                    "name": "X-API-Key",
                }
            }
        },
    }


class ChatbotMemoryAdapter:
    """Drop-in memory adapter for any chatbot, GPT agent, or LLM pipeline."""

    def __init__(self, store: MemoryStore, project_id: str) -> None:
        self.store = store
        self.project_id = project_id
        self.memory = MemoryManager(store)

    def remember_fact(self, entity: str, field: str, value: str, source: str = "chatbot") -> str | None:
        fact = self.memory.upsert_semantic_fact(entity, field, value, source=source)
        return fact.fact_id

    def log_interaction(self, summary: str, result: str = "recorded", important: bool = False) -> str:
        import uuid

        evt = self.memory.record_episodic_event(
            EpisodicEvent(
                event_id=f"EVT-{uuid.uuid4().hex[:8].upper()}",
                project_id=self.project_id,
                event_type="chatbot_interaction",
                description=summary,
                files_affected=[],
                result=result,
                important=important,
            )
        )
        return evt.event_id

    def build_system_context(self) -> str:
        """Format accessible memory as a compact system prompt block for any LLM/GPT."""
        mem = get_accessible_memory(self.store, self.project_id)
        facts = [f"- {f['entity']}.{f['field']} = {f['value']} (v{f['version']})" for f in mem["semantic_facts"]]
        events = [f"- [{e['result']}] {e['description']}" for e in mem["episodic_events"][:5]]
        return (
            "## Persistent Project Memory\n"
            + ("\n".join(facts) if facts else "- No semantic facts recorded.")
            + "\n\n## Recent Episodic History\n"
            + ("\n".join(events) if events else "- No recent events.")
        )
