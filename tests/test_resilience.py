"""Tests for the bounded asynchronous retry policy."""

import logging
from unittest.mock import AsyncMock

import pytest

from council.resilience import EmptyOutputError, run_with_fallback, run_with_nudge, run_with_retry

ATTEMPTS = 0


async def _succeed_on_second_attempt() -> str:
    """Fail once, then return a successful result."""
    global ATTEMPTS
    ATTEMPTS += 1
    if ATTEMPTS == 1:
        raise ConnectionError("transient LiteRouter drop")
    return "deliberation complete"


async def _always_fail() -> str:
    """Simulate an unrecovered transient agent-run failure."""
    raise ConnectionError("persistent LiteRouter drop")


@pytest.mark.asyncio
async def test_run_with_retry_succeeds_on_second_attempt(caplog: pytest.LogCaptureFixture) -> None:
    """A transient failure is retried and a successful second attempt is returned."""
    global ATTEMPTS
    ATTEMPTS = 0
    caplog.set_level(logging.WARNING, logger="council.resilience")

    result = await run_with_retry(_succeed_on_second_attempt)

    assert result == "deliberation complete"
    assert ATTEMPTS == 2
    assert "Retrying council.resilience.run_with_retry" in caplog.text
    assert "ConnectionError: transient LiteRouter drop" in caplog.text


@pytest.mark.asyncio
async def test_run_with_retry_raises_after_three_exhausted_attempts() -> None:
    """A persistent transient failure is raised after exactly three attempts."""
    operation = AsyncMock(side_effect=_always_fail)

    with pytest.raises(ConnectionError, match="persistent LiteRouter drop"):
        await run_with_retry(operation)

    assert operation.await_count == 3


@pytest.mark.asyncio
async def test_run_with_nudge_returns_primary_when_non_empty() -> None:
    """A non-blank primary result is returned without invoking the nudge."""
    nudged = AsyncMock(return_value="unused tightened answer")

    result = await run_with_nudge(AsyncMock(return_value="deliberation complete"), nudged)

    assert result == "deliberation complete"
    assert nudged.await_count == 0


@pytest.mark.asyncio
async def test_run_with_nudge_retries_once_on_blank_output() -> None:
    """A blank primary result triggers exactly one call to the nudged operation."""
    primary = AsyncMock(return_value="   ")
    nudged = AsyncMock(return_value="tightened answer")

    result = await run_with_nudge(primary, nudged)

    assert result == "tightened answer"
    assert primary.await_count == 1
    assert nudged.await_count == 1


@pytest.mark.asyncio
async def test_run_with_nudge_raises_when_nudged_output_blank() -> None:
    """Blank output from both attempts raises instead of returning a silent shell."""
    with pytest.raises(EmptyOutputError, match="blank output"):
        await run_with_nudge(AsyncMock(return_value=""), AsyncMock(return_value="  "))


@pytest.mark.asyncio
async def test_run_with_nudge_rides_through_transient_error() -> None:
    """Each nudge attempt still benefits from the transient-error retry policy."""
    primary = AsyncMock(side_effect=[ConnectionError("blip"), "   "])
    nudged = AsyncMock(return_value="recovered")

    result = await run_with_nudge(primary, nudged)

    assert result == "recovered"
    assert primary.await_count == 2
    assert nudged.await_count == 1


@pytest.mark.asyncio
async def test_run_with_fallback_returns_primary_on_success() -> None:
    """A healthy primary result never triggers the fallback."""
    fallback = AsyncMock(return_value="unused fallback")

    result = await run_with_fallback(AsyncMock(return_value="primary ok"), fallback)

    assert result == "primary ok"
    assert fallback.await_count == 0


@pytest.mark.asyncio
async def test_run_with_fallback_pivots_after_persistent_failure() -> None:
    """An exhausted primary retry budget pivots exactly once to the fallback."""
    primary = AsyncMock(side_effect=ConnectionError("persistent LiteRouter drop"))
    fallback = AsyncMock(return_value="fallback consensus")

    result = await run_with_fallback(primary, fallback)

    assert result == "fallback consensus"
    assert primary.await_count == 3
    assert fallback.await_count == 1


@pytest.mark.asyncio
async def test_run_with_fallback_raises_when_fallback_fails() -> None:
    """A failed fallback propagates loudly instead of masking the outage."""
    primary = AsyncMock(side_effect=ConnectionError("primary down"))
    fallback = AsyncMock(side_effect=RuntimeError("fallback down"))

    with pytest.raises(RuntimeError, match="fallback down"):
        await run_with_fallback(primary, fallback)

    assert primary.await_count == 3
    assert fallback.await_count == 1


@pytest.mark.asyncio
async def test_run_with_fallback_supports_non_string_outputs() -> None:
    """The fallback helper stays generic over non-string facades."""
    result = await run_with_fallback(
        AsyncMock(side_effect=ConnectionError("primary down")),
        AsyncMock(return_value=42),
    )

    assert result == 42
