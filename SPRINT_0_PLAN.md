# Sprint 0 Plan — PTC (Pydantic Telegram Council)

> Document covers Sprint 0 through Sprint 3 product backlog, shared architectural decisions from alignment, and the sequential-council contract.

---

## Sprint 0 — Foundation & Alignment (Current)

### Epic 1: Infrastructure & "Hello World"

**Goal:** The repository, git remote, documentation, issue tracker, and basic webhook shell exist and are verifiable.

| Task | Acceptance | Status |
|---|---|---|
| `ptc-fg4` — Verify git remote (`https://github.com/Acivar-Digital/PDH.git`) | `git remote -v` shows `origin` at PDH URL | ✅ Done |
| `ptc-fg4` — Create `.gitignore` (Python 3.14, beads artifacts, session files) | `__pycache__`, `.venv`, `.env`, `.pytest_cache`, `.ruff_cache`, `sessions/*.jsonl`, `sessions/*.md`, `.DS_Store` ignored | ✅ Done |
| `ptc-fg4` — Create `README.md` (PTC intro, architecture, LiteRouter proxy, components) | File exists; covers multi-agent deliberation, Pydantic AI, LiteRouter (`localhost:7766/v1`), FastAPI webhook, MD-twin, Logfire, beads | ✅ Done |
| `ptc-fg4` — Create `SPRINT_0_PLAN.md` (this file) | Full Sprint 0→3 backlog, 4 Epics, alignment decisions documented | ✅ Done |
| `ptc-fg4` — Create `CHANGELOG.md` (`v0.1.0` unreleased) | Initialized with `v0.1.0` Sprint 0 entry | ✅ Done |
| Initialize `bd` beads DB & confirm `.beads/` present | `.beads/config.yaml`, `.beads/metadata.json` exist; `bd prime` works | ✅ Done |

---

## Product Backlog Across Timeline (Tracked in Beads `bd`)

### Epic 1 — Live Pipeline & Telegram Agent Ingress (`ptc-db5`) [Sprint 1]

*Theme: Live Telegram ingress via Cloudflare tunnel, LiteRouter proxy connectivity, /start briefing, and first end-to-end persona loop.*

| Beads Ticket | Title & Scope | Sprint | Acceptance / DoD | Status |
|---|---|---|---|---|
| `ptc-db5.1` | Live Telegram Webhook receiver & tunnel verification | 1 | Live webhook receives updates; secret token & chat whitelist verified | Ready |
| `ptc-db5.2` | LiteRouter connection & healthcheck ping (`core/controls.py`) | 1 | Ping `http://localhost:7766/v1/models`; latency reported on `/health` | Ready |
| `ptc-db5.3` | End-to-end Single Persona Telegram Loop ('Hello World') | 1 | Telegram message triggers LiteRouter call; badged reply returned | Blocked by 5.1, 5.2 |
| `ptc-db5.4` | Telegram Command `/start` Onboarding Briefing & Session Initiation | 1 | `/start` outputs rich persona briefing; resets session ID | Blocked by 5.1 |

### Epic 2 — Sequential Council DAG & Dual Working Memory (`ptc-pvh`) [Sprint 2]

*Theme: Turn-based multi-agent council engine: dynamic Pydantic AI agents, sequential DAG execution (Creator -> Contrarian -> Synthesizer), dual JSONL/MD-twin working memory, per-chat deliberation queueing, and memory re-injection.*

| Beads Ticket | Title & Scope | Sprint | Acceptance / DoD | Status |
|---|---|---|---|---|
| `ptc-pvh.1` | Dual Working Memory Persistence (`sessions/*.jsonl` + MD Twin Bridge) | 2 | Raw turn transcripts in JSONL; markdown twins rendered via transformer | Ready |
| `ptc-pvh.2` | Pydantic AI Dynamic Agent Factory & Declarative Tool Registry | 2 | `council/agents.py` loads `personas.yaml` + dynamic tools (`search`, `state_inspect`) | Ready |
| `ptc-pvh.3` | Sequential Deliberation DAG Runner (Creator -> Contrarian -> Synthesizer) | 2 | Sequential execution with zero inter-turn artificial pacing delay; badged replies | Blocked by 2.1, 2.2, 1.3 |
| `ptc-pvh.4` | Per-Chat Deliberation Queue & Immediate Waiting Notice | 2 | Simultaneous messages queued per chat; immediate 'Council is deliberating' alert | Blocked by 2.3 |
| `ptc-pvh.5` | Working Memory Re-injection via `ModelRequest` | 2 | MD twin prepended into `message_history` via `ModelRequest(parts=[UserPromptPart(...)])` | Blocked by 2.1, 2.3 |

### Epic 3 — Telemetry, Observability & Resilience (`ptc-17z`) [Sprint 3]

*Theme: Every webhook call, proxy request, agent round, and reply is observable; mid-deliberation failures are handled gracefully.*

| Beads Ticket | Title & Scope | Sprint | Acceptance / DoD | Status |
|---|---|---|---|---|
| `ptc-17z.1` | Logfire Turn Tracing (Tokens, Latency, Personas) | 3 | Spans capture token usage, duration, and persona metadata | Blocked by 2.3 |
| `ptc-17z.2` | Tenacity Retry Wrapper for LiteRouter Drops | 3 | Transient 502/503/504 or timeout retried up to 3x with exponential backoff | Blocked by 2.3 |
| `ptc-17z.3` | Mid-Deliberation Failure Handling & Transcript Preservation | 3 | If agent fails, post Telegram alert, preserve partial transcript, release queue lock | Blocked by 3.2, 2.4 |
| `ptc-17z.4` | Deliberation Metrics & Cost/Token Attribution | 3 | Cost and token consumption metrics logged per deliberation cycle | Blocked by 3.1 |

### Epic 4 — Hardening, Combinatorial Testing & Production (`ptc-zal`) [Sprint 4]

*Theme: Combinatorial Telegram bot testing, failure injection, memory roundtrips, and production daemon configuration.*

| Beads Ticket | Title & Scope | Sprint | Acceptance / DoD | Status |
|---|---|---|---|---|
| `ptc-zal.1` | Combinatorial Telegram Ingress & Chunking Test Suite | 4 | Parametrized pytest tests for length, chunking, HTML escapes, unauthorized chats | Blocked by 1.1 |
| `ptc-zal.2` | DAG Failure Injection & Recovery Test Suite | 4 | Simulated failure during Contrarian turn verifies transcript preservation & lock release | Blocked by 3.3 |
| `ptc-zal.3` | Memory Roundtrip & Transformer Consistency Test Suite | 4 | Verify JSONL to MD twin roundtrip preserves argument chronology and citations | Blocked by 2.5 |
| `ptc-zal.4` | Production Systemd Service & Cloudflare Tunnel Runner | 4 | Production unit file / compose daemon for headless 24/7 background execution | Blocked by 3.3 |

---

## Shared Understanding — Architectural Decisions (From Alignment)

These decisions were made during Sprint 0 alignment and must not change without a new bead and updated `SPRINT_0_PLAN.md`.

| Decision | Rationale | Impact |
|---|---|---|
| **Python 3.14** | Latest stable; modern `typing`, `asyncio`, `httpx`; strict contracts with Pydantic AI | All code must pass `python --version` >= 3.14 |
| **LiteRouter proxy** (`localhost:7766/v1`) | Centralized control: model routing, rate limits, token tracking, cost attribution | All model requests go through proxy; no direct OpenAI / Anthropic keys in agent code |
| **Centralized control sheet** (`control_sheet.yaml` or `.env`-derived config) | Personas, prompts, and tool mappings are data, not code | Allows runtime reconfiguration without redeploy |
| **Declarative personas YAML** (`personas.yaml`) | Each agent is a data record: `name`, `description`, `system_prompt`, `allowed_tools` | Adding a new agent = adding a YAML entry; no Python class rewrite |
| **Declarative tool registry** (`tool_registry.yaml`) | Tools registered by name with Pydantic schema; agent selects by reference | Prevents unregistered tool calls; traceable via Logfire |
| **Per-chat deliberation queueing** | One sequential round per chat; agents do not interleave with other chats | Keeps transcripts clean; avoids cross-contamination |
| **Telegram sequential badged replies** | Each agent reply is tagged `[AgentName] R{n}` | Replayable, auditable; users know which agent spoke and in which round |
| **MD-twin memory re-injection** | Working memory serialized to `.md`; reloaded before next agent round | Memory survives process restarts; human-readable audit trail |
| **Beads (`bd`) task tracking** | Durable Dolt-backed issue DB; `bd prime` for session context | No markdown TODO lists; no memory in `MEMORY.md` files |

---

## Sprint 0 Verification (Self-Audit)

- [x] Git remote set to `https://github.com/Acivar-Digital/PDH.git`
- [x] `.gitignore` covers Python 3.14 caches, `.venv`, `.env`, `.pytest_cache`, `.ruff_cache`, `sessions/*.jsonl`, `sessions/*.md`, `.DS_Store`
- [x] `README.md` exists and introduces PTC (multi-agent deliberation, Pydantic AI, LiteRouter, FastAPI, MD-twin, Logfire)
- [x] `SPRINT_0_PLAN.md` documents Sprint 0 → Sprint 3 backlog, 4 Epics, and shared alignment decisions
- [x] `CHANGELOG.md` initialized (`v0.1.0` unreleased) with Sprint 0 entry
- [x] `.beads/` present and `bd prime` functional
- [x] `bd show ptc-fg4` verifies ticket exists and references this sprint
