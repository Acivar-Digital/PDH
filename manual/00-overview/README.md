# Council — 00 Overview

> Pydantic Telegram Council: deterministic deliberative agent pipeline.

## What it is

A sequential three-persona deliberation DAG (`council/dag.py`) backed by Pydantic AI agents (`council/agents.py`) bound to `personas.yaml`. Each chat (`chat_id`) gets its own serialized queue (`council/queue.py`: `ChatDeliberationQueue`, per-chat `asyncio.Lock`). Consensus is the synthesizer's final `content` (`DeliberationResult.consensus_text`).

## Creator → Contrarian → Synthesizer flow

`run_council_deliberation()` in `council/dag.py`:

1. **Creator** (`creator` agent) → proposal (`_run_creator_step`).
2. **Contrarian** (`contrarian` agent) → challenge against creator output (`_run_contrarian_step`).
3. **Synthesizer** (`synthesizer` agent) → consensus weighing both (`_run_synthesizer_step`).

Sequence is strict; `CouncilDeliberationError` captures completed turns on any persona failure. Resilience (`council/resilience.py`): `run_with_retry` (3 attempts, exponential), `run_with_nudge` (one blank-retry), `run_with_fallback` (primary Antigravity facade reuse: same `gemini-3.8-flash-low` model on `ANTIGRAVITY_MANAGER_URL` — no LiteRouter swap, no new model string).

## Dual memory (JSONL + MD)

`council/memory.py`: per `(chat_id, session_id)`:

- `SESSIONS_DIR / <stem>.jsonl` — append-only `TurnTranscriptRecord` ledger (`model_dump_json()` line-by-line; `load_turn_history()` validates each line with `model_validate_json`).
- `SESSIONS_DIR / <stem>.md` — Markdown twin (`render_md_twin()`), regenerated synchronously after every `append_turn_record()`.

`TurnTranscriptRecord` (`memory.py` line 14): `turn_id`, `chat_id`, `session_id`, `persona`, `round_num`, `timestamp`, `content`, `tokens_used`. Zero synthetic defaults; `extra="forbid"` enforced.

## Per-chat queue

`council/queue.py`: one process-wide `ChatDeliberationQueue` (`_CHAT_QUEUE`). `submit_deliberation()` acquires `chat_id`-level `asyncio.Lock` so concurrent deliberations on different chats run in parallel but same-chat runs serialize. Lock state exposed via `is_deliberating()`.

## Telemetry / resilience one-liners

- Telemetry: `council/telemetry.py`. `DeliberationMetrics` (total/request/response tokens, `estimated_cost_usd` via `TokenPolicy.prompt_rate_per_m`, per-persona `persona_tokens`). `trace_persona_turn()` wraps each persona call with `logfire.span` recording latency (`perf_counter`) + token usage (`RunUsage`). `log_deliberation_summary()` emits structured event (`council.telemetry.summary`).
- Resilience: bounded retries (max 3), blank-output nudge (exactly once), fallback reuses primary Antigravity facade (`gemini-3.8-flash-low` on `ANTIGRAVITY_MANAGER_URL` — same facade, no LiteRouter swap, no extra model string), loud failure (`EmptyOutputError`, `CouncilDeliberationError`). No silent `None`/empty defaults (`coding/SKILL.md` Gate 8).

## MVP boundaries

Actual state today (verified from source):

- Agents bound to `OpenAIChatModel` via `core/controls.py` (`gemini-3.8-flash-low` on `ANTIGRAVITY_MANAGER_URL` / `LITEROUTER_BASE_URL`).
- Context budget (`ContextBudgets` in `core/controls.py`): `max_tokens=16000`, `max_history_tokens=8000`, `reserve_tokens=2000`, `chunk_ceiling=4000`, `timeout_s=120.0`. Budget validation: `max_history_tokens + reserve_tokens <= max_tokens`.
- Truncation: `truncate_history_to_budget()` (`context.py`) — newest-kept, drop-oldest (`_take_newest_within_budget()` iterates `reversed(turns)`).
- Reasoning filter: `filter_thinking_parts()` (`context.py`) strips `ThinkingPart` entries per persona (`personas.yaml`: `creator`/`contrarian` `true`; `synthesizer` `false`).
- Consensus: plain-text (`DeliberationResult.consensus_text` = synthesizer `content`).
- Summariser / structured-output extractor: deferred post-MVP (not in `dag.py`, `resilience.py`, or `telemetry.py`).
- Memory: JSONL + MD only (no external DB sync). `append_turn_record()` performs 2 sync disk I/O ops (JSONL append + MD render); a full 3-persona round = ~3 turns + 3 MD renders ≈ 9 ops. `O(n²)` warning applies when history loads grow unbounded (each turn reads all prior `jsonl` lines).
