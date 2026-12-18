"""Tests for Council persona-turn telemetry."""

from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from logfire.testing import CaptureLogfire
from pydantic_ai import AgentRunResult, RunUsage

from council.telemetry import trace_persona_turn


def _make_result(usage: RunUsage) -> MagicMock:
    """Build a typed-at-runtime Pydantic AI result double."""
    result = MagicMock(spec=AgentRunResult[str])
    result.output = "consensus"
    result.usage = usage
    return result


def _turn_span_attributes(capfire: CaptureLogfire) -> dict[str, object]:
    """Return attributes from the custom persona-turn span."""
    exported_spans = capfire.exporter.exported_spans_as_dict(fixed_line_number=None)
    turn_spans = [span for span in exported_spans if span["name"] == "council.persona_turn"]
    if len(turn_spans) != 1:
        raise AssertionError(f"Expected one persona-turn span, got {len(turn_spans)}")
    attributes = turn_spans[0]["attributes"]
    if attributes is None:
        raise AssertionError("Persona-turn span has no attributes")
    return cast(dict[str, object], attributes)


def _assert_turn_attributes(attributes: dict[str, object]) -> None:
    """Assert all required turn identity, token, prompt, and latency fields."""
    expected_attributes: dict[str, object] = {
        "persona": "synthesizer",
        "round_num": 3,
        "prompt_length": 512,
        "tokens_consumed.total_tokens": 48,
        "tokens_consumed.request_tokens": 37,
        "tokens_consumed.response_tokens": 11,
        "latency_ms": 250.0,
    }
    for name, expected_value in expected_attributes.items():
        assert attributes.get(name) == expected_value


async def test_trace_persona_turn_records_persona_round_tokens_and_latency(
    capfire: CaptureLogfire,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A completed persona turn emits its identity, usage, prompt size, and latency."""
    usage = RunUsage(requests=1, input_tokens=37, output_tokens=11)
    result = _make_result(usage)
    operation = AsyncMock(return_value=result)
    perf_counter_values = iter((100.0, 100.25))
    monkeypatch.setattr("council.telemetry.perf_counter", lambda: next(perf_counter_values))

    traced_result = await trace_persona_turn("synthesizer", 3, 512, operation)

    assert traced_result is result
    operation.assert_awaited_once()
    _assert_turn_attributes(_turn_span_attributes(capfire))


__all__ = ["test_trace_persona_turn_records_persona_round_tokens_and_latency"]
