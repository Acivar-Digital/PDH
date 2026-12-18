"""Tests for the sequential Council deliberation DAG runner."""

from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelRequest, UserPromptPart

from council import memory
from council.dag import CouncilDeliberationError, DeliberationResult, run_council_deliberation

CHAT_ID = 42
SESSION_ID = "dag-session"
TOPIC = "Design a resilient event pipeline"
TIMESTAMP = datetime(2026, 9, 22, 12, 30, tzinfo=UTC)
CREATOR_OUTPUT = "Use an idempotent event ledger."
CONTRARIAN_OUTPUT = "Add duplicate detection and replay tests."
SYNTHESIZER_OUTPUT = "Use an idempotent ledger with replay coverage."

type AgentDouble = tuple[Agent[object, str], AsyncMock]
type AgentTriples = tuple[AgentDouble, AgentDouble, AgentDouble]


def _make_run_result(output: str, tokens_used: int) -> MagicMock:
    """Build a typed-at-runtime agent result double."""
    usage = MagicMock()
    usage.total_tokens = tokens_used
    result = MagicMock()
    result.output = output
    result.timestamp = TIMESTAMP
    result.usage = usage
    return result


def _make_agent(
    output: str,
    tokens_used: int,
    events: list[str],
    persona_key: str,
) -> AgentDouble:
    """Build an agent double that records when its awaited run starts."""
    result = _make_run_result(output, tokens_used)

    async def invoke(prompt: str, message_history: list[ModelRequest]) -> MagicMock:
        events.append(persona_key)
        return result

    raw_agent = MagicMock()
    raw_agent.run = AsyncMock(side_effect=invoke)
    agent = cast(Agent[object, str], raw_agent)
    return agent, raw_agent.run


def _build_agent_doubles(events: list[str]) -> AgentTriples:
    """Build the three deterministic persona agent doubles."""
    return (
        _make_agent(CREATOR_OUTPUT, 11, events, "creator"),
        _make_agent(CONTRARIAN_OUTPUT, 17, events, "contrarian"),
        _make_agent(SYNTHESIZER_OUTPUT, 23, events, "synthesizer"),
    )


@pytest.fixture
def sessions_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect the memory bridge to an isolated temporary directory."""
    target = tmp_path / "sessions"
    monkeypatch.setattr(memory, "SESSIONS_DIR", target)
    return target


def _assert_execution_order(events: list[str]) -> None:
    """Assert the fixed Creator, Contrarian, Synthesizer execution order."""
    assert events == ["creator", "contrarian", "synthesizer"]


def _assert_agent_lookup(mock_get_agent: MagicMock) -> None:
    """Assert persona lookups happen in DAG order."""
    mock_get_agent.assert_has_calls(
        [call("creator"), call("contrarian"), call("synthesizer")],
        any_order=False,
    )


def _prompt_args(mock: AsyncMock, prompt_name: str) -> tuple[str, ...]:
    """Return the awaited prompt arguments or fail loudly for an unexpected agent call."""
    mock.assert_awaited_once()
    prompt_args = mock.await_args
    if prompt_args is None:
        raise AssertionError(f"{prompt_name} agent run has no awaited call")
    return prompt_args.args


def _message_history(mock: AsyncMock) -> list[ModelRequest]:
    """Return the message history passed to an agent run."""
    mock.assert_awaited_once()
    if mock.await_args is None:
        raise AssertionError("agent run has no awaited call")
    return cast(list[ModelRequest], mock.await_args.kwargs["message_history"])


def _prior_memory_text(mock: AsyncMock) -> str:
    """Return the prior-memory user prompt passed to an agent run."""
    history = _message_history(mock)
    request = history[0]
    part = request.parts[0]
    assert isinstance(request, ModelRequest)
    assert isinstance(part, UserPromptPart)
    assert isinstance(part.content, str)
    return cast(str, part.content)


def _assert_empty_history(mock: AsyncMock) -> None:
    """Assert an agent run received no prior message history."""
    assert _message_history(mock) == []


def _assert_prior_memory_history(mock: AsyncMock, prior_memory: str) -> None:
    """Assert an agent run received the session's rendered prior turns."""
    assert _prior_memory_text(mock).startswith(f"=== PRIOR COUNCIL WORKING MEMORY ===\n{prior_memory}")


def _assert_prompt_contracts(
    creator_run: AsyncMock,
    contrarian_run: AsyncMock,
    synthesizer_run: AsyncMock,
    round_num: int,
) -> None:
    """Assert each persona receives the correct dependency-aware prompt."""
    expected_creator = f"🏛️ [Council • Creator] R{round_num}\n\n{CREATOR_OUTPUT}"
    expected_contrarian = f"⚖️ [Council • Contrarian] R{round_num}\n\n{CONTRARIAN_OUTPUT}"
    assert _prompt_args(creator_run, "Creator") == (TOPIC,)
    assert _prompt_args(contrarian_run, "Contrarian") == (
        "Creator output:\n\n"
        f"{expected_creator}\n\n"
        "Challenge its assumptions, identify failure modes, probe edge cases, and expose vulnerabilities.",
    )
    assert _prompt_args(synthesizer_run, "Synthesizer") == (
        "Creator output:\n\n"
        f"{expected_creator}\n\n"
        "Contrarian output:\n\n"
        f"{expected_contrarian}\n\n"
        "Weigh both contributions, resolve disagreements, and produce an actionable consensus.",
    )


def _assert_result_identity(result: DeliberationResult) -> None:
    """Assert result scope identity."""
    assert (result.chat_id, result.session_id) == (CHAT_ID, SESSION_ID)


def _assert_result_personas(result: DeliberationResult) -> None:
    """Assert fixed persona order."""
    assert [turn.persona for turn in result.turns] == ["creator", "contrarian", "synthesizer"]


def _assert_result_contents(result: DeliberationResult, round_num: int) -> None:
    """Assert deterministic persona badges and turn content."""
    expected_creator = f"🏛️ [Council • Creator] R{round_num}\n\n{CREATOR_OUTPUT}"
    expected_contrarian = f"⚖️ [Council • Contrarian] R{round_num}\n\n{CONTRARIAN_OUTPUT}"
    expected_synthesizer = f"✨ [Council • Synthesizer] R{round_num}\n\n{SYNTHESIZER_OUTPUT}"
    assert [turn.content for turn in result.turns] == [
        expected_creator,
        expected_contrarian,
        expected_synthesizer,
    ]


def _assert_result_tokens(result: DeliberationResult) -> None:
    """Assert per-turn token usage is retained."""
    assert [turn.tokens_used for turn in result.turns] == [11, 17, 23]


def _assert_result_consensus(result: DeliberationResult, round_num: int) -> None:
    """Assert consensus is the Synthesizer's badged output."""
    expected_synthesizer = f"✨ [Council • Synthesizer] R{round_num}\n\n{SYNTHESIZER_OUTPUT}"
    assert result.consensus_text == expected_synthesizer


def _assert_result_schema(result: DeliberationResult) -> None:
    """Assert the result exposes exactly the required public fields."""
    assert list(result.model_dump()) == ["chat_id", "session_id", "turns", "consensus_text", "metrics"]


def _assert_result_contract(result: DeliberationResult, round_num: int) -> None:
    """Assert every DeliberationResult output contract."""
    _assert_result_identity(result)
    _assert_result_personas(result)
    _assert_result_contents(result, round_num)
    _assert_result_tokens(result)
    _assert_result_consensus(result, round_num)
    _assert_result_schema(result)


def _assert_jsonl_contract(result: DeliberationResult, jsonl_path: Path) -> None:
    """Assert the JSONL ledger contains exactly the returned transcript."""
    persisted = memory.load_turn_history(CHAT_ID, SESSION_ID)
    assert persisted == result.turns
    assert [record.model_dump_json() for record in persisted] == jsonl_path.read_text(encoding="utf-8").splitlines()


def _assert_markdown_contract(sessions_dir: Path, round_num: int) -> None:
    """Assert the Markdown twin exists and renders the persisted persona turn."""
    md_path = sessions_dir / str(CHAT_ID) / f"{SESSION_ID}.md"
    assert md_path.is_file()
    assert f"## [creator] R{round_num}" in md_path.read_text(encoding="utf-8")


def _assert_persistence_contract(result: DeliberationResult, sessions_dir: Path, round_num: int) -> None:
    """Assert both memory bridge artifacts match the returned transcript."""
    _assert_jsonl_contract(result, sessions_dir / str(CHAT_ID) / f"{SESSION_ID}.jsonl")
    _assert_markdown_contract(sessions_dir, round_num)


@pytest.mark.parametrize("round_num", [1, 3])
async def test_deliberation_runs_creator_contrarian_synthesizer_sequentially(
    round_num: int,
    sessions_dir: Path,
) -> None:
    """The DAG awaits each persona in declaration order and persists all turns."""
    events: list[str] = []
    (
        (creator_agent, creator_run),
        (contrarian_agent, contrarian_run),
        (synthesizer_agent, synthesizer_run),
    ) = _build_agent_doubles(events)

    with patch(
        "council.dag.get_council_agent",
        side_effect=[creator_agent, contrarian_agent, synthesizer_agent],
    ) as mock_get_agent:
        result = await run_council_deliberation(
            CHAT_ID,
            SESSION_ID,
            TOPIC,
            round_num=round_num,
        )

    _assert_execution_order(events)
    _assert_agent_lookup(mock_get_agent)
    _assert_prompt_contracts(creator_run, contrarian_run, synthesizer_run, round_num)
    _assert_result_contract(result, round_num)
    _assert_persistence_contract(result, sessions_dir, round_num)

    with pytest.raises(ValueError):
        result.consensus_text = "mutated consensus"


async def test_subsequent_deliberation_injects_prior_turns_into_agent_history(
    sessions_dir: Path,
) -> None:
    """A later deliberation passes the prior Markdown transcript as message history."""
    first_events: list[str] = []
    (
        (first_creator_agent, _),
        (first_contrarian_agent, _),
        (first_synthesizer_agent, _),
    ) = _build_agent_doubles(first_events)

    with patch(
        "council.dag.get_council_agent",
        side_effect=[first_creator_agent, first_contrarian_agent, first_synthesizer_agent],
    ):
        await run_council_deliberation(CHAT_ID, SESSION_ID, TOPIC)

    prior_memory = memory.render_md_twin(CHAT_ID, SESSION_ID)
    second_events: list[str] = []
    (
        (second_creator_agent, second_creator_run),
        (second_contrarian_agent, second_contrarian_run),
        (second_synthesizer_agent, second_synthesizer_run),
    ) = _build_agent_doubles(second_events)

    with patch(
        "council.dag.get_council_agent",
        side_effect=[second_creator_agent, second_contrarian_agent, second_synthesizer_agent],
    ):
        await run_council_deliberation(CHAT_ID, SESSION_ID, TOPIC, round_num=2)

    _assert_prior_memory_history(second_creator_run, prior_memory)
    _assert_prior_memory_history(second_contrarian_run, prior_memory)
    _assert_prior_memory_history(second_synthesizer_run, prior_memory)


@pytest.mark.parametrize(
    ("topic", "round_num"),
    [
        ("", 1),
        ("   ", 1),
        (TOPIC, 0),
    ],
)
async def test_deliberation_rejects_invalid_public_inputs(
    topic: str,
    round_num: int,
    sessions_dir: Path,
) -> None:
    """Empty topics and non-positive rounds fail before any agent or memory call."""
    with pytest.raises(ValueError):
        await run_council_deliberation(CHAT_ID, SESSION_ID, topic, round_num=round_num)

    assert not sessions_dir.exists()


async def test_empty_agent_output_fails_without_writing_a_turn(
    sessions_dir: Path,
) -> None:
    """An empty persona response fails loudly instead of creating a synthetic record."""
    events: list[str] = []
    creator_agent, _ = _make_agent("", 5, events, "creator")
    contrarian_agent, _ = _make_agent(CONTRARIAN_OUTPUT, 7, events, "contrarian")
    synthesizer_agent, _ = _make_agent(SYNTHESIZER_OUTPUT, 9, events, "synthesizer")

    with patch(
        "council.dag.get_council_agent",
        side_effect=[creator_agent, contrarian_agent, synthesizer_agent],
    ):
        with pytest.raises(CouncilDeliberationError) as exc_info:
            await run_council_deliberation(CHAT_ID, SESSION_ID, TOPIC)
    assert isinstance(exc_info.value.original_error, ValueError)
    assert "creator produced an empty deliberation turn" in str(exc_info.value.original_error)

    assert not (sessions_dir / str(CHAT_ID) / f"{SESSION_ID}.jsonl").exists()


async def test_failed_later_turn_preserves_already_persisted_transcript(
    sessions_dir: Path,
) -> None:
    """A Contrarian failure leaves the successfully persisted Creator turn intact."""
    events: list[str] = []
    creator_agent, _ = _make_agent(CREATOR_OUTPUT, 5, events, "creator")
    contrarian_agent, _ = _make_agent("", 7, events, "contrarian")
    synthesizer_agent, _ = _make_agent(SYNTHESIZER_OUTPUT, 9, events, "synthesizer")

    with patch(
        "council.dag.get_council_agent",
        side_effect=[creator_agent, contrarian_agent, synthesizer_agent],
    ):
        with pytest.raises(CouncilDeliberationError) as exc_info:
            await run_council_deliberation(CHAT_ID, SESSION_ID, TOPIC)
    assert isinstance(exc_info.value.original_error, ValueError)
    assert "contrarian produced an empty deliberation turn" in str(exc_info.value.original_error)

    persisted = memory.load_turn_history(CHAT_ID, SESSION_ID)
    assert [record.persona for record in persisted] == ["creator"]
    assert persisted[0].content == f"🏛️ [Council • Creator] R1\n\n{CREATOR_OUTPUT}"
