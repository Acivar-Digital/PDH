"""Sequential Creator -> Contrarian -> Synthesizer council deliberation runner."""

from collections.abc import Awaitable, Callable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict
from pydantic_ai import Agent, AgentRunResult
from pydantic_ai.messages import ModelRequest, UserPromptPart

from core.controls import get_context_budgets
from council.agents import PERSONA_BADGES, get_council_agent, get_persona_reasoning
from council.context import (
    MessageHistory,
    TurnHistoryList,
    estimate_tokens,
    filter_thinking_parts,
    truncate_history_to_budget,
)
from council.memory import (
    TurnTranscriptRecord,
    append_turn_record,
    load_turn_history,
    render_md_twin,
)
from council.resilience import (
    EmptyOutputError,
    run_with_fallback,
    run_with_nudge,
    run_with_retry,
)
from council.telemetry import (
    DeliberationMetrics,
    calculate_deliberation_metrics,
    log_deliberation_summary,
    trace_persona_turn,
)

type CouncilAgent = Agent[object, str]
type ResilientOperation = Callable[[], Awaitable[str]]

_NUDGE_SUFFIX = "\n\nYour previous reply was blank. Respond now with a concrete, non-empty answer."
_PERSONA_ORDER: tuple[str, ...] = ("creator", "contrarian", "synthesizer")

_fallback_agents: dict[str, CouncilAgent] = {}


class CouncilDeliberationError(Exception):
    """Raised when a persona fails after its bounded retry policy is exhausted."""

    def __init__(
        self,
        chat_id: int,
        session_id: str,
        failed_persona: str,
        completed_turns: list[TurnTranscriptRecord],
        original_error: Exception,
    ) -> None:
        """Capture failure context while retaining all successfully persisted turns."""
        self.chat_id = chat_id
        self.session_id = session_id
        self.failed_persona = failed_persona
        self.completed_turns = list(completed_turns)
        self.original_error = original_error
        super().__init__(
            f"Council deliberation failed for persona {failed_persona} "
            f"in chat {chat_id}, session {session_id}: {original_error}"
        )

    @property
    def partial_transcript(self) -> list[TurnTranscriptRecord]:
        """Return the immutable copy of turns completed prior to failure."""
        return list(self.completed_turns)


class DeliberationResult(BaseModel):
    """Validated result of one sequential three-persona council round."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True, frozen=True)

    chat_id: int
    session_id: str
    turns: list[TurnTranscriptRecord]
    consensus_text: str
    metrics: DeliberationMetrics


def _badge_output(persona_key: str, round_num: int, output: str) -> str:
    """Add the persona's deterministic emoji badge and round marker."""
    return f"{PERSONA_BADGES[persona_key]} R{round_num}\n\n{output}"


def _normalize_topic(topic: str) -> str:
    """Return a non-empty deliberation topic."""
    normalized_topic = topic.strip()
    if not normalized_topic:
        raise ValueError("Topic cannot be empty for council deliberation")
    return normalized_topic


def _validate_round(round_num: int) -> None:
    """Reject non-positive deliberation round numbers."""
    if round_num <= 0:
        raise ValueError("round_num must be greater than zero")


def _failed_persona(completed_turn_count: int) -> str:
    """Infer the active persona from the number of completed turns."""
    if 0 <= completed_turn_count < len(_PERSONA_ORDER):
        return _PERSONA_ORDER[completed_turn_count]
    return "creator"


def _include_reasoning_for(persona_key: str) -> bool:
    """Return the persona's declared reasoning flag via get_persona_reasoning."""
    return get_persona_reasoning(persona_key)


def _render_kept_memory(chat_id: int, session_id: str, turns: TurnHistoryList) -> str:
    """Render budget-truncated turns as degraded prior-memory text."""
    header = f"=== PRIOR COUNCIL WORKING MEMORY (TRUNCATED) chat={chat_id} session={session_id} ==="
    bodies = "\n\n".join(turn.content for turn in turns)
    if not bodies:
        return header
    return f"{header}\n{bodies}"


def _resolve_prior_memory_text(chat_id: int, session_id: str, turns: TurnHistoryList) -> str:
    """Resolve prior memory text within token budget constraints."""
    budgets = get_context_budgets()
    total_estimate = sum(estimate_tokens(turn.content) for turn in turns)
    if total_estimate > budgets.max_history_tokens:
        kept = truncate_history_to_budget(turns, budgets.max_history_tokens)
        return _render_kept_memory(chat_id, session_id, kept)
    return render_md_twin(chat_id, session_id)


def _build_prior_memory_history(chat_id: int, session_id: str) -> list[ModelRequest]:
    """Load prior session turns into a budget-truncated Pydantic AI request message."""
    turns = load_turn_history(chat_id, session_id)
    prior_memory = _resolve_prior_memory_text(chat_id, session_id, turns)
    if not prior_memory:
        return []
    return [
        ModelRequest(
            parts=[UserPromptPart(content=f"=== PRIOR COUNCIL WORKING MEMORY ===\n{prior_memory}")],
        ),
    ]


def get_fallback_agent(persona_key: str) -> CouncilAgent:
    """Return the cached same-facade degraded agent (primary facade, no swap)."""
    normalized = persona_key.strip().lower()
    cached = _fallback_agents.get(normalized)
    if cached is not None:
        return cached
    # Same-facade: reuse the primary persona facade directly (no LiteRouter swap).
    _fallback_agents[normalized] = get_council_agent(persona_key)
    return _fallback_agents[normalized]


def _nudge_prompt(prompt: str) -> str:
    """Append the blank-output tightening instruction to a persona prompt."""
    return f"{prompt}{_NUDGE_SUFFIX}"


def _contrarian_prompt(creator_output: str) -> str:
    """Compose the Contrarian prompt challenging the Creator proposal."""
    return (
        "Creator output:\n\n"
        f"{creator_output}\n\n"
        "Challenge its assumptions, identify failure modes, probe edge cases, and expose vulnerabilities."
    )


def _synthesizer_prompt(creator_output: str, contrarian_output: str) -> str:
    """Compose the Synthesizer prompt reconciling both outputs."""
    return (
        "Creator output:\n\n"
        f"{creator_output}\n\n"
        "Contrarian output:\n\n"
        f"{contrarian_output}\n\n"
        "Weigh both contributions, resolve disagreements, and produce an actionable consensus."
    )


def _select_winning_result(
    persona_key: str,
    text: str,
    results: list[AgentRunResult[str]],
) -> AgentRunResult[str]:
    """Return the backing agent result whose output matches the resilient turn text."""
    if not results:
        raise RuntimeError(f"{persona_key} deliberation finished without a backing agent result")
    winner = results[-1]
    if winner.output.strip() != text.strip():
        raise RuntimeError(f"{persona_key} resilient text does not match its backing agent result")
    return winner


async def _run_guarded_fallback(
    persona_key: str,
    primary: ResilientOperation,
    fallback: ResilientOperation,
) -> str:
    """Pivot to fallback on persistent failure while keeping blanks loud."""
    try:
        text = await run_with_fallback(primary, fallback)
    except EmptyOutputError as exc:
        raise ValueError(f"{persona_key} produced an empty deliberation turn") from exc
    if not text.strip():
        raise ValueError(f"{persona_key} produced an empty deliberation turn")
    return text


async def _run_resilient_result(
    agent: CouncilAgent,
    persona_key: str,
    prompt: str,
    history: MessageHistory,
) -> AgentRunResult[str]:
    """Run one persona with semantic retry and LiteRouter fallback, keeping the winner."""
    results: list[AgentRunResult[str]] = []
    failures: list[Exception] = []

    async def _primary_text() -> str:
        result = await run_with_retry(lambda: agent.run(prompt, message_history=history))
        results.append(result)
        return result.output.strip()

    async def _nudged_text() -> str:
        result = await run_with_retry(lambda: agent.run(_nudge_prompt(prompt), message_history=history))
        results.append(result)
        return result.output.strip()

    async def _primary_with_nudge() -> str:
        try:
            return await run_with_nudge(_primary_text, _nudged_text)
        except Exception as exc:
            failures.append(exc)
            raise

    async def _fallback_text() -> str:
        # Same-facade fallback: reuse primary facade agent (already cached above).
        try:
            result = await agent.run(prompt, message_history=history)
        except Exception as exc:
            if failures:
                raise failures[0] from exc
            raise
        results.append(result)
        return result.output.strip()

    text = await _run_guarded_fallback(persona_key, _primary_with_nudge, _fallback_text)
    return _select_winning_result(persona_key, text, results)


async def _run_agent_turn(
    agent: CouncilAgent,
    persona_key: str,
    prompt: str,
    chat_id: int,
    session_id: str,
    round_num: int,
) -> TurnTranscriptRecord:
    """Run one persona with budgeted prior turns and append its validated transcript record."""
    prior_history = _build_prior_memory_history(chat_id, session_id)
    filtered_history = filter_thinking_parts(prior_history, _include_reasoning_for(persona_key))
    result = await trace_persona_turn(
        persona_key,
        round_num,
        len(prompt),
        lambda: _run_resilient_result(agent, persona_key, prompt, filtered_history),
    )
    output = result.output.strip()

    record = TurnTranscriptRecord(
        turn_id=str(uuid4()),
        chat_id=chat_id,
        session_id=session_id,
        persona=persona_key,
        round_num=round_num,
        timestamp=result.timestamp,
        content=_badge_output(persona_key, round_num, output),
        tokens_used=result.usage.total_tokens,
    )
    append_turn_record(chat_id, session_id, record)
    return record


async def _run_creator_step(
    chat_id: int,
    session_id: str,
    topic: str,
    round_num: int,
) -> TurnTranscriptRecord:
    """Execute and persist the Creator proposal."""
    agent = get_council_agent("creator")
    return await _run_agent_turn(agent, "creator", topic, chat_id, session_id, round_num)


async def _run_contrarian_step(
    chat_id: int,
    session_id: str,
    creator_output: str,
    round_num: int,
) -> TurnTranscriptRecord:
    """Execute and persist a challenge grounded in the Creator output."""
    prompt = _contrarian_prompt(creator_output)
    agent = get_council_agent("contrarian")
    return await _run_agent_turn(agent, "contrarian", prompt, chat_id, session_id, round_num)


async def _run_synthesizer_step(
    chat_id: int,
    session_id: str,
    creator_output: str,
    contrarian_output: str,
    round_num: int,
) -> TurnTranscriptRecord:
    """Execute and persist a consensus grounded in both preceding outputs."""
    prompt = _synthesizer_prompt(creator_output, contrarian_output)
    agent = get_council_agent("synthesizer")
    return await _run_agent_turn(agent, "synthesizer", prompt, chat_id, session_id, round_num)


async def _execute_deliberation_sequence(
    chat_id: int,
    session_id: str,
    topic: str,
    round_num: int,
) -> list[TurnTranscriptRecord]:
    """Execute sequential Creator -> Contrarian -> Synthesizer deliberation turns."""
    completed_turns: list[TurnTranscriptRecord] = []
    try:
        creator = await _run_creator_step(chat_id, session_id, topic, round_num)
        completed_turns.append(creator)

        contrarian = await _run_contrarian_step(chat_id, session_id, creator.content, round_num)
        completed_turns.append(contrarian)

        synthesizer = await _run_synthesizer_step(
            chat_id,
            session_id,
            creator.content,
            contrarian.content,
            round_num,
        )
        completed_turns.append(synthesizer)
        return completed_turns
    except CouncilDeliberationError:
        raise
    except Exception as exc:
        raise CouncilDeliberationError(
            chat_id=chat_id,
            session_id=session_id,
            failed_persona=_failed_persona(len(completed_turns)),
            completed_turns=list(completed_turns),
            original_error=exc,
        ) from exc


async def run_council_deliberation(
    chat_id: int,
    session_id: str,
    topic: str,
    round_num: int = 1,
) -> DeliberationResult:
    """Run one sequential Council DAG and return its persisted transcript."""
    normalized_topic = _normalize_topic(topic)
    _validate_round(round_num)

    turns = await _execute_deliberation_sequence(chat_id, session_id, normalized_topic, round_num)
    metrics = calculate_deliberation_metrics(turns)
    log_deliberation_summary(chat_id, session_id, metrics)

    return DeliberationResult(
        chat_id=chat_id,
        session_id=session_id,
        turns=turns,
        consensus_text=turns[-1].content,
        metrics=metrics,
    )


__all__ = [
    "CouncilDeliberationError",
    "DeliberationResult",
    "get_fallback_agent",
    "run_council_deliberation",
]
