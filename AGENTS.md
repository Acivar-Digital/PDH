# Agent Instructions

This project uses **bd** (beads) for issue tracking. Run `bdx context` for full workflow context.

> **Architecture in one line:** Issues live in a local Dolt database
> (`.beads/dolt/`); cross-machine sync uses `bdx dolt push/pull` (a
> git-compatible protocol), stored under `refs/dolt/data` on your git
> remote — separate from `refs/heads/*` where your code lives.
> `.beads/issues.jsonl` is a passive export, not the wire protocol.
>
> See [sync-concepts](https://github.com/gastownhall/beads/blob/main/docs/core-concepts/sync-concepts.md)
> for the one-screen overview and anti-patterns (don't treat JSONL as the
> source of truth; don't `bd import` during normal operation; don't
> reach for third-party Dolt hosting before trying the default).

## Quick Reference

```bash
bdx ready              # Find available work
bdx show <id>          # View issue details
bdx update <id> --claim  # Claim work atomically
bdx close <id>         # Complete work
bdx dolt push          # Push beads data to remote
```

## 🛑 Zero-Scouring Mandate & Operational Hub (`council-ops`)

**NEVER scour, search, or wander through repository files when investigating issues or answering how this system operates.**
When troubleshooting, handling incidents ("user on fire", bot down, webhook rejected, models failing), or answering questions about architecture, ports, and operations, **load the `council-ops` skill immediately**:

- **Operational Skill**: `council-ops` (located at `.agents/skills/council-ops/SKILL.md`)
  - Instant zero-delay triage table (health, models, webhooks, tunnels, logs).
  - Complete component & file map (FastAPI, controls, telegram, webhooks, personas).
  - Network topology (`127.0.0.1:8000`, `your-domain.example.com`, `localhost:7766/v1`, `localhost:8045/v1`).
  - 5 emergency fire-fighting runbooks for rapid recovery without guessing.
## 🛡️ MANDATORY SKILL LOADING (BEFORE ANY PYTHON / ARCHITECTURE WORK)

Before any Python or architecture work, subagents MUST load these skills (in order):
1. `coding` — load via `skill coding` or read `.agents/skills/coding/SKILL.md`
2. `pydantic` — load via `skill pydantic` or read `.agents/skills/pydantic/SKILL.md`
3. `council-ops` — load via `skill council-ops` or read `.agents/skills/council-ops/SKILL.md`

These skills provide the authoritative local definitions; never search externally.

- **Coding & Compliance Skill**: `coding` (located at `.agents/skills/coding/SKILL.md`)
  - Transformation recipes for CC <= 5, nesting depth <= 3, `extra="forbid"`, zero `Any`.
  - Mandatory: `ConfigDict(extra="forbid", validate_assignment=True)` on all Pydantic models.
  - Zero `# type: ignore` / `# pyright: ignore`.
  - Zero empty fallback swallows (`return None`, `return ""`, `return []`, `return 0`). Fail loud.

## 🛑 ZERO INTERNET SEARCHES / EXA POLICY (NO EXCEPTIONS)

- Subagents must NEVER perform `websearch`, `webfetch`, Exa searches, or any internet query for local codebase terms, function names, classes, module symbols, or repository implementations.
- Everything required is local: repo files, `.agents/skills/*/SKILL.md`, `coding` skill, `pydantic` skill, and `council-ops` skill.
- Searching the web for local symbols is strictly banned; rely on `grep`, `glob`, and local skills only.

## Non-Interactive Shell Commands

**ALWAYS use non-interactive flags** with file operations to avoid hanging on confirmation prompts.

Shell commands like `cp`, `mv`, and `rm` may be aliased to include `-i` (interactive) mode on some systems, causing the agent to hang indefinitely waiting for y/n input.

**Use these forms instead:**
```bash
# Force overwrite without prompting
cp -f source dest           # NOT: cp source dest
mv -f source dest           # NOT: mv source dest
rm -f file                  # NOT: rm file

# For recursive operations
rm -rf directory            # NOT: rm -r directory
cp -rf source dest          # NOT: cp -r source dest
```

**Other commands that may prompt:**
- `scp` - use `-o BatchMode=yes` for non-interactive
- `ssh` - use `-o BatchMode=yes` to fail instead of prompting
- `apt-get` - use `-y` flag
- `brew` - use `HOMEBREW_NO_AUTO_UPDATE=1` env var

## Code Hygiene & Anti-Slop Guardrail (`uv run guard`)

All Python code in this repository MUST pass the standalone AST guardrail before being committed:

```bash
uv run guard <path_to_file>
```

## ⚡ CONTEXT & PROMPT DISCIPLINE (TIGHT BOUNDS < 200k TOKENS)

- Subagents must stay under tight context bounds (< 200k tokens); work surgically slice-by-slice without context explosion.
- Load skills (`coding`, `pydantic`, `council-ops`) before each work slice; re-read only the relevant `SKILL.md` sections, not entire repos.
- Never accumulate full file trees in context; grep/glob to the slice, read only the targeted file/block, edit, verify with `uv run guard`, then drop from working memory.
- Zero web searches, zero external docs fetches; everything authoritative is inside `.agents/skills/`.

### Mandatory Rules Enforced:
1. **Cyclomatic Complexity (CC) <= 5**: Every function, method, and helper must maintain CC <= 5 (enforced via Radon). Functions with CC >= 6 fail immediately. Decompose logic into small, single-purpose helpers.
2. **Nesting Depth <= 3**: Maximum 3 levels of nested control flow (`if`, `for`, `while`, `try`).
3. **No Banned Silent Fallbacks**: Never swallow exceptions with dummy return literals (`return None`, `return ""`, `return []`, `return 0`). Fail loud and fast.
4. **Strict Schema & Immutability**: Domain models and council records must inherit from `pydantic.BaseModel` with strict schema validation.
5. **No Type Ignores**: `# type: ignore` and `# pyright: ignore` are strictly banned.
6. **Zero Dead Defaults / Any**: Banned `typing.Any` at interfaces; ban default cheat assignments.
7. **Pre-Commit Enforcement**: A git pre-commit hook automatically runs `uv run guard` on all staged `.py` files.

<!-- BEGIN BEADS INTEGRATION v:1 profile:minimal hash:46cd31e7 -->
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
   bdx dolt push
   git push
   git status
   ```
5. **Hand off** - Summarize changes, validation, issue status, and any blocked sync/commit/push step

**Critical rules:**
- Explicit user or orchestrator instructions override this Beads block.
- Do not commit or push without clear authority from the active profile or the current user request.
- If a required sync or push is blocked, stop and report the exact command and error.
<!-- END BEADS INTEGRATION -->

<!-- BEGIN BEADS CODEX SETUP: generated by bd setup codex -->
## Beads Issue Tracker

Use Beads (`bdx`) for durable task tracking in repositories that include it. Use the `beads` skill at `.agents/skills/beads/SKILL.md` (project install) or `~/.agents/skills/beads/SKILL.md` (global install) for Beads workflow guidance, then use the `bdx` CLI for issue operations.

### Quick Reference

```bash
bdx ready                # Find available work
bdx show <id>            # View issue details
bdx update <id> --claim  # Claim work
bdx close <id>           # Complete work
bdx context                # Refresh Beads context
```

### Rules

- Use `bdx` for all task tracking; do not create markdown TODO lists.
- Run `bdx context` when Beads context is missing or stale. Codex 0.129.0+ can load Beads context automatically through native hooks; use `/hooks` to inspect or toggle them.
- Keep persistent project memory in Beads via `bdx remember`; do not create ad hoc memory files.

**Architecture in one line:** issues live in a local Dolt DB; sync uses `refs/dolt/data` on your git remote; `.beads/issues.jsonl` is a passive export. See https://github.com/gastownhall/beads/blob/main/docs/core-concepts/sync-concepts.md for details and anti-patterns.
<!-- END BEADS CODEX SETUP -->
