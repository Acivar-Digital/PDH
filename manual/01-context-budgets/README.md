# Council — 01 Context Budgets (POINT 3 spec)

> Matches the POINT 3 design slice referenced by `ctx-memory`, `ctx-dag-queue`, `ctx-agents`, `ctx-telemetry`, `ctx-md-transformer`, `ctx-hard-answers`. All references verified against current source.

## Token estimation (`estimate_tokens`)

`council/context.py` line 26–28:

```python
def estimate_tokens(text: str) -> int:
    return len(text) // 4
```

Starter heuristic — chars divided by 4. Used by `_take_newest_within_budget()` (line 31–43), `truncate_history_to_budget()` (line 46–51), and `truncate_memory_to_budget()` in `core/controls.py` if rewired.

## Budget contract (`ContextBudget`, `ContextBudgets`)

- `ContextBudget` (`council/context.py` line 18–23): `max_tokens: int = Field(gt=0)`; `model_config = ConfigDict(extra="forbid", validate_assignment=True, frozen=True)`.
- `ContextBudgets` (`core/controls.py` line 271–286): `max_tokens` (16000), `max_history_tokens` (8000), `reserve_tokens` (2000), `chunk_ceiling` (4000), `timeout_s` (120.0); `@model_validator(mode="after")` enforces `max_history_tokens + reserve_tokens <= max_tokens`.
- `TokenPolicy` (`core/controls.py` line 289–317) mirrors the same split plus cost rates (`prompt_rate_per_m=0.50`, `completion_rate_per_m=1.50`).

## Truncation behavior (drop-oldest, newest-kept)

`_take_newest_within_budget()` (`context.py` line 31–43): iterates `reversed(turns)`, accumulates `estimate_tokens(turn.content)` until budget exceeded — keeps newest turns; oldest dropped. `truncate_history_to_budget()` (line 46) validates through `ContextBudget` first. Zero synthetic defaults; empty history returns `[]` (line 41–42) rather than dummy records.

## ThinkingPart filter + `include_reasoning` per persona

- `filter_thinking_parts()` (`context.py` line 73–79): if `include_reasoning` is `True` returns `list(requests)` unmodified; else strips `ThinkingPart` via `_strip_request()` (line 54) / `_strip_response()` (line 60) using `dataclasses.replace()`.
- Persona flags (`personas.yaml`): `creator` `true`, `contrarian` `true`, `synthesizer` `false`. `dag.py` line 267 applies `_include_reasoning_for(persona_key)` per turn before injecting `filtered_history` into the agent.

## Re-injection header (`_build_prior_memory_history`, `_render_kept_memory`)

`council/dag.py` line 127–152:

```python
def _build_prior_memory_history(...): ...
    return [ModelRequest(parts=[UserPromptPart(content=f"=== PRIOR COUNCIL WORKING MEMORY ===\n{prior_memory}")])]
```

When `total_estimate > budgets.max_history_tokens`, truncated via `truncate_history_to_budget()` and rendered by `_render_kept_memory()` (line 127); otherwise full `render_md_twin()`. The `ModelRequest` header shape (`UserPromptPart` with explicit `=== ... ===` delimiter) is injected into `message_history` before the agent call (`_run_agent_turn()` line 266).

## Disk I/O reality (9 ops / round sync)

`council/memory.py` line 59–68 (`append_turn_record()`): JSONL append (`open("a")` + `model_dump_json()` line + newline) + `render_md_twin()` (line 129: `md_path.write_text()`). Per persona = 2 sync ops. A 3-persona round (`creator` → `contrarian` → `synthesizer`) = 6 append/render pairs; plus initial load (`load_turn_history()` line 71: read JSONL line-by-line), initial MD render, and budget estimation (`sum(estimate_tokens(...))` in `dag.py` line 140) ≈ 9 sync disk I/O ops. No batching; each turn synchronously refreshes both artifacts.

## `O(n²)` warning

History grows unbounded (append-only JSONL in `memory.py`). `load_turn_history()` reads the full file line-by-line (`for line in handle`); `_take_newest_within_budget()` scans `reversed(turns)` per truncation call; budget estimations (`sum(estimate_tokens(...))` in `dag.py` line 140) scale linearly with total turns. Without summariser compression, each additional round increases read cost over all prior rounds — quadratic growth in total history processing.

## Summariser: explicitly DEFERRED post-MVP

Not present in `council/dag.py`, `resilience.py`, `telemetry.py`, `memory.py`, or `agents.py`. The design references (`ctx-memory`, `ctx-md-transformer`, `ctx-hard-answers`) note a summariser as a future compression layer; current pipeline relies solely on `truncate_history_to_budget()` (drop-oldest) and the Markdown twin (`render_md_twin()`). No summariser stub, no `summarise()` function, no compressed memory artifact type exists in `memory.py`'s `__all__`. Confirmed deferred.
