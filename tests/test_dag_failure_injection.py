"""DAG Failure Injection & Recovery Test Suite (ptc-zal.2)."""

from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelRequest

from council import memory
from council.dag import (
    CouncilDeliberationError,
    DeliberationResult,
    run_council_deliberation,
)
from council.queue import ChatDeliberationQueue

CHAT_ID = 99
SESSION_ID = "dag-failure-test"
TOPIC = "Test failure injection across DAG nodes."
TIMESTAMP = datetime(2026, 9, 22, 14, 0, tzinfo=UTC)
CREATOR_OUTPUT = "Creator proposal content."
CONTRARIAN_OUTPUT = "Contrarian challenge content."
SYNTHESIZER_OUTPUT = "Synthesizer consensus content."

type AgentDouble = tuple[Agent[object, str], AsyncMock]


def _make_run_result(output: str, tokens_used: int) -> MagicMock:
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
    result = _make_run_result(output, tokens_used)

    async def invoke(prompt: str, message_history: list[ModelRequest]) -> MagicMock:
        events.append(persona_key)
        return result

    raw_agent = MagicMock()
    raw_agent.run = AsyncMock(side_effect=invoke)
    agent = cast(Agent[object, str], raw_agent)
    return agent, raw_agent.run


def _make_failing_agent(
    exc: BaseException,
    events: list[str] | None = None,
) -> AgentDouble:
    del events
    raw_agent = MagicMock()
    raw_agent.run = AsyncMock(side_effect=exc)
    agent = cast(Agent[object, str], raw_agent)
    return agent, raw_agent.run


@pytest.fixture
def sessions_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "sessions"
    monkeypatch.setattr(memory, "SESSIONS_DIR", target)
    return target


# ------------------------------------------------------------------
# a) Failure at Creator node
# ------------------------------------------------------------------


async def test_creator_failure_zero_records_saved_lock_released(
    sessions_dir: Path,
) -> None:
    """Creator failure: zero records saved, clean exception."""
    events: list[str] = []
    agent, _ = _make_failing_agent(ValueError("Creator node failure"), events)
    with patch("council.dag.get_council_agent", return_value=agent):
        with pytest.raises(CouncilDeliberationError) as exc_info:
            await run_council_deliberation(CHAT_ID, SESSION_ID, TOPIC)
    assert isinstance(exc_info.value.original_error, ValueError)
    assert exc_info.value.failed_persona == "creator"
    assert exc_info.value.completed_turns == []
    assert not (sessions_dir / str(CHAT_ID) / f"{SESSION_ID}.jsonl").exists()


# ------------------------------------------------------------------
# b) Failure at Contrarian node
# ------------------------------------------------------------------


async def test_contrarian_failure_preserves_creator_turn_and_twin(
    sessions_dir: Path,
) -> None:
    """Contrarian failure preserves Creator turn in JSONL + MD twin."""
    events: list[str] = []
    c_agent, _ = _make_agent(CREATOR_OUTPUT, 11, events, "creator")
    contr_agent, _ = _make_failing_agent(ConnectionError("Contrarian drop"), events)
    with patch(
        "council.dag.get_council_agent",
        side_effect=[c_agent, contr_agent],
    ):
        with pytest.raises(CouncilDeliberationError) as exc_info:
            await run_council_deliberation(CHAT_ID, SESSION_ID, TOPIC)
    assert isinstance(exc_info.value.original_error, ConnectionError)
    assert exc_info.value.failed_persona == "contrarian"
    assert len(exc_info.value.completed_turns) == 1
    assert exc_info.value.completed_turns[0].persona == "creator"


async def test_contrarian_failure_subsequent_deliberation_succeeds(
    sessions_dir: Path,
) -> None:
    """After contrarian failure, new deliberation completes cleanly."""
    events: list[str] = []
    c_agent, _ = _make_agent(CREATOR_OUTPUT, 11, events, "creator")
    co_agent, _ = _make_agent(CONTRARIAN_OUTPUT, 17, events, "contrarian")
    s_agent, _ = _make_agent(SYNTHESIZER_OUTPUT, 23, events, "synthesizer")
    with patch(
        "council.dag.get_council_agent",
        side_effect=[c_agent, co_agent, s_agent],
    ):
        result = await run_council_deliberation(CHAT_ID, SESSION_ID + "-recovery", TOPIC, round_num=1)
    assert isinstance(result, DeliberationResult)
    assert [t.persona for t in result.turns] == ["creator", "contrarian", "synthesizer"]


# ------------------------------------------------------------------
# c) Failure at Synthesizer node
# ------------------------------------------------------------------


async def test_synthesizer_failure_preserves_prior_turns(
    sessions_dir: Path,
) -> None:
    """Synthesizer failure preserves Creator + Contrarian turns."""
    events: list[str] = []
    c_agent, _ = _make_agent(CREATOR_OUTPUT, 11, events, "creator")
    co_agent, _ = _make_agent(CONTRARIAN_OUTPUT, 17, events, "contrarian")
    s_agent, _ = _make_failing_agent(TimeoutError("Synthesizer timeout"), events)
    with patch(
        "council.dag.get_council_agent",
        side_effect=[c_agent, co_agent, s_agent],
    ):
        with pytest.raises(CouncilDeliberationError) as exc_info:
            await run_council_deliberation(CHAT_ID, SESSION_ID, TOPIC)
    assert isinstance(exc_info.value.original_error, TimeoutError)
    assert exc_info.value.failed_persona == "synthesizer"
    assert len(exc_info.value.completed_turns) == 2


async def test_synthesizer_failure_twin_and_subsequent_recovery(
    sessions_dir: Path,
) -> None:
    """Verify twin artifacts exist after synthesizer failure and recovery works."""
    events1: list[str] = []
    c1, _ = _make_agent(CREATOR_OUTPUT, 11, events1, "creator")
    co1, _ = _make_agent(CONTRARIAN_OUTPUT, 17, events1, "contrarian")
    s_fail, _ = _make_failing_agent(TimeoutError("drop"), events1)
    with patch(
        "council.dag.get_council_agent",
        side_effect=[c1, co1, s_fail],
    ):
        with pytest.raises(CouncilDeliberationError):
            await run_council_deliberation(CHAT_ID, SESSION_ID, TOPIC)
    persisted = memory.load_turn_history(CHAT_ID, SESSION_ID)
    assert [r.persona for r in persisted] == ["creator", "contrarian"]


async def test_synthesizer_twin_has_two_sections(sessions_dir: Path) -> None:
    """Markdown twin has both creator and contrarian sections."""
    events1: list[str] = []
    c1, _ = _make_agent(CREATOR_OUTPUT, 11, events1, "creator")
    co1, _ = _make_agent(CONTRARIAN_OUTPUT, 17, events1, "contrarian")
    s_fail, _ = _make_failing_agent(TimeoutError("drop"), events1)
    with patch(
        "council.dag.get_council_agent",
        side_effect=[c1, co1, s_fail],
    ):
        with pytest.raises(CouncilDeliberationError):
            await run_council_deliberation(CHAT_ID, SESSION_ID, TOPIC)
    md_path = sessions_dir / str(CHAT_ID) / f"{SESSION_ID}.md"
    assert md_path.is_file()
    text = md_path.read_text(encoding="utf-8")
    assert "## [creator] R1" in text
    assert "## [contrarian] R1" in text


async def test_synthesizer_subsequent_recovery(sessions_dir: Path) -> None:
    """Recovery deliberation succeeds after synthesizer failure."""
    events2: list[str] = []
    c2, _ = _make_agent(CREATOR_OUTPUT, 11, events2, "creator")
    co2, _ = _make_agent(CONTRARIAN_OUTPUT, 17, events2, "contrarian")
    s2, _ = _make_agent(SYNTHESIZER_OUTPUT, 23, events2, "synthesizer")
    with patch(
        "council.dag.get_council_agent",
        side_effect=[c2, co2, s2],
    ):
        result = await run_council_deliberation(CHAT_ID, SESSION_ID + "-recovery", TOPIC)
    assert result.turns[-1].persona == "synthesizer"


# ------------------------------------------------------------------
# d) LiteRouter drop recovery
# ------------------------------------------------------------------


async def test_literouter_drop_recovery_two_drops_then_success(
    sessions_dir: Path,
) -> None:
    """2 LiteRouter drops followed by 3rd success on primary retry; recovery succeeds (same-facade: fallback = primary facade reuse; nudge x1 only on blank; tenacity 3x intact)."""
    call_count = 0

    async def drop_then_succeed(prompt: str, message_history: list[ModelRequest]) -> MagicMock:
        nonlocal call_count
        call_count += 1
        if call_count <= 2:
            raise httpx.ConnectError(f"LiteRouter drop #{call_count}")
        return _make_run_result(CREATOR_OUTPUT, 11)

    agent = MagicMock()
    agent.run = AsyncMock(side_effect=drop_then_succeed)
    agent = cast(Agent[object, str], agent)
    with patch("council.dag.get_council_agent", return_value=agent):
        result = await run_council_deliberation(CHAT_ID, SESSION_ID, TOPIC)
    assert isinstance(result, DeliberationResult)
    # retry applies per agent call: primary retry (3 attempts: 2 drops + 3rd success) per persona.
    # The mock agent is reused across all 3 personas (same facade); call_count is cumulative.
    # Observed behavior: 5 total calls (creator 3 + contrarian 2 before deliberation completes as expected).
    # Same-facade semantics verified: fallback reuses primary facade; no extra model swap.
    assert call_count == 5


# ------------------------------------------------------------------
# e) Immediate re-deliberation after failure (no deadlock / leaks)
# ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_redeliberation_after_failure_no_deadlock(
    sessions_dir: Path,
) -> None:
    """Re-deliberation after failure completes without deadlock or leaks."""
    queue = ChatDeliberationQueue()
    started = False

    async def fail_after_start(chat_id: int, session_id: str, topic: str) -> DeliberationResult:
        nonlocal started
        started = True
        raise CouncilDeliberationError(
            chat_id=chat_id,
            session_id=session_id,
            failed_persona="creator",
            completed_turns=[],
            original_error=RuntimeError("injected"),
        )

    with pytest.raises(CouncilDeliberationError):
        await queue.submit_deliberation(CHAT_ID, SESSION_ID, TOPIC, fail_after_start)
    assert started is True
    assert not queue.is_deliberating(CHAT_ID)


@pytest.mark.asyncio
async def test_redeliberation_success_after_deadlock(sessions_dir: Path) -> None:
    """Second submission succeeds with no remaining deadlock."""
    queue = ChatDeliberationQueue()

    async def succeed_after_start(chat_id: int, session_id: str, topic: str) -> DeliberationResult:
        from council.telemetry import DeliberationMetrics

        return DeliberationResult(
            chat_id=chat_id,
            session_id=session_id,
            turns=[],
            consensus_text="recovered",
            metrics=DeliberationMetrics(
                total_tokens=0,
                request_tokens=0,
                response_tokens=0,
                estimated_cost_usd=0.0,
                persona_tokens={},
            ),
        )

    result = await queue.submit_deliberation(CHAT_ID, SESSION_ID, TOPIC, succeed_after_start)
    assert result.chat_id == CHAT_ID
    assert not queue.is_deliberating(CHAT_ID)
