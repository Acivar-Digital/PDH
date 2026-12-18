"""Transient-error retry policy for asynchronous council agent calls."""

import logging
from collections.abc import Awaitable, Callable

import httpx
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential
from tenacity.before_sleep import before_sleep_log

logger = logging.getLogger(__name__)


def _is_retryable_exception(exc: BaseException) -> bool:
    """Return whether an agent-run failure is transient."""
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500
    return isinstance(exc, (httpx.RequestError, TimeoutError, ConnectionError))


@retry(
    retry=retry_if_exception(_is_retryable_exception),
    # Keep tenacity 3x semantics; timeout aligned with TokenPolicy (120s) where sanity checks apply.
    # Policy timeout is used in consumer call sites (core/telegram.py), not duplicated in decorator.
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.1, min=0.05, max=1.0),
    reraise=True,
    before_sleep=before_sleep_log(logger, logging.WARNING),
)
async def run_with_retry[T](func: Callable[[], Awaitable[T]]) -> T:
    """Run an asynchronous operation with bounded exponential-backoff retries."""
    return await func()


class EmptyOutputError(ValueError):
    """Raised when an operation yields blank output even after a nudged retry."""


def _is_blank(text: str) -> bool:
    """Return whether an agent output carries no usable content."""
    return not text.strip()


async def run_with_nudge(
    primary: Callable[[], Awaitable[str]],
    nudged: Callable[[], Awaitable[str]],
) -> str:
    """Run primary; on blank output retry exactly once via the nudged operation."""
    first = await run_with_retry(primary)
    if not _is_blank(first):
        return first
    logger.warning("Blank agent output; retrying once with tightened instruction")
    second = await run_with_retry(nudged)
    if _is_blank(second):
        raise EmptyOutputError("Agent produced blank output even after nudged retry")
    return second


async def run_with_fallback[T](
    primary: Callable[[], Awaitable[T]],
    fallback: Callable[[], Awaitable[T]],
) -> T:
    """Run primary with retries; pivot to fallback only on persistent failure."""
    try:
        return await run_with_retry(primary)
    except Exception:
        logger.warning("Primary operation exhausted retries; pivoting to fallback")
        return await fallback()


__all__ = ["EmptyOutputError", "run_with_fallback", "run_with_nudge", "run_with_retry"]
