"""Logfire turn-level telemetry for Council persona executions."""

from collections.abc import Awaitable, Callable
from time import perf_counter

import logfire
from logfire import LogfireSpan
from pydantic import BaseModel, ConfigDict, Field
from pydantic_ai import AgentRunResult, RunUsage

from core.controls import get_token_policy
from council.memory import TurnTranscriptRecord


def _prompt_cost_per_million_usd() -> float:
    """Return the live prompt cost rate from the central token policy."""
    return get_token_policy().prompt_rate_per_m


def _estimate_cost_usd(total_tokens: int) -> float:
    """Estimate inference cost for a token total using the live policy rate."""
    return total_tokens * _prompt_cost_per_million_usd() / 1_000_000.0


def _aggregate_persona_tokens(turns: list[TurnTranscriptRecord]) -> dict[str, int]:
    """Sum token usage per persona across persisted transcript turns."""
    persona_tokens: dict[str, int] = {}
    for turn in turns:
        persona_tokens[turn.persona] = persona_tokens.get(turn.persona, 0) + turn.tokens_used
    return persona_tokens


class DeliberationMetrics(BaseModel):
    """Aggregate token and estimated-cost metrics for one deliberation."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True, frozen=True)

    total_tokens: int = Field(ge=0)
    request_tokens: int = Field(ge=0)
    response_tokens: int = Field(ge=0)
    estimated_cost_usd: float = Field(ge=0.0)
    persona_tokens: dict[str, int]


def calculate_deliberation_metrics(turns: list[TurnTranscriptRecord]) -> DeliberationMetrics:
    """Aggregate persisted token usage and estimate inference cost."""
    persona_tokens = _aggregate_persona_tokens(turns)
    total_tokens = sum(turn.tokens_used for turn in turns)
    return DeliberationMetrics(
        total_tokens=total_tokens,
        request_tokens=total_tokens,
        response_tokens=0,
        estimated_cost_usd=_estimate_cost_usd(total_tokens),
        persona_tokens=persona_tokens,
    )


def log_deliberation_summary(
    chat_id: int,
    session_id: str,
    metrics: DeliberationMetrics,
) -> None:
    """Emit one structured summary event for a completed deliberation."""
    logfire.info(
        "council.deliberation.summary",
        chat_id=chat_id,
        session_id=session_id,
        total_tokens=metrics.total_tokens,
        request_tokens=metrics.request_tokens,
        response_tokens=metrics.response_tokens,
        estimated_cost_usd=metrics.estimated_cost_usd,
        persona_tokens=metrics.persona_tokens,
    )


def _record_usage(span: LogfireSpan, usage: RunUsage) -> None:
    """Attach prompt, completion, and total token counts to a turn span."""
    span.set_attribute("tokens_consumed.total_tokens", usage.total_tokens)
    span.set_attribute("tokens_consumed.request_tokens", usage.input_tokens)
    span.set_attribute("tokens_consumed.response_tokens", usage.output_tokens)


async def trace_persona_turn[T](
    persona: str,
    round_num: int,
    prompt_length: int,
    operation: Callable[[], Awaitable[AgentRunResult[T]]],
) -> AgentRunResult[T]:
    """Execute one persona operation and attach token and latency metrics."""
    started_at = perf_counter()
    with logfire.span(
        "Council persona turn {persona} round {round_num}",
        _span_name="council.persona_turn",
        persona=persona,
        round_num=round_num,
        prompt_length=prompt_length,
    ) as span:
        try:
            result = await operation()
            _record_usage(span, result.usage)
        finally:
            latency_ms = (perf_counter() - started_at) * 1000.0
            span.set_attribute("latency_ms", latency_ms)
    return result


__all__ = [
    "DeliberationMetrics",
    "calculate_deliberation_metrics",
    "log_deliberation_summary",
    "trace_persona_turn",
]
