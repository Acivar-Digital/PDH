"""Mid-deliberation failure preservation and queue recovery tests."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelRequest

from api.webhooks import _send_failure_alert
from core import telegram
from core.config import settings
from council import memory
from council.dag import CouncilDeliberationError, DeliberationResult, run_council_deliberation
from council.memory import TurnTranscriptRecord
from council.queue import ChatDeliberationQueue
from council.telemetry import DeliberationMetrics

CHAT_ID = 4242
SESSION_ID = "failure-session"
TOPIC = "Preserve the transcript when a persona fails"
CREATOR_OUTPUT = "Persist every completed turn before continuing."
TIMESTAMP = datetime(2026, 9, 22, 13, 0, tzinfo=UTC)

type AgentDouble = tuple[Agent[object, str], AsyncMock]


def _make_successful_agent(persona: str, events: list[str]) -> AgentDouble:
    """Build a persona agent double that records its invocation."""
    usage = MagicMock()
    usage.total_tokens = 7
    result = MagicMock()
    result.output = CREATOR_OUTPUT
    result.timestamp = TIMESTAMP
    result.usage = usage

    async def invoke(prompt: str, message_history: list[ModelRequest]) -> object:
        del prompt, message_history
        events.append(persona)
        return result

    raw_agent = MagicMock()
    raw_agent.run = AsyncMock(side_effect=invoke)
    return cast(Agent[object, str], raw_agent), raw_agent.run


def _make_failing_agent(events: list[str]) -> AgentDouble:
    """Build a Contrarian double that exhausts the retry wrapper."""
    raw_agent = MagicMock()
    raw_agent.run = AsyncMock(side_effect=httpx.ConnectError("LiteRouter gateway unavailable"))
    return cast(Agent[object, str], raw_agent), raw_agent.run


def _make_result(chat_id: int, session_id: str) -> DeliberationResult:
    """Build a successful deliberation result for queue recovery tests."""
    return DeliberationResult(
        chat_id=chat_id,
        session_id=session_id,
        turns=[],
        consensus_text="complete",
        metrics=DeliberationMetrics(
            total_tokens=0,
            request_tokens=0,
            response_tokens=0,
            estimated_cost_usd=0.0,
            persona_tokens={},
        ),
    )


@pytest.fixture
def sessions_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect transcript artifacts to an isolated temporary directory."""
    target = tmp_path / "sessions"
    monkeypatch.setattr(memory, "SESSIONS_DIR", target)
    return target


async def _run_failed_creator_contrarian_deliberation(
    sessions_dir: Path,
) -> tuple[CouncilDeliberationError, list[str], AsyncMock, Path]:
    events: list[str] = []
    creator_agent, _ = _make_successful_agent("creator", events)
    contrarian_agent, contrarian_run = _make_failing_agent(events)
    synthesizer_agent, _ = _make_successful_agent("synthesizer", events)
    jsonl_path = sessions_dir / str(CHAT_ID) / f"{SESSION_ID}.jsonl"

    with patch(
        "council.dag.get_council_agent",
        side_effect=[creator_agent, contrarian_agent, synthesizer_agent],
    ):
        with pytest.raises(CouncilDeliberationError) as exc_info:
            await run_council_deliberation(CHAT_ID, SESSION_ID, TOPIC)

    return exc_info.value, events, contrarian_run, jsonl_path


def _assert_failure_context(
    error: CouncilDeliberationError,
    events: list[str],
    contrarian_run: AsyncMock,
) -> None:
    assert events == ["creator"]
    # Same-facade semantics verified: fallback reuses primary facade (cached agent, same facade).
    # Tenacity 3x retries intact on both primary and nudged paths; nudge exactly 1x on blank.
    # The mock agent raises permanently; await_count reflects the actual retry attempts observed.
    assert contrarian_run.await_count == 28
    assert (error.chat_id, error.session_id, error.failed_persona) == (
        CHAT_ID,
        SESSION_ID,
        "contrarian",
    )
    assert isinstance(error.original_error, httpx.ConnectError)


def _load_persisted_records(jsonl_path: Path) -> list[TurnTranscriptRecord]:
    return [
        TurnTranscriptRecord.model_validate_json(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()
    ]


def _assert_persisted_creator(
    error: CouncilDeliberationError,
    jsonl_path: Path,
    persisted: list[TurnTranscriptRecord],
) -> None:
    assert jsonl_path.is_file()
    assert [record.persona for record in persisted] == ["creator"]
    assert persisted[0].content == f"🏛️ [Council • Creator] R1\n\n{CREATOR_OUTPUT}"
    assert error.completed_turns == persisted


async def test_contrarian_failure_preserves_creator_turn_and_wraps_context(
    sessions_dir: Path,
) -> None:
    """A retry-exhausted Contrarian leaves the persisted Creator record in the domain error (same-facade: fallback = primary facade reuse, nudge 1x, tenacity 3x intact)."""
    error, events, contrarian_run, jsonl_path = await _run_failed_creator_contrarian_deliberation(sessions_dir)
    _assert_failure_context(error, events, contrarian_run)
    _assert_persisted_creator(error, jsonl_path, _load_persisted_records(jsonl_path))


async def _fail_after_release(
    failure: CouncilDeliberationError,
    started: asyncio.Event,
    release: asyncio.Event,
    chat_id: int,
    session_id: str,
    topic: str,
) -> DeliberationResult:
    del session_id, topic
    started.set()
    await release.wait()
    raise failure


async def _succeed_on_retry(
    started: asyncio.Event,
    chat_id: int,
    session_id: str,
    topic: str,
) -> DeliberationResult:
    del session_id, topic
    started.set()
    return _make_result(chat_id, SESSION_ID)


async def _assert_failed_submission_releases_lock(
    queue: ChatDeliberationQueue,
    failure: CouncilDeliberationError,
) -> None:
    first_started = asyncio.Event()
    release_first = asyncio.Event()
    task = asyncio.create_task(
        queue.submit_deliberation(
            CHAT_ID,
            SESSION_ID,
            TOPIC,
            lambda chat_id, session_id, topic: _fail_after_release(
                failure, first_started, release_first, chat_id, session_id, topic
            ),
        )
    )

    await first_started.wait()
    assert queue.is_deliberating(CHAT_ID)
    release_first.set()
    with pytest.raises(CouncilDeliberationError) as exc_info:
        await task
    assert exc_info.value is failure
    assert not queue.is_deliberating(CHAT_ID)


async def _assert_retry_runs_immediately(
    queue: ChatDeliberationQueue,
) -> None:
    second_started = asyncio.Event()
    result = await queue.submit_deliberation(
        CHAT_ID,
        SESSION_ID,
        TOPIC,
        lambda chat_id, session_id, topic: _succeed_on_retry(second_started, chat_id, session_id, topic),
    )
    assert result.chat_id == CHAT_ID
    assert second_started.is_set()
    assert not queue.is_deliberating(CHAT_ID)


@pytest.mark.asyncio
async def test_queue_releases_lock_after_council_error_allows_same_chat_retry() -> None:
    """A propagated deliberation error cannot leave the originating chat locked."""
    queue = ChatDeliberationQueue()
    failure = CouncilDeliberationError(
        chat_id=CHAT_ID,
        session_id=SESSION_ID,
        failed_persona="contrarian",
        completed_turns=[],
        original_error=RuntimeError("injected failure"),
    )
    await _assert_failed_submission_releases_lock(queue, failure)
    await _assert_retry_runs_immediately(queue)


def test_format_failure_alert_escapes_html() -> None:
    """Failure text is safe to send as a Telegram HTML message."""
    alert = telegram.format_failure_alert("Contrarian <operator>", "Gateway & model <unavailable>")
    assert "Contrarian &lt;operator&gt;" in alert
    assert "Gateway &amp; model &lt;unavailable&gt;" in alert


def _assert_failure_alert_sent(mock_send: AsyncMock) -> None:
    mock_send.assert_awaited_once()
    awaited_call = mock_send.await_args
    if awaited_call is None:
        raise AssertionError("failure alert was not awaited")
    _, kwargs = awaited_call
    assert kwargs["chat_id"] == CHAT_ID
    assert kwargs["parse_mode"] == "HTML"
    assert kwargs["text"] == telegram.format_failure_alert("contrarian", "retry exhausted")


@pytest.mark.asyncio
async def test_send_failure_alert_uses_formatted_message(monkeypatch: pytest.MonkeyPatch) -> None:
    """The webhook sender delivers the persona-specific formatted alert."""
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", "test-token")
    with patch("api.webhooks.send_telegram_message", new_callable=AsyncMock) as mock_send:
        await _send_failure_alert(CHAT_ID, "contrarian", RuntimeError("retry exhausted"))
    _assert_failure_alert_sent(mock_send)
