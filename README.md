# LTM Coding Agent (`ltm-coding-agent`)

An LTM-inspired **5-Layer Memory & Decision Traceability** subsystem for AI coding agents, chatbots, and GPT agents.

## Architecture

```mermaid
flowchart TD
    L0["Layer 0: Identity & System Rules (Immutable)"] --> WM["Layer 4: Working Memory (Per-Execution)"]
    L1["Layer 1: Semantic Memory (Versioned Facts)"] --> WM
    L2["Layer 2: Episodic Memory (Tier 0-3 + Archive)"] --> WM
    L3["Layer 3: Procedural Memory (Single Active Routine)"] --> WM

    WM --> P["5-Stage Pipeline: Analyze -> Propose -> Impact -> Sandbox -> Deliver"]
    P -->|Verified Only| L1
    P -->|All Outcomes| L2
    P -->|Hash-Chained| DT["Decision Traceability Engine (SHA-256)"]

    FED["Multi-Node Federation (Grants & Merge)"] <--> L2
    GPT["Chatbot / GPT Adapter (/api/agent/schema)"] <--> FED
```

1. **Layer 0 — Identity & System Rules (`ltm_agent/models.py`)**: Immutable rules governing agent behavior (manual config only).
2. **Layer 1 — Project Semantic Memory (`ltm_agent/memory_manager.py`)**: Versioned repository facts with `source`, `version`, `superseded_by`, and `verified` flags. Updates supersede prior versions rather than duplicating.
3. **Layer 2 — Episodic Memory (`ltm_agent/compaction.py`)**: Execution history with Tier 0 (raw) → Tier 1 (daily summary) → Tier 2 (weekly) → Tier 3 (permanent high-salience extracts). Raw records are archived in `episodic_archive`.
4. **Layer 3 — Procedural Memory (`ltm_agent/memory_manager.py`)**: Reusable workflows enforcing a single active version per routine while archiving history.
5. **Layer 4 — Working Memory (`ltm_agent/pipeline.py`)**: Ephemeral per-execution context rebuilt for each run; only verified outcomes are promoted.
6. **Decision Traceability Engine (`ltm_agent/traceability.py`)**: Append-only `DEC-*` ledger with SHA-256 cryptographic hash chaining (`prev_hash`, `entry_hash`, `commit_sha`, `patch_hash`, `sandbox_id`, `model_version`) and `verify_chain()` tamper detection.
7. **Multi-Node Federation & Merging (`ltm_agent/federation.py`)**: Cross-agent memory access grants (`memory_grants`) and audited memory merging (`merge_agent_memory()`).
8. **Universal Chatbot / GPT Adapter (`ltm_agent/adapters.py`)**: `ChatbotMemoryAdapter` and OpenAPI 3.1 schema (`GET /api/agent/schema`) for Custom GPT Actions and LLM function calling.

## Quick Start (Docker)

```bash
docker compose up -d --build
```

Open **http://127.0.0.1:8080** to access the **LTM // Memory & Decision Ledger** web console.

## CLI Usage

```bash
PYTHONPATH=. python3 -m ltm_agent.cli init
PYTHONPATH=. python3 -m ltm_agent.cli stats
PYTHONPATH=. python3 -m ltm_agent.cli verify-traces
PYTHONPATH=. python3 -m ltm_agent.cli compact --project-id PROJECT-01
PYTHONPATH=. python3 -m ltm_agent.cli export
PYTHONPATH=. python3 -m ltm_agent.cli serve --host 127.0.0.1 --port 8080
```

## API Endpoints

- `GET /api/metrics` — Memory health, stale fact rate, and hash-chain status.
- `GET /api/snapshot` — Full JSON audit snapshot.
- `POST /api/projects` — Create a project and generate an `ltm_live_...` API key.
- `POST /api/agent/ingest` — Ingest a semantic fact or episodic event (`X-API-Key` header).
- `GET /api/agent/memory` — Retrieve own + granted cross-agent memory (`X-API-Key` header).
- `GET /api/agent/schema` — OpenAPI 3.1 schema for GPT Agents / Custom GPTs.
- `POST /api/grants` — Grant one agent access to another agent's memory.
- `POST /api/merge` — Merge granted memory from a source agent into a target agent.

## Tests

```bash
PYTHONPATH=. pytest -v
```
