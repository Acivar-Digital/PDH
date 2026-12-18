# PTC — Pydantic Telegram Council

> Multi-agent turn-based deliberation council powered by Pydantic AI, LiteRouter inference gateway, and an MD-twin working memory bridge.

## Overview

**PTC** (Pydantic Telegram Council) is a deterministic, sequential deliberation pipeline. A user prompt enters via Telegram → FastAPI webhook → LiteRouter inference gateway (`http://localhost:7766/v1`) → Pydantic AI agent council → sequential badged replies → MD-twin working memory bridge → Logfire observability.

The architecture is intentionally **turn-based and sequential** (not parallel): each agent speaks once per round, in declaration order, with a fixed deliberation queue per chat. This produces auditable, badge-ordered transcripts rather than chaotic concurrent messaging.

## Architecture at a Glance

```
Telegram User
     │
     ▼
FastAPI Webhook Receiver (FastAPI)
     │
     ▼
LiteRouter Inference Gateway (proxy: localhost:7766/v1)
     │
     ▼
Pydantic AI Agent Council (multi-agent, sequential DAG)
     │
     ├─── MD-Twin Working Memory Bridge (re-injection)
     │
     ▼
Sequential Badged Telegram Replies (per-round badges)
     │
     ▼
Logfire Observability (telemetry, traces, metrics)
```

## Core Components

| Component | Technology | Purpose |
|---|---|---|
| **Agent Council** | Pydantic AI | Structured agent contracts, validation, tool-calling |
| **Inference Gateway** | LiteRouter (`http://localhost:7766/v1`) | Centralized model routing, rate-limit shielding, cost tracking |
| **Webhook Receiver** | FastAPI | Telegram webhook ingestion, request validation, queueing |
| **Memory Bridge** | MD-Twin | Persistent working memory re-injected into agent prompts |
| **Observability** | Logfire | Structured telemetry, trace spans, error tracking |
| **Task Tracking** | `bd` (beads) | Durable issue tracking in local Dolt DB (`.beads/`) |

## Design Decisions

- **Python 3.14** — strict typing, modern `asyncio`, `httpx`, `pydantic` contracts.
- **LiteRouter proxy** (`localhost:7766/v1`) — single point of control for model selection, token limits, and cost attribution; avoids direct provider token exposure.
- **Centralized control sheet** — personas, tools, and prompts declared in YAML; no hidden agent state.
- **Declarative personas** (`personas.yaml`) + **declarative tool registry** (`tool_registry.yaml`).
- **Per-chat deliberation queueing** — one sequential round per chat; no cross-chat contamination.
- **Telegram sequential badged replies** — each agent reply carries a deterministic badge (`[AgentName] R1`) so the transcript is replayable.
- **MD-twin memory re-injection** — working memory serialized to `.md` twins, then re-loaded into agent context windows before each round.
- **Beads (`bd`) task tracking** — `bd` for all tickets; `bd prime` for session context.

## Sprint Plan

See [`SPRINT_0_PLAN.md`](SPRINT_0_PLAN.md) for the full Sprint 0 → Sprint 3 Product Backlog (4 Epics: Infrastructure, Sequential Council DAG & MD-Twin, Telemetry & Memory, Hardening & Testing).

## Quick Start (Development)

```bash
# Python 3.14 required
python --version  # should be 3.14.x

# Inspect beads (task tracker)
bd prime
bd ready

# View remote (should point to https://github.com/Acivar-Digital/PDH.git)
git remote -v

# Verify LiteRouter proxy is reachable (from this network)
curl -s http://localhost:7766/v1/models | head
```

## Repository Structure

```
.
├── .gitignore            # Python 3.14 ignores (see above)
├── AGENTS.md             # Agent instructions + beads rules
├── CLAUDE.md             # Project instructions for AI agents
├── README.md             # This file
├── SPRINT_0_PLAN.md      # Sprint 0 → Sprint 3 backlog & alignment notes
├── CHANGELOG.md          # Release notes
├── .beads/               # Dolt-backed issue DB (do not delete)
└── sessions/             # Working artifacts (ignored in git)
```

## Conventions

- Use `bd` for ALL task tracking — no markdown TODO lists.
- Use `bd remember` for persistent architecture insight — no ad hoc `MEMORY.md` files.
- All agent personas and tool registrations are declarative YAML; no hard-coded agent behavior.
- Logfire traces must cover webhook ingestion, LiteRouter proxy calls, agent deliberation rounds, and Telegram reply emission.

## Remote Repository

```
https://github.com/Acivar-Digital/PDH.git
```
