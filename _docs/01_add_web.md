# Council Web Interface: Architecture, Flaws of Default `agent.to_web()`, and the Real Deliberation Chamber

> **Executive Reality Check**  
> The initial implementation using Pydantic AI's out-of-the-box `agent.to_web()` is an off-the-shelf single-agent playground. It was built for generic Vercel AI SDK developer demos, **not** for the Pydantic Telegram Council.  
> As a result, it exposed generic playground controls ("Model", "Effort") while completely stripping out the **multi-agent debate**, **persona dialectic**, and **interaction sequence** that define the Council.
>
> This document details why that occurred, breaks down the user experience failures, and provides the architectural blueprint to transform the web interface into a genuine Council Deliberation Chamber.

---

## 1. Deconstructing the Failures: Why the Initial Web Page Failed

### Failure 1: "Why do I see the model there? Why do I need to choose effort?"
- **The Culprit:** Pydantic AI's `agent.to_web()` packages Vercel AI SDK's bundled web UI (`@pydantic/ai-chat-ui` hosted on jsDelivr).
- **The Generic Playground Baggage:**
  1. **Model Selector:** Vercel's UI is designed as a developer sandbox where a user tests prompts across different models (e.g., `openai:gpt-5`, `anthropic:claude-3-7-sonnet`).
  2. **Effort Slider ("Reasoning Effort"):** Exposed by Vercel AI SDK for reasoning models (o1/o3) to adjust thinking token budgets.
- **Why this violates Council Architecture:**
  - In Council, **models and reasoning budgets are strictly governed server-side**.
  - `config/personas.json` and `core/controls.py` (`CONTROL_SHEET`) deterministically bind each persona:
    - **Creator** $\rightarrow$ `MODEL_CREATOR` (`gemini-3.8-flash-low` via Antigravity).
    - **Contrarian** $\rightarrow$ `MODEL_CONTRARIAN` (`deepseek-ai/deepseek-v3` via LiteRouter).
    - **Synthesizer** $\rightarrow$ `MODEL_SYNTHESIZER` (`gpt-4o-mini` via LiteRouter).
  - The human user is the **Overseer / Client**, not a hyperparameter tweaker. Exposing raw LLM names and effort sliders to the user degrades an autonomous tripartite council into a generic, cluttered chat playground.

### Failure 2: "Where is the debate? Where is the interactions? WTF?"
- **The Root Cause:** In `council/web.py`, the web server was initialized as:
  ```python
  agent = get_council_agent("synthesizer")
  return agent.to_web(...)
  ```
- **The Missing DAG:**
  - The Council's entire value proposition is **multi-agent dialectical deliberation** (`council/dag.py`):
    $$\text{User Topic} \longrightarrow \underbrace{\text{🏛️ Creator (Thesis)}}_{\text{Proposal}} \longrightarrow \underbrace{\text{⚖️ Contrarian (Antithesis)}}_{\text{Ruthless Critique}} \longrightarrow \underbrace{\text{✨ Synthesizer (Synthesis)}}_{\text{Binding Arbitrated Verdict}}$$
  - By mounting `agent.to_web()` on a single agent, the web UI completely bypassed the Council DAG.
  - The user entered a prompt and only talked 1-on-1 to the Synthesizer. There was **no Creator proposal**, **no Contrarian attack**, **no clash of perspectives**, and **no debate**.

---

## 2. Comparison: Default `to_web()` vs. Real Council Web Engine

| Dimension | Default `agent.to_web()` (Initial Prototype) | Real Council Deliberation Web Engine (Target Architecture) |
| :--- | :--- | :--- |
| **Agent Paradigm** | Single agent isolated in a 1:1 chat loop | Tripartite Multi-Agent DAG (`Creator` $\rightarrow$ `Contrarian` $\rightarrow$ `Synthesizer`) |
| **User Experience** | Chatbot prompt/reply with raw model dropdown | Multi-stage live debate view (Thesis $\rightarrow$ Critique $\rightarrow$ Consensus) |
| **Model Controls** | Exposed to user ("Model", "Effort" slider) | **Zero exposed model knobs**; strictly controlled via `CONTROL_SHEET` |
| **Persona Visibility** | None (acts as an anonymous bot) | Explicit persona avatars, round badges (`🏛️ Creator R1`, `⚖️ Contrarian R1`, `✨ Synthesizer R1`) |
| **Persisted Output** | Single response turns | Multi-turn Markdown twin ledger (`sessions/<chat_id>/<session_id>.md`) |
| **Human Role** | User chatting with a bot | Overseer reviewing, intervening, and steering Council debates |

---

## 3. The Target Architecture: The Council Deliberation Chamber

To provide a genuine Council experience on the web matching or exceeding the Telegram experience, the web architecture must be refactored from a generic agent playground into an event-streamed Deliberation Chamber.

```
┌────────────────────────────────────────────────────────────────────────┐
│                   Council Deliberation Web Interface                   │
│                                                                        │
│   Topic: "Should we adopt transactional JSONL ledgers for memory?"      │
│   [ Start Council Deliberation ]                                       │
└────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼ (POST /api/deliberate or SSE Stream)
┌────────────────────────────────────────────────────────────────────────┐
│                        Live Deliberation Sequence                      │
│                                                                        │
│  ┌──────────────────────────────────────────────────────────────────┐  │
│  │ 🏛️ [Council • Creator] Round 1                                  │  │
│  │ Proposes architecture, primary patterns, and benefits...         │  │
│  └──────────────────────────────────────────────────────────────────┘  │
│                                   │                                    │
│                                   ▼                                    │
│  ┌──────────────────────────────────────────────────────────────────┐  │
│  │ ⚖️ [Council • Contrarian] Round 1                               │  │
│  │ Challenges disk corruption, buffer starvation, lock bottlenecks..│  │
│  └──────────────────────────────────────────────────────────────────┘  │
│                                   │                                    │
│                                   ▼                                    │
│  ┌──────────────────────────────────────────────────────────────────┐  │
│  │ ✨ [Council • Synthesizer] Round 1 (Final Verdict)              │  │
│  │ Reconciles conflicts: Recommends Write-Ahead Memory Fold (WAMF)..│  │
│  └──────────────────────────────────────────────────────────────────┘  │
└────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼ Auto-persisted to disk
┌────────────────────────────────────────────────────────────────────────┐
│  📁 sessions/123456789/deliberation-<id>.md & .jsonl                   │
└────────────────────────────────────────────────────────────────────────┘
```

---

## 4. Implementation Blueprint: Replacing Generic `to_web()`

### Step 1: Deliberation Streaming Endpoint (`POST /api/deliberate`)
Instead of proxying requests to Vercel AI SDK's chat adapter for a single agent, the web backend will expose a dedicated Server-Sent Events (SSE) endpoint that streams the full `council.dag.run_council_deliberation` lifecycle:

```python
# Event types emitted sequentially over SSE:
event: council_phase
data: {"persona": "creator", "round": 1, "status": "started"}

event: token_delta
data: {"persona": "creator", "delta": "### Architectural Proposal..."}

event: council_phase
data: {"persona": "contrarian", "round": 1, "status": "started"}

event: token_delta
data: {"persona": "contrarian", "delta": "### Critique & Stress-Test..."}

event: council_phase
data: {"persona": "synthesizer", "round": 1, "status": "started"}

event: token_delta
data: {"persona": "synthesizer", "delta": "### Arbitrated Consensus..."}

event: deliberation_complete
data: {"session_id": "...", "transcript_path": "sessions/123456789/..."}
```

### Step 2: Dedicated Council Frontend (Clean & Focused)
A dedicated, lightweight HTML5/Tailwind/React or Vanilla JS interface served directly by Starlette without third-party CDN bloat:
1. **Clean Input Bar:** Enter a question or architectural dispute. No model dropdown. No reasoning slider.
2. **Three-Column or Sequential Stepper View:**
   - Left / Top: **Creator** (Blue / Classical Pillar theme).
   - Middle: **Contrarian** (Amber / Scales of Justice theme).
   - Right / Bottom: **Synthesizer** (Emerald / Star of Resolution theme).
3. **Real-Time Deliberation Display:** Tokens stream in sequentially as each persona formulates their argument and passes the floor to the next.
4. **Markdown Export & History Sidebar:** Allows loading previous session markdown files (`sessions/123456789/*.md`) directly into the viewer.

### Step 3: Direct Integration with Existing Memory & Ledger
Every deliberation initiated from the web interface invokes the exact same deterministic pipeline used by Telegram:
1. `council.memory.append_turn_record` updates the JSONL log turn-by-turn.
2. `council.memory.render_md_twin` automatically writes and updates the clean `.md` file.
3. Chat queues and telemetry log tokens, latency, and costs per persona.

---

## 5. Summary & Action Plan

1. **Retire the Pydantic AI CDN Chat Playground:** Recognize that `@pydantic/ai-chat-ui` from Vercel AI SDK is a toy demo for single bots, not a multi-agent council chamber.
2. **Expose Council DAG via Streaming:** Hook `run_council_deliberation` up to an SSE / WebSocket endpoint that delivers Creator $\rightarrow$ Contrarian $\rightarrow$ Synthesizer turns.
3. **Serve an Uncluttered Council Web UI:** Remove all extraneous model selectors and effort sliders; present the actual 3-way debate as it unfolds in real time.
