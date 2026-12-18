"""Tests for per-chat council deliberation queueing."""

import asyncio

import pytest

from council.dag import DeliberationResult
from council.queue import ChatDeliberationQueue, get_chat_queue
from council.telemetry import DeliberationMetrics

CHAT_ID = 42
OTHER_CHAT_ID = 84
SESSION_ID = "queue-session"
TOPIC = "Queue behavior"


async def _result(chat_id: int) -> DeliberationResult:
    """Build a minimal valid deliberation result."""
    return DeliberationResult(
        chat_id=chat_id,
        session_id=SESSION_ID,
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


@pytest.mark.asyncio
async def test_same_chat_deliberations_execute_sequentially() -> None:
    """A second submission for a chat waits for the active deliberation."""
    queue = ChatDeliberationQueue()
    first_started = asyncio.Event()
    release_first = asyncio.Event()
    second_started = asyncio.Event()
    execution_order: list[str] = []

    async def first(chat_id: int, session_id: str, topic: str) -> DeliberationResult:
        execution_order.append("first")
        first_started.set()
        await release_first.wait()
        return await _result(chat_id)

    async def second(chat_id: int, session_id: str, topic: str) -> DeliberationResult:
        execution_order.append("second")
        second_started.set()
        return await _result(chat_id)

    first_task = asyncio.create_task(queue.submit_deliberation(CHAT_ID, SESSION_ID, TOPIC, first))
    await first_started.wait()

    second_task = asyncio.create_task(queue.submit_deliberation(CHAT_ID, SESSION_ID, TOPIC, second))
    await asyncio.sleep(0)

    assert queue.is_deliberating(CHAT_ID)
    assert not second_started.is_set()

    release_first.set()
    results = await asyncio.gather(first_task, second_task)

    assert [result.chat_id for result in results] == [CHAT_ID, CHAT_ID]
    assert execution_order == ["first", "second"]


@pytest.mark.asyncio
async def test_queued_submission_invokes_waiting_callback_immediately() -> None:
    """The waiting callback runs before the active chat deliberation completes."""
    queue = ChatDeliberationQueue()
    first_started = asyncio.Event()
    release_first = asyncio.Event()
    second_started = asyncio.Event()
    callback_started = asyncio.Event()

    async def first(chat_id: int, session_id: str, topic: str) -> DeliberationResult:
        first_started.set()
        await release_first.wait()
        return await _result(chat_id)

    async def second(chat_id: int, session_id: str, topic: str) -> DeliberationResult:
        second_started.set()
        return await _result(chat_id)

    async def on_queued(chat_id: int) -> None:
        callback_started.set()

    first_task = asyncio.create_task(queue.submit_deliberation(CHAT_ID, SESSION_ID, TOPIC, first))
    await first_started.wait()

    second_task = asyncio.create_task(
        queue.submit_deliberation(CHAT_ID, SESSION_ID, TOPIC, second, on_queued=on_queued)
    )
    await callback_started.wait()

    assert queue.is_deliberating(CHAT_ID)
    assert not second_started.is_set()

    release_first.set()
    results = await asyncio.gather(first_task, second_task)

    assert [result.chat_id for result in results] == [CHAT_ID, CHAT_ID]


@pytest.mark.asyncio
async def test_different_chats_deliberate_concurrently() -> None:
    """Independent chat locks allow deliberations to overlap."""
    queue = ChatDeliberationQueue()
    first_started = asyncio.Event()
    second_started = asyncio.Event()
    release_first = asyncio.Event()
    release_second = asyncio.Event()

    async def first(chat_id: int, session_id: str, topic: str) -> DeliberationResult:
        first_started.set()
        await release_first.wait()
        return await _result(chat_id)

    async def second(chat_id: int, session_id: str, topic: str) -> DeliberationResult:
        second_started.set()
        await release_second.wait()
        return await _result(chat_id)

    first_task = asyncio.create_task(queue.submit_deliberation(CHAT_ID, SESSION_ID, TOPIC, first))
    second_task = asyncio.create_task(queue.submit_deliberation(OTHER_CHAT_ID, SESSION_ID, TOPIC, second))
    await first_started.wait()
    await second_started.wait()

    assert queue.is_deliberating(CHAT_ID)
    assert queue.is_deliberating(OTHER_CHAT_ID)

    release_first.set()
    release_second.set()
    results = await asyncio.gather(first_task, second_task)

    assert [result.chat_id for result in results] == [CHAT_ID, OTHER_CHAT_ID]


@pytest.mark.asyncio
async def test_get_chat_queue_returns_singleton() -> None:
    """The module-level getter exposes one shared queue instance."""
    assert get_chat_queue() is get_chat_queue()
