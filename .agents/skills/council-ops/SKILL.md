---
name: council-ops
description: Operational hub, emergency triage, fire-fighting, architecture map, and instant diagnostic commands for Pydantic Telegram Council (council). Load immediately when the user is on fire, asks how this repo operates, reports bot/webhook/model/tunnel failures, needs zero-delay troubleshooting without scouring files, or asks how to run, test, and debug council.
---

# Pydantic Telegram Council (PTC) — Operational Hub & Emergency Triage

> **ZERO-SCOURING MANDATE FOR AI AGENTS**: When an incident occurs or the user is "on fire", **DO NOT search or wander through repository files**. All operational knowledge, ports, file paths, diagnostic commands, and recovery runbooks are documented in this skill. Execute the deterministic triage sequence below immediately.

---

## ⚡ Zero-Delay Rapid Triage (Run First in an Emergency)

| Goal | Command | Expected Healthy Output | What If It Fails? |
|---|---|---|---|
| **1. Server Health** | `curl -s http://127.0.0.1:8000/health` | `{"status":"healthy"}` | Server process is dead. Go to [Runbook: Restart Server](#runbook-restart-server). |
| **2. Model Readiness** | `uv run python -m core.test_model_readiness` | Table with all roles showing `[READY]` (latency ~1.5s) | LiteRouter or Antigravity down. Go to [Runbook: Model Failures](#runbook-model-failures). |
| **3. Live Webhook State** | `uv run python -m core.telegram get_webhook_info` | `url: https://your-domain.example.com/api/webhooks`, `pending_update_count: 0` | Webhook lost or backlog building. Go to [Runbook: Webhook Issues](#runbook-webhook-issues). |
| **4. Cloudflare Tunnel** | `pgrep -a cloudflared` | Active PID running with tunnel token | Tunnel down. Go to [Runbook: Cloudflare Tunnel](#runbook-cloudflare-tunnel). |
| **5. Server Error Log** | `tail -n 40 logs/uvicorn.log` | Clean HTTP 200 logs, no uncaught exceptions | Inspect error traceback directly. |
| **6. Tunnel Log** | `tail -n 40 logs/cloudflared.log` | `Connection ... registered`, QUIC/HTTP2 healthy | Inspect Argo tunnel connection state. |
| **7. Fast Test Suite** | `uv run pytest tests/` | `158 passed` | Code regression in core infrastructure. |
| **8. Guardrail Gate** | `uv run guard <file>` | `PASSED (Radon CC <= 5, Nesting <= 3)` | Code hygiene failure. Go to [Runbook: Guardrail Failures](#runbook-guardrail-failures). |

---

## 🗺️ Architectural Component & File Map

| Concern | Primary File | Key Functions / Symbols | Purpose |
|---|---|---|---|
| **FastAPI App & Lifecycle** | `main.py` | `app`, `lifespan()`, `/health`, `/health/models` | Server entrypoint, Logfire instrumentation, startup webhook sync |
| **Model Registry & Routing** | `core/controls.py` | `CONTROL_SHEET`, `_CONTROL_SHEET_DICT`, `PROVIDERS` | Centralized model facades; **swap models here and nowhere else** |
| **Environment Settings** | `core/config.py` | `settings`, `ALLOWED_CHAT_IDS`, `load_personas_config()` | Strict Pydantic settings parsing `.env`, token validation |
| **Persona Declarations** | `personas.yaml` | `creator`, `contrarian`, `synthesizer` | YAML system instructions and declarative tool mappings |
| **Agent Instances** | `council/agents.py` | `COUNCIL_AGENTS`, `get_council_agent()` | Pydantic AI agent factories bound to `CONTROL_SHEET` facades |
| **Telegram Client & CLI** | `core/telegram.py` | `send_telegram_message`, `chunk_message`, `set_webhook` | Chunking (4000 char ceiling), async dispatch, webhook CLI |
| **Webhook Ingress & Auth** | `api/webhooks.py` | `handle_telegram_webhook`, `router` | 5-stage ingress security gate: IP -> Secret -> Replay -> Whitelist -> Dispatch |
| **Model Audit Script** | `core/test_model_readiness.py` | `run_audit()`, `test_role_readiness()` | Probes all 3 persona models via Pydantic AI for latency & pong |
| **AST Anti-Slop Guard** | `guard/guardrail.py` | `run_guardrail()`, `uv run guard` | Hard gates: CC $\le$ 5, nesting $\le$ 3, extra="forbid", zero Any |
| **Deliberation DAG** | `council/dag.py` | `run_council_deliberation()`, `_run_agent_turn`, `CouncilDeliberationError` | Strict Creator→Contrarian→Synthesizer sequence; per-turn persist; budget truncation |
| **Context Budgets** | `council/context.py` | `estimate_tokens`, `truncate_history_to_budget`, `filter_thinking_parts` | chars//4 estimator; newest-kept drop-oldest; ThinkingPart filter per persona |
| **Resilience** | `council/resilience.py` | `run_with_retry`, `run_with_nudge`, `run_with_fallback` | 3x transient retry; blank-nudge x1; SAME-FACADE fallback only (no model swaps) |
| **Dual Memory** | `council/memory.py` | `append_turn_record`, `render_md_twin`, `TurnTranscriptRecord` | JSONL append + full MD rewrite every persona turn (3 rewrites/round, ~9 disk ops) |
| **Per-Chat Queue** | `council/queue.py` | `ChatDeliberationQueue`, `submit_deliberation` | Per-chat `asyncio.Lock`; same-chat serializes, cross-chat parallel |
| **Telemetry & Cost** | `council/telemetry.py` | `DeliberationMetrics`, `trace_persona_turn` | Policy-driven cost via `get_token_policy()`; Logfire spans per turn |
| **Central Policy** | `core/controls.py` | `TokenPolicy`, `ContextBudgets`, `get_token_policy()` | Single source: rates 0.50/1.50, 16000/8000/2000/4000/120; NO hard codes in scripts |
| **Telegram Server Lifecycle** | `scripts/telegram/start.sh` | `start.sh`, `stop.sh`, `status.sh`, `restart.sh` | tmux `council` session on 127.0.0.1:8000; NEVER `nohup` |
| **Web Chat Lifecycle** | `scripts/web/start.sh` | `start.sh`, `stop.sh`, `status.sh`, `restart.sh` | tmux `council-web` session on 127.0.0.1:7932; Pydantic AI Browser UI |
| **Manual (spec)** | `manual/` | `00-overview`, `01-context-budgets`, `02-token-policy`, `03-prompts-runner` | Authoritative deliberation + context + prompt contracts; summariser deferred |
| **Task Tracker** | `.beads/` | `bd ready`, `bd update --claim`, `bd close` | Dolt-backed issue tracker. Syncs via `bd dolt push` |

---

## 🌐 Network Topology & Critical Endpoints

```
[Telegram Client]
       │ (HTTPS POST)
       ▼
[Cloudflare Edge / Tunnel: your-domain.example.com]
       │
       ▼
[Localhost FastAPI: 127.0.0.1:8000/api/webhooks]
       │
       ├──► [Security Airlock] IP CIDR -> Secret Token -> Replay Cache -> Chat ID Whitelist
       │
       ▼
[Pydantic AI Agents: council/agents.py]
       │
       ├──► Antigravity Manager: http://localhost:8045/v1  (or localhost:8045/v1)
       └──► LiteRouter Gateway:  http://localhost:7766/v1
```

- **Local FastAPI Server**: `http://127.0.0.1:8000`
- **Public Ingress URL**: `https://your-domain.example.com/api/webhooks`
- **Primary Inference (Antigravity)**: `http://localhost:8045/v1` (Default key in `.env`)
- **Secondary Inference (LiteRouter)**: `http://localhost:7766/v1`
- **Observability (Logfire)**: `https://logfire-us.pydantic.dev/<your-org>/<your-project>`

---

## 🧠 Context Management & Deliberation Policy (Points 1–4, Sep 2026)

> Authoritative spec lives in `manual/00-overview` through `manual/03-prompts-runner`. This section is the ops cheat-sheet.

**1. Layered `extra` policy (Point 1):** outer ingress tolerates+logs unknown fields via
before-validator airlock (`api/webhooks.py`); inner domain (`TurnTranscriptRecord`, metrics,
queue) stays `ConfigDict(extra="forbid")`. Blanket `ignore` rejected — silent corruption risk.

**2. Nudge + fallback before fail-loud (Point 2):** transient retry (tenacity 3x) →
semantic nudge x1 on blank → same-facade fallback pivot → `CouncilDeliberationError`
with partial transcript + queue lock release. Fail-loud only after idiot-proofing.

**3. Token budgets + reasoning flag (Point 3):** `council/context.py` —
`estimate_tokens` (chars//4 starter), `truncate_history_to_budget` (newest-kept, drop-oldest
to `max_history_tokens`), `filter_thinking_parts` per persona (`personas.yaml`:
creator/contrarian `include_reasoning: true`, synthesizer `false`). DAG re-injects kept
memory via `ModelRequest` header. Summariser = NONE (deferred post-MVP).

**4. Central TokenPolicy (Point 4):** `core/controls.py` `TokenPolicy`/`ContextBudgets`
singletons — rates 0.50/1.50, `max_tokens=16000`, `max_history_tokens=8000`,
`reserve_tokens=2000`, `chunk_ceiling=4000`, `timeout_s=120`. Rule: NO HARD CODING IN
SCRIPTS — `core/telegram.py` (chunk/timeout), `council/telemetry.py` (cost),
`council/resilience.py` (backoff) all import getters.

**Disk I/O reality:** every persona turn = JSONL append (`memory.py:64`) + JSONL re-read +
full MD rewrite (`memory.py:129`) = 3 ops sync, no cache/WAL/fsync. Per round (3 personas)
≈ 9 ops. `sessions/` MD mirrors JSONL 1:1, refreshed 3x/round, success-only persist,
full-rewrite O(n²) — fine for MVP, expensive past ~50 turns.

**Tools/MCP reality (MVP):** `search_tool` is deterministic `local_stub` (`council/tools.py:41`);
`state_inspect_tool` is in-memory registry only; NO MCP server/client, NO webfetch, NO repo
reader. Creator/contrarian get both stubs, synthesizer gets inspect only. Real search = post-MVP.

**Prompts reality:** 3-line roles in `personas.yaml`; per-turn shapes are raw concat
(`dag.py`: creator raw topic, contrarian/synthesizer Creator+Contrarian concat). Model is never
told budget/remaining; budget enforced server-side. `Agent()` has NO `output_type` — consensus
is plain-text synthesizer output.

---

## 🚨 Emergency Fire-Fighting Runbooks

<a id="runbook-restart-server"></a>
### RUNBOOK 1: FastAPI Server Dead or Unresponsive
**Symptoms:** `curl http://127.0.0.1:8000/health` returns `Connection refused` or times out.

1. **Check if a stale process is lingering:**
   ```bash
   pgrep -fl uvicorn
   ```
2. **Kill stale instances if frozen:**
   ```bash
   pkill -f "uvicorn main:app"
   ```
3. **Start the server (tmux lifecycle — NEVER nohup):**
   ```bash
   ./scripts/telegram/start.sh
   # Launches tmux session `council` on 127.0.0.1:8000 with health poll + PID file
   ./scripts/telegram/status.sh   # box output health check
   ```
4. **Verify recovery:**
   ```bash
   curl -s http://127.0.0.1:8000/health
   # Expected: {"status":"healthy"}
   ```

---

<a id="runbook-model-failures"></a>
### RUNBOOK 2: LiteRouter or Antigravity Inference Failures
**Symptoms:** `test_model_readiness` reports `[FAILED]`, or agent deliberation times out.

1. **Test network path to AI server:**
   ```bash
   ping -c 2 localhost
   ```
2. **Audit model endpoints individually:**
   ```bash
   uv run python -m core.test_model_readiness
   ```
3. **Check gateway health via curl:**
   ```bash
   # Test LiteRouter
   curl -s http://localhost:7766/health
   # Test Antigravity Manager
   curl -s http://localhost:8045/health/models -H "Authorization: Bearer $(grep ANTIGRAVITY_MANAGER_KEY .env | cut -d= -f2)"
   ```
4. **Same-Facade Rule (MANDATORY — user ruling Sep 2026):**
   Fallback reuses the SAME Antigravity facade (`gemini-3.8-flash-low`). NEVER introduce
   `gemini-2.5-flash`, LiteRouter swaps, or any new model string without explicit user approval.
   `run_with_fallback` re-runs the primary facade; `run_with_nudge` fires x1 on blank output.
   Model swaps happen ONLY in `core/controls.py` CONTROL_SHEET and only with approved models.

---

<a id="runbook-webhook-issues"></a>
### RUNBOOK 3: Telegram Webhook 401, 403, or Silent Drops
**Symptoms:** Telegram messages do not trigger replies; webhook logs show 401, 403, or drops.

1. **Inspect Webhook Diagnostics:**
   ```bash
   uv run python -m core.telegram get_webhook_info
   ```
   Look for `last_error_message` or `pending_update_count > 0`.

2. **If HTTP 401 Unauthorized:**
   - Cause: Secret token in Telegram webhook registration does not match `TELEGRAM_WEBHOOK_SECRET` in `.env`.
   - Remediation: Re-register the webhook with the secret from `.env`:
     ```bash
     source .env
     uv run python -m core.telegram set_webhook --url "$TELEGRAM_WEBHOOK_URL" --secret "$TELEGRAM_WEBHOOK_SECRET" --drop-pending
     ```

3. **If HTTP 403 Forbidden (Origin IP):**
   - Cause: `api/webhooks.py` rejects requests not originating from Telegram CIDRs (`149.154.160.0/20`, `91.108.4.0/22`).
   - Remediation: Verify Cloudflare Tunnel is passing `CF-Connecting-IP` header. For local curl tests, supply the header:
     ```bash
     curl -X POST http://127.0.0.1:8000/api/webhooks \
       -H "Content-Type: application/json" \
       -H "X-Telegram-Bot-Api-Secret-Token: $(grep TELEGRAM_WEBHOOK_SECRET .env | cut -d= -f2)" \
       -H "CF-Connecting-IP: 149.154.160.1" \
       -d '{"update_id": 999999, "message": {"message_id": 1, "date": 1700000000, "chat": {"id": 123456789, "type": "private"}, "text": "/start"}}'
     ```

4. **If Silent Drop (HTTP 200 but ignored):**
   - Cause: The `chat_id` is not in `ALLOWED_CHAT_IDS`.
   - Check uvicorn log: `grep "Unauthorized chat_id" logs/uvicorn.log`
   - Remediation: Append the target chat ID to `ALLOWED_CHAT_IDS` in `.env`:
     ```bash
     # .env
     ALLOWED_CHAT_IDS=123456789,-1001234567890,<NEW_CHAT_ID>
     ```

---

<a id="runbook-cloudflare-tunnel"></a>
### RUNBOOK 4: Cloudflare Tunnel Down or Broken
**Symptoms:** `get_webhook_info` reports DNS or SSL errors; `your-domain.example.com` returns 502 Bad Gateway.

1. **Check tunnel status:**
   ```bash
   pgrep -fl cloudflared
   tail -n 30 logs/cloudflared.log
   ```
2. **If tunnel stopped or disconnected:**
   ```bash
   source .env
   nohup cloudflared tunnel run --token "$CLOUDFLARE_TUNNEL_TOKEN" > logs/cloudflared.log 2>&1 &
   ```
3. **Verify public roundtrip:**
   ```bash
   curl -s -I https://your-domain.example.com/health
   # Expected: HTTP/2 200
   ```

---

<a id="runbook-guardrail-failures"></a>
### RUNBOOK 5: Pre-Commit Hook or Guardrail Blocking Changes
**Symptoms:** `git commit` fails with `AST Quality Gate: FAILED` or `uv run guard` errors.

1. **Run guard on the offender to see exact violations:**
   ```bash
   uv run guard <path_to_file.py>
   ```
2. **Standard Remediation Patterns:**
   - **Radon CC $\ge$ 6**: Extract nested logic into small, single-purpose helper functions (each CC $\le$ 4).
   - **Nesting depth $\ge$ 4**: Invert guard clauses:
     ```python
     # BAD
     if a:
         if b:
             if c:
                 do_work()
     # GOOD
     if not a or not b or not c:
         return
     do_work()
     ```
   - **Banned Silent Fallbacks**: Never catch exceptions and return dummy literals (`return None`, `return ""`, `return []`). Raise an explicit exception or log and re-raise.
   - **Strict Pydantic Schemas**: Add `model_config = ConfigDict(extra="forbid")` to all `BaseModel` classes (add `frozen=True` if crossing deliberation/transcript boundaries).
   - **Type Annotations**: Add explicit return types (`-> None`, `-> str`) to every function. Never use `typing.Any` or `# type: ignore`.

---

## 🛠️ Routine Operational Commands

### Running Full Verification
```bash
# 1. Run infra tests (expect 158 passed)
uv run pytest tests/

# 2. Run guardrail tests
uv run pytest guard/tests/

# 3. Verify model connectivity & latency
uv run python -m core.test_model_readiness

# 4. Run AST guard on all touched modules
uv run guard main.py core/config.py core/controls.py core/telegram.py api/webhooks.py council/agents.py council/dag.py council/context.py council/resilience.py council/telemetry.py council/memory.py
```

### Server Lifecycle (tmux — NEVER nohup)
```bash
# Telegram Council Webhook Server (FastAPI on 127.0.0.1:8000)
./scripts/telegram/status.sh   # health box check
./scripts/telegram/start.sh    # launch tmux `council` on 127.0.0.1:8000
./scripts/telegram/stop.sh     # kill session + PID cleanup
./scripts/telegram/restart.sh  # stop + start

# Browser Web Chat Server (Pydantic AI UI on 127.0.0.1:7932)
./scripts/web/status.sh        # health check
./scripts/web/start.sh         # launch tmux `council-web` on 127.0.0.1:7932
./scripts/web/stop.sh          # kill session + PID cleanup
./scripts/web/restart.sh       # stop + start
```

### Managing Telegram Webhook via CLI
```bash
# Get current status
uv run python -m core.telegram get_webhook_info

# Re-register webhook
uv run python -m core.telegram set_webhook --url https://your-domain.example.com/api/webhooks --drop-pending

# Delete webhook (switch back to polling if needed)
uv run python -m core.telegram delete_webhook --drop-pending
```

### Beads Task Management (`bd`)
```bash
bd ready              # List open unblocked tasks
bd show <id>          # View task details
bd update <id> --claim # Claim task before starting
bd close <id>         # Close task upon completion
bd dolt push          # Push issue tracking database to remote
```
