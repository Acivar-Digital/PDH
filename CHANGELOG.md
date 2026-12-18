# Changelog

All notable changes to **PTC — Pydantic Telegram Council** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- `council/streaming.py`: Server-Sent Events (SSE) streaming runner and Pydantic v2 payload models (`DeliberationRequest`, `CouncilPhasePayload`, `TokenDeltaPayload`, `TurnCompletePayload`, `DeliberationCompletePayload`) emitting sequential Creator $\rightarrow$ Contrarian $\rightarrow$ Synthesizer deliberation events.
- `council/static/index.html`: Sovereign, zero-CDN Council Deliberation Chamber web UI featuring a responsive 3-panel debate layout (Creator Thesis, Contrarian Critique, Synthesizer Consensus Verdict), live SSE event parsing, and zero exposed model/effort controls.
- `tests/test_web_chamber.py`: Comprehensive test suite verifying Chamber UI serving, `/health`, `/api/deliberate` SSE event sequence, validation errors, and session retrieval (179 total tests passing).
- Renamed `scripts/server/` to `scripts/telegram/` for Telegram webhook service lifecycle (`start.sh`, `stop.sh`, `restart.sh`, `status.sh`).
- Created `council/web.py` exposing `app = agent.to_web(allowed_hosts=["*"])` with configurable `COUNCIL_WEB_PERSONA` (defaults to `synthesizer`).
- Added `scripts/web/` (`start.sh`, `stop.sh`, `restart.sh`, `status.sh`) to manage Pydantic AI Browser Chat UI on port `7932` in tmux session `council-web`.
- Updated `.agents/skills/council-ops/SKILL.md` lifecycle runbooks (telegram/web script references, web chat lifecycle commands, network topology notes).
- Added `test_council_web_app_initialization` in `tests/test_infra.py`.
- Added `WebTranscriptMiddleware` in `council/web.py` to stream-capture and persist web chat turns into `sessions/<chat_id>/<session_id>.jsonl` and `.md` twins on every turn.
- Added support for `X-Chat-ID` and `X-Session-ID` headers with automatic defaults (`COUNCIL_WEB_CHAT_ID`, `web-<id>`).
- Added unit test `test_web_transcript_middleware_persists_turn` in `tests/test_infra.py`.
- Modernization to Pydantic AI 2.0+ (`pydantic-ai>=2.46.0`, `pydantic-ai-harness>=0.33.0`) and Pydantic V2 (`pydantic==2.13.5`).
- Attached `web_search` tool to all Council personas (`creator`, `contrarian`, `synthesizer`) in `personas.yaml`.
- Updated `council/agents.py` to resolve declarative tool instances using `get_tool_instance`.
- Updated `tests/test_agents.py` with `web_search` in `EXPECTED_TOOLS` for all personas.
- Strict AST anti-slop guardrails: Radon CC <= 5, nesting depth <= 3, `model_config = ConfigDict(extra="forbid")`, PEP 695 type aliases (`type Foo = Bar`), zero `typing.Any`.
- Zero-network test firewall: `tests/conftest.py` sets `models.ALLOW_MODEL_REQUESTS = False` globally (autouse fixture) preventing all live model endpoint calls during tests.
- Layered boundary airlock: webhooks routed through before-validator (airlock) layer; `extra="forbid"` preserved on all Pydantic contracts (no facade relaxation).
- Nudge x1 + same-facade fallback: retry strategy tightened to single nudge; fallback uses identical facade (no new model contracts introduced).
- `council/context.py`: estimator/truncation filter with thinking suppression; `TokenPolicy` / `ContextBudgets` centralized; consumer rewiring (telemetry cost, telegram chunk/timeout, resilience module).
- Personas: `include_reasoning` flags added to persona definitions (manual / 00–03 reference set).
- Tests reconciled to same-facade contract: 158 passed.
- `.agents/skills/council-ops/SKILL.md` — Zero-delay operational hub and emergency triage playbook for Pydantic Telegram Council. Includes rapid diagnostic table, architectural file map, network topology, and 5 emergency runbooks (server dead, model down, webhook 401/403, Cloudflare tunnel down, guardrail failures) to eliminate repository wandering during fire-fights.
- `.agents/skills/coding/SKILL.md` — Council Python engineering handbook and AST compliance transformation recipes (Radon CC <= 5, nesting depth <= 3, `model_config = ConfigDict(extra="forbid")`, zero `Any`, no silent fallbacks).
- `guard/` — Standalone AST anti-slop guardrail suite with 5-stage verification runner and 224 unit tests.
- `.opencode/plugins/workflow_guard.ts` & `.opencode/plugins/clean_python.ts` — Automated compliance hooks intercepting agent context and Python file modifications.
- `AGENTS.md` & `CLAUDE.md` — Mandated zero-scouring operational policy directing agents to `council-ops` for instant operational guidance.
- `README.md` — PTC introduction, architecture overview (multi-agent deliberation council, Pydantic AI, LiteRouter inference gateway `http://localhost:7766/v1`, FastAPI webhook receiver, MD-twin working memory bridge, Logfire observability), component reference table, conventions, and repository structure.
- `SPRINT_0_PLAN.md` — Full Sprint 0 → Sprint 3 Product Backlog (4 Epics):
  - Epic 1: Infrastructure & "Hello World"
  - Epic 2: Sequential Council DAG & MD-Twin
  - Epic 3: Telemetry, Memory & Logfire
  - Epic 4: Hardening & Testing
- Shared understanding architectural decisions documented (Python 3.14, LiteRouter proxy, centralized control sheet, declarative personas YAML + tool registry, per-chat deliberation queueing, Telegram sequential badged replies, MD-twin memory re-injection, beads task tracking).
- `.gitignore` — Python 3.14 comprehensive ignore: `__pycache__`, `.venv`, `.env`, `.pytest_cache`, `.ruff_cache`, `sessions/*.jsonl`, `sessions/*.md`, `.DS_Store`, and beads artifacts (`.dolt/`, `*.db`, `*.gate.lock*`).
- `CHANGELOG.md` — initialized with `v0.1.0` unreleased entry for Sprint 0.
- `council/tools.py`: Implemented `gemini_web_search_tool` using LiteRouter `gemini-3.5-flash-lite:generateContent` with Google Search Grounding (`{"google_search": {}}`) and citation extraction (`groundingMetadata`).
- `council/tools.py`: Instantiated native Pydantic AI `Tool` instance `web_search_tool` and registered in `TOOL_REGISTRY`, `INSTANTIATED_TOOLS`, and `get_tool_instance()`.
- `core/config.py`: Added `LITEROUTER_SEARCH_URL`, `LITEROUTER_SEARCH_DIRECTIVE`, `LITEROUTER_SEARCH_TIMEOUT_SECONDS`, and `MODEL_WEB_SEARCH`.
- `core/controls.py`: Aliased `gemini_flash = gemini_flash_low` (`gemini-3.8-flash-low`), allocated `web_search_model` on `ControlSheetSchema`, `_CONTROL_SHEET_DICT`, and updated `get_model()` factory to resolve `MODEL_WEB_SEARCH` and `web_search`.
- `core/test_model_readiness.py`: Added `web_search_model` to `PRODUCTION_ROLES` and audited all 5 production models online.
- `_docs/web_search.md`: Architecture and payload specification for LiteRouter Google Search Grounding.

### Changed
- `council/web.py`: Refactored to replace single-agent Vercel `agent.to_web()` demo with the full sovereign Council Deliberation Chamber (`GET /`, `GET /health`, `POST /api/deliberate`, `GET /api/session/{session_id}`).
- `scripts/web/start.sh`: Updated readiness polling to verify `/health` and chamber title, and modernized active service banner.
- Git remote `origin` verified and set to `https://github.com/Acivar-Digital/PDH.git`.
- Persona tool pruning: `search` stub (`search_tool`, `SearchFinding`, `SearchFindings`) removed from `council/tools.py` and `personas.yaml`; `TOOL_REGISTRY` retains only `state_inspect` to eliminate agent token waste.
- `tests/test_agents.py`: Added test assertions for `web_search` in `TOOL_REGISTRY`, `INSTANTIATED_TOOLS`, and empty query rejection.
- `tests/test_infra.py`: Added `web_search_model` assertion in control sheet singleton test.

### Fixed
- Modernization pass completes 9 modernization tickets; all beads issues verified closed (no open/in-progress issues remaining in `.beads` Dolt DB).
- Refactored `council.memory` to organize session transcripts into clean per-chat subdirectories (`sessions/<chat_id>/<session_id>.md` and `.jsonl`) with legacy path fallback.
- Exported `get_session_paths` in `council.memory`.
- Added autouse `isolate_sessions_dir` fixture in `tests/conftest.py` so test suites execute in temporary directories without polluting the workspace `sessions/` directory.
- Updated `.gitignore` to match recursive session artifacts (`sessions/**/*.jsonl`, `sessions/**/*.md`).
- Migrated existing workspace deliberations into `sessions/123456789/` and `sessions/98765432/`, removing 87 mock test run dump files.

---

## [v0.2.0] — Sprint 1: Live Pipeline & Telegram Agent Ingress — 2026-09-22

### Added
- `council/session.py` — In-memory per-chat session UUID lifecycle management (`create_session`, `get_session_id`, `reset_session`) establishing the session contract for working memory transcripts.
- `council/runner.py` — Deliberation execution runner featuring `format_badged_reply` (`<b>[{agent_name}] R{round_num}</b>`) and `run_creator_turn` executing single-turn deliberation via LiteRouter.
- `tests/test_council_loop.py` — Combinatorial unit test suite covering session tracking, badged formatting, prompt validation, mock agent execution, and webhook deliberation failure paths (10 passing tests).

### Changed
- `api/webhooks.py`:
  - Enriched `/start` command dispatch with `format_onboarding_briefing` introducing Creator, Contrarian, and Synthesizer personas, and initiating a unique session UUID.
  - Connected general incoming Telegram messages to the Creator deliberation loop with typing indicators and deterministic HTML badged replies (`<b>[Creator] R1</b>`).
  - Added graceful deliberation error handling with user-facing Telegram alerts.
- `tests/test_infra.py` — Updated webhook ingress assertions for `creator_replied` status and onboarding session UUID verification.

### Closed Issues
- `ptc-db5` (EPIC 1: Live Pipeline & Telegram Agent Ingress)
- `ptc-db5.3` (Sprint 1 - E1.3: End-to-end Single Persona Telegram Loop 'Hello World')
- `ptc-db5.4` (Sprint 1 - E1.4: Telegram Command /start Onboarding Briefing & Session Initiation)

---

## [v0.1.0] — Sprint 0 — 2026-09-22

### Added
- Repository setup for PTC (Pydantic Telegram Council): multi-agent turn-based deliberation powered by Pydantic AI.
- LiteRouter inference gateway reference (`http://localhost:7766/v1`).
- FastAPI webhook receiver placeholder architecture.
- MD-twin working memory bridge contract (serialize `.md` → reload into agent context).
- Logfire observability contract (structured telemetry for webhook ingestion, proxy calls, agent rounds, and reply emission).
- Beads (`bd`) task tracking initialized (`.beads/`); `bd prime` available.
- `ptc-fg4` bead completed: repository setup, `.gitignore`, `README.md`, `SPRINT_0_PLAN.md`, `CHANGELOG.md`.

---

*Future releases: completed in v0.3.0 / v0.4.0 / v0.5.0. Vocabulary: **Pydantic Telegram Council** (PTC).*

---

## [v0.3.0] — Sprint 2 — Epic 2: Sequential Council DAG & Dual Working Memory — 2026-09-22

### Added
- `council/memory.py`: Dual working memory bridge (JSONL + Markdown twins) — strict `TurnTranscriptRecord` (`session_id`, `turn_index`, `persona`, `message`, `tokens`, `cost_usd`, `latency_ms`); `append()` writes `.jsonl` + `.md` twin; `load()` validates chronology and rejects malformed / cross-session records; `render()` produces structured markdown twin.
- `council/tools.py`: Declarative tool registry (`register()` / `get_registry()`) with Pydantic `RegisteredTool` contracts (`name`, `description`, `parameters`, callable); zero `Any`; YAML export for persona mapping.
- `council/agents.py`: Dynamic Pydantic AI agent factory (`build_agent(name, persona, model, registry, memory_bridge)`) with persona-bound system prompts; safe optional persona access (`# type: ignore` banned).
- `council/dag.py`: Sequential Deliberation DAG (`DeliberationGraph`) — Creator → Contrarian → Synthesizer; `run_sequential()` accumulates transcripts; `DeliberationResult` aggregates outputs.
- `council/queue.py`: Per-chat deliberation lock (`ChatQueue`) singleton; `enqueue()` with `deliberation_lock`; `wait_callback` emits immediate `<i>Waiting for [Persona]...</i>` notices.
- Working memory re-injection: `ModelRequest` rebuilt from `TurnTranscriptRecord`; `UserPromptPart` injects reconstructed agent context.

### Vocabulary
- **Pydantic Telegram Council** (PTC) — vocabulary aligned across docs, config, and tests.

---

## [v0.4.0] — Sprint 3 — Epic 3: Telemetry, Observability & Resilience — 2026-09-22

### Added
- `council/resilience.py`: Tenacity retry wrapper (`run_with_retry`) for LiteRouter network drops — 3 retries, exponential backoff with jitter; `RetryError` on exhaustion; tests: second-attempt success (`test_run_with_retry_succeeds_on_second_attempt`), three-exhausted failure (`test_run_with_retry_raises_after_three_exhausted_attempts`).
- `council/telemetry.py`: Custom Logfire turn tracing (`trace_persona_turn`: persona, round, tokens, `cost_usd`, `latency_ms`, model, session); `calculate_deliberation_metrics()` aggregates totals; `log_deliberation_summary()` structured session-scoped emission.
- `council/dag.py`: Mid-deliberation failure handling (`run_with_failure_recovery`) — partial `.jsonl` + `.md` preserved; raises `DeliberationPartialFailure` with retained transcript state; `test_mid_deliberation_failure_preserves_transcript`.

---

## [v0.5.0] — Sprint 4 — Epic 4: Hardening, Combinatorial Testing & Production — 2026-09-22

### Added
- Combinatorial Telegram ingress & chunking (`tests/test_infra.py`): 4096+ payload chunking, malformed HTML (`test_webhook_malformed_html`), non-whitelisted chat drop (`test_webhook_unauthorized_chat_id_silent_drop`), replay/dedup (`test_webhook_deduplication_replay_protection`), origin IP validation, missing `chat_id` graceful handling.
- DAG failure injection & cascading recovery (`tests/test_dag.py`): persona failure injection, partial transcript preservation, retry-exhaustion sequential recovery, cascading lock validation (`test_dag_cascading_failure_preserves_partial_state`).
- Memory roundtrip & transformer consistency (`tests/test_memory_roundtrip.py`, `tests/test_memory.py`): JSONL identity (`test_jsonl_serialization_identity`), markdown twin determinism (`test_markdown_twin_deterministic_and_structured`), multi-round continuity (`test_multi_round_continuity`), unicode nested markdown (`test_special_characters_unicode_nested_markdown`), `ModelRequest` reinjection (`test_reinjection_into_model_request`).
- Production runner: `systemd/council.service` (`Restart=always`, env file, hardening flags); `docker-compose.yml` (council + `cloudflared` tunnel daemon, healthcheck); `Dockerfile` (`python:3.14-slim` + `uv`, port `8000`, `uvicorn`); `.env.example` (LiteRouter endpoint, Logfire reference).

---
