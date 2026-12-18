# 03 Prompts & Runner — Personas, Agent(), Turns, Boundaries

> Prompt management only (docs). Production agent logic stays in `council/agents.py` / `council/dag.py` / `council/runner.py`.

## Personas (`personas.yaml` — exact 3-line role spec)

```
personas.yaml:1  personas:  (root key)
personas.yaml:4  creator:     name: "Creator" | role: "Creator / Proposer"
personas.yaml:15 contrarian:  name: "Contrarian" | role: "Contrarian / Adversary"
personas.yaml:25 synthesizer: name: "Synthesizer" | role: "Synthesizer / Arbitrator"
```

Each persona (verified):
- `system_instruction` = role text (3 lines: identity + responsibility + scope)
- `model_alias` binds to `MODEL_CREATOR` / `MODEL_CONTRARIAN` / `MODEL_SYNTHESIZER`
- `tools`: creator (`search`, `state_inspect`); contrarian (`search`, `state_inspect`); synthesizer (`state_inspect`)
- `include_reasoning`: creator/contrarian = `true`; synthesizer = `false`

Load path: `core/config.py:178` `load_personas_config()`; consumed by `council/agents.py:11`.

## Agent() construction (`council/agents.py`)

```
council/agents.py:42  def _build_agent(persona_key, persona: PersonaConfig) -> Agent:
council/agents.py:45    tools = [Tool(get_registered_tool(name), name=name) for name in persona.tools]
council/agents.py:46    return Agent(
  model=_resolve_persona_model(persona),   # from CONTROL_SHEET facade
  system_prompt=persona.system_instruction, # FIXED; no output_type → plain-text consensus
  name=persona.name,
  description=persona.role,
  tools=tools,
)
```

Key contract:
- `Agent()` uses `system_prompt=...` (fixed instruction from YAML), NOT `instructions=` alias (pydantic_ai treats both; we document `system_prompt` as fixed).
- `output_type` is NOT set (`Agent[object, str]` declared in `council/dag.py:39`). Consensus is plain text (`str`), not a structured Pydantic model — matches `DeliberationResult.consensus_text: str` (`dag.py:81`).
- No `result_type` or structured-extractor is wired today (deferred, per `manual/00-overview/README.md` line 46).

## Per-turn prompt shapes (`council/dag.py`)

Creator (line 290-298): raw topic only.
```python
agent.run(stripped_prompt)  # stripped_prompt = user topic
```

Contrarian (line 301-314): concatenated with creator output.
```python
prompt = (
  "Creator output:\n\n" + f"{creator_output}\n\n"
  + "Challenge its assumptions, identify failure modes, probe edge cases, and expose vulnerabilities."
)
```

Synthesizer (line 317-333): concatenated with both prior outputs.
```python
prompt = (
  "Creator output:\n\n" + creator_output + "\n\n"
  + "Contrarian output:\n\n" + contrarian_output + "\n\n"
  + "Weigh both contributions, resolve disagreements, and produce an actionable consensus."
)
```

No per-turn injection of skills, budget, or remaining-token count. The prompt shape is constant per persona; context is carried via `message_history`, not embedded text.

## Prior-memory header (`council/dag.py:127-152`)

`_build_prior_memory_history()` (line 136) loads previous turns (`load_turn_history` from `council/memory.py`), applies budget truncation (`truncate_history_to_budget` via `get_context_budgets()`), and renders header:

```
=== PRIOR COUNCIL WORKING MEMORY (TRUNCATED) chat={chat_id} session={session_id} ===
<newest-kept turns content>
```

Inserted as `ModelRequest` with `UserPromptPart` (line 148-152). If empty, returns `[]`. This is the ONLY prior-state mechanism; no hidden memory file.

## What is NOT said per turn (explicit omissions)

Verified by inspection of `dag.py` prompt-building functions (`_run_creator_step`, `_run_contrarian_step`, `_run_synthesizer_step`):
- No mention of `skills` / `coding` / `pydantic` / `council-ops`.
- No token budget (`max_tokens`, `chunk_ceiling`) embedded in prompt text (budget enforced externally via `truncate_history_to_budget`).
- No remaining-turn count or round-progress indicator injected.
- No `extra` wrapper instructions; `Agent` relies solely on `system_prompt`.

## Runner vs orchestrator ownership

- **Orchestrator / DAG** (`council/dag.py`): owns the sequence order (`creator` → `contrarian` → `synthesizer`), budget enforcement (`get_context_budgets()` at line 11, 139), resume/fallback logic (`get_fallback_agent` line 155), and transcript persistence (`append_turn_record`).
- **Agent** (`council/agents.py`) infers from `system_prompt` + `tools`; has no visibility into sequence, budgets, or session state. Tools (`search`, `state_inspect`) are registered at build time (`_build_agent` line 44) and invoked by the agent, not called directly by the runner.

Boundary: runner passes `message_history` to `agent.run()` (`_run_resilient_result` line 226-227); agent decides whether to use registered tools. Runner does not pre-select tool outputs; agent infers.

## Validator note — `extra="forbid"` at boundary (`coding/SKILL.md`)

Inside `core/controls.py` and `council/` models: `ConfigDict(extra="forbid")` is mandatory (`TokenPolicy`, `ContextBudgets`, `PersonaConfig`, `DeliberationResult`, etc.).

At the LLM-output boundary (`Agent.run()` result): `extra="forbid"` is NOT enforced on the raw agent response string (`AgentRunResult[str]`). Instead, `before-validator` airlock (`coding/SKILL.md` Recipe 2, `model_validator(mode="before")`) can unwrap envelope keys (`data`, `payload`, `result`, `output`) without relaxing `extra="forbid"` on the target Pydantic model.

Current state: no structured-output extractor is wired in `dag.py` or `resilience.py`; consensus stays plain-text (`str`). If a structured extractor is added later, use the `before` validator airlock pattern — do NOT switch to `extra="ignore"`.
