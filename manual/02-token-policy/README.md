# 02 Token Policy — Singletons & Hard-Coding Ban

> Point 4 spec: `TokenPolicy` / `ContextBudgets` live ONLY in `core/controls.py` (line 271-331). No literal replicas elsewhere.

## Singleton definitions (`core/controls.py`)

```
core/controls.py:271  class ContextBudgets  (frozen, extra="forbid", validate_assignment=True)
core/controls.py:289  class TokenPolicy     (frozen, extra="forbid", validate_assignment=True)
core/controls.py:319  TOKEN_POLICY: TokenPolicy = TokenPolicy()
core/controls.py:321  CONTEXT_BUDGETS: ContextBudgets = ContextBudgets()
core/controls.py:324  get_token_policy() -> TokenPolicy
core/controls.py:329  get_context_budgets() -> ContextBudgets
```

## Default rates & ceilings (verified values)

- `prompt_rate_per_m` = 0.50  (telemetry cost base, `telemetry.py:16`)
- `completion_rate_per_m` = 1.50
- `max_tokens` = 16000  (`controls.py:276`, `settings` default; `ModelSettings` uses same)
- `max_history_tokens` = 8000
- `reserve_tokens` = 2000
- `chunk_ceiling` = 4000  (`core/telegram.py:113`, message split)
- `timeout_s` = 120.0  (`http_client` line 47; telegram `send_telegram_message` line 205 pulls via `get_token_policy().timeout_s`)

Validation: `max_history_tokens + reserve_tokens <= max_tokens` (`_check_budget_sum`, line 282-286 / 302-306). `ContextBudgets.to_context_budgets()` projects subset (line 308-316).

## NO HARD CODING IN SCRIPTS — rule

Consumers import getters; never embed literals in scripts:

```python
from core.controls import get_token_policy, get_context_budgets
rate = get_token_policy().prompt_rate_per_m   # NOT 0.50 inline
budget = get_context_budgets().max_history_tokens
```
Verified consumers:
- `council/telemetry.py:11` `get_token_policy()` (cost estimate line 20-22)
- `core/telegram.py:18-19` imports both getters; `chunk_message` uses `get_context_budgets().chunk_ceiling` (line 199); `timeout` uses `get_token_policy().timeout_s` (line 205)
- `core/controls.py:78-119` `ModelSettings(max_tokens=16000)` — model-level ceiling matches singleton (acceptable; still binds to singleton value at build time)

## Per-file mapping

| Concern | File | Singleton reference | Literal? |
|---|---|---|---|
| Inference cost rate | `council/telemetry.py` | `get_token_policy()` | NO |
| Telegram chunk | `core/telegram.py` | `get_context_budgets().chunk_ceiling` | NO |
| Telegram timeout | `core/telegram.py` | `get_token_policy().timeout_s` | NO |
| Resilience backoff | `council/resilience.py` | independent (`tenacity`: 3 attempts, exp mult 0.1/1.0 max) | N/A — time-based, not token |
| DAG budget / history | `council/dag.py` | `get_context_budgets()` (line 11, 139) | NO |
| Memory truncation | `council/context.py` | `ContextBudget` (line 18) validates against `max_tokens` passed from budgets | NO |

Note: `resilience.py` does NOT reference token singletons; its policy is bounded retries (max 3) + one nudge. Keep separate.

## Same-facade fallback rule (no unapproved models)

`core/controls.py` facade (`get_model`, line 211):
- Alias map (`line 222-229`) resolves `MODEL_CREATOR` → `creator_model` etc.
- Fallback agent (`council/dag.py:166-178`) uses `get_model("gemini-2.5-flash", provider_name="literouter")` — same facade; no raw model ID bypass.
- Rule: every model access goes through `get_model()` or `CONTROL_SHEET` facade; no direct `OpenAIChatModel(...)` construction outside `core/controls.py`.
