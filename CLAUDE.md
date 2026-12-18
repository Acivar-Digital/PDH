# Project Instructions for AI Agents

This file provides instructions and context for AI coding agents working on this project.

<!-- BEGIN BEADS INTEGRATION v:1 profile:minimal hash:1105d646 -->
## Beads Issue Tracker

This project uses **bdx (beads)** for issue tracking. Run `bdx context` to see full workflow context and commands.

### Quick Reference

```bash
bdx ready              # Find available work
bdx show <id>          # View issue details
bdx update <id> --claim  # Claim work
bdx close <id>         # Complete work
```

### Rules

- Use `bdx` for ALL task tracking — do NOT use TodoWrite, TaskCreate, or markdown TODO lists
- Run `bdx context` for detailed command reference and session close protocol
- Use `bdx remember` for persistent knowledge — do NOT use MEMORY.md files

**Architecture in one line:** issues live in a local Dolt DB; sync uses `refs/dolt/data` on your git remote; `.beads/issues.jsonl` is a passive export. See https://github.com/gastownhall/beads/blob/main/docs/core-concepts/sync-concepts.md for details and anti-patterns.

## Agent Context Profiles

The managed Beads block is task-tracking guidance, not permission to override repository, user, or orchestrator instructions.

- **Conservative (default)**: Use `bdx` for task tracking. Do not run git commits, git pushes, or Dolt remote sync unless explicitly asked. At handoff, report changed files, validation, and suggested next commands.
- **Minimal**: Keep tool instruction files as pointers to `bdx context`; use the same conservative git policy unless active instructions say otherwise.
- **Team-maintainer**: Only when the repository explicitly opts in, agents may close beads, run quality gates, commit, and push as part of session close. A current "do not commit" or "do not push" instruction still wins.

## Session Completion

This protocol applies when ending a Beads implementation workflow. It is subordinate to explicit user, repository, and orchestrator instructions.

1. **File issues for remaining work** - Create beads for anything that needs follow-up
2. **Run quality gates** (if code changed) - Tests, linters, builds
3. **Update issue status** - Close finished work, update in-progress items
4. **Handle git/sync by active profile**:
   ```bash
   # Conservative/minimal/default: report status and proposed commands; wait for approval.
   git status

   # Team-maintainer opt-in only, unless current instructions forbid it:
   git pull --rebase
   git push
   git status
   ```
5. **Hand off** - Summarize changes, validation, issue status, and any blocked sync/commit/push step

**Critical rules:**
- Explicit user or orchestrator instructions override this Beads block.
- Do not commit or push without clear authority from the active profile or the current user request.
- If a required sync or push is blocked, stop and report the exact command and error.
<!-- END BEADS INTEGRATION -->


## Build & Test

```bash
# Run infrastructure tests (34 tests)
uv run pytest tests/

# Run guardrail test suite (224 tests)
uv run pytest guard/tests/

# Audit model connectivity & latency across personas
uv run python -m core.test_model_readiness

# Run AST anti-slop guardrail (CC <= 5, nesting <= 3)
uv run guard <path_to_file.py>

# Check Telegram webhook status
uv run python -m core.telegram get_webhook_info
```

## Architecture & Operational Hub

> **DO NOT SCOUR REPO FILES**: Load `.agents/skills/council-ops/SKILL.md` (skill `council-ops`) immediately for complete architecture mappings, emergency runbooks, network topology, and instant triage.

- **Ingress**: Telegram Webhook (`https://your-domain.example.com/api/webhooks`) -> Cloudflare Tunnel -> FastAPI (`api/webhooks.py`, port 8000).
- **Security Gates**: Origin IP verification (Telegram CIDRs), secret token verification, replay cache deduplication, allowed chat ID whitelist.
- **Inference Gateways**: Antigravity Manager (`http://localhost:8045/v1`) & LiteRouter (`http://localhost:7766/v1`). Models centralized in `core/controls.py`.
- **Council Personas**: `Creator`, `Contrarian`, `Synthesizer` defined in `personas.yaml` and instantiated via Pydantic AI in `council/agents.py`.
- **Observability**: Logfire structured tracing configured in `main.py`.

## Conventions & Patterns

- All code must pass `uv run guard <file>`: McCabe CC <= 5, nesting depth <= 3, `model_config = ConfigDict(extra="forbid")`, zero `Any`, no silent `except` fallbacks.
- Swapping models is done strictly in `core/controls.py` in `_CONTROL_SHEET_DICT`.
- Use `bdx` (Beads) for issue tracking. Never create markdown TODO lists. Use `bdx remember` for durable knowledge.
