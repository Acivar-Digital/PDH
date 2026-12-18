"""Tests for council.context token and budget helpers."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, ThinkingPart, UserPromptPart

from council.context import (
    estimate_tokens,
    filter_thinking_parts,
    truncate_history_to_budget,
)
from council.memory import TurnTranscriptRecord


def _make_turn(turn_id: str, content: str) -> TurnTranscriptRecord:
    """Build one valid transcript record with the given content."""
    return TurnTranscriptRecord(
        turn_id=turn_id,
        chat_id=1,
        session_id="sess-1",
        persona="creator",
        round_num=1,
        timestamp=datetime(2026, 9, 22, tzinfo=UTC),
        content=content,
        tokens_used=0,
    )


def test_estimate_tokens_uses_chars_div_four() -> None:
    assert estimate_tokens("a" * 40) == 10


def test_estimate_tokens_empty_input_is_zero() -> None:
    assert estimate_tokens("") == 0


def test_truncate_history_keeps_newest_within_budget() -> None:
    turns = [_make_turn(f"t{i}", "a" * 40) for i in range(3)]
    result = truncate_history_to_budget(turns, 20)
    assert [t.turn_id for t in result] == ["t1", "t2"]


def test_truncate_history_empty_input_returns_empty() -> None:
    assert truncate_history_to_budget([], 100) == []


def test_truncate_history_invalid_budget_raises() -> None:
    turns = [_make_turn("t0", "a" * 40)]
    with pytest.raises(Exception):
        truncate_history_to_budget(turns, 0)


def test_filter_thinking_parts_strips_when_excluded() -> None:
    responses = [
        ModelResponse(parts=[TextPart(content="hello"), ThinkingPart(content="reason")]),
    ]
    result = filter_thinking_parts(responses, include_reasoning=False)
    assert len(result) == 1
    assert len(result[0].parts) == 1
    assert isinstance(result[0].parts[0], TextPart)


def test_filter_thinking_parts_keeps_when_included() -> None:
    responses = [
        ModelResponse(parts=[TextPart(content="hello"), ThinkingPart(content="reason")]),
    ]
    result = filter_thinking_parts(responses, include_reasoning=True)
    assert len(result) == 1
    assert len(result[0].parts) == 2


def test_filter_thinking_parts_request_passthrough() -> None:
    requests = [ModelRequest(parts=[UserPromptPart(content="hello")])]
    result = filter_thinking_parts(requests, include_reasoning=False)
    assert len(result) == 1
    assert len(result[0].parts) == 1
    assert isinstance(result[0].parts[0], UserPromptPart)


def test_filter_thinking_parts_empty_input_returns_empty() -> None:
    assert filter_thinking_parts([], include_reasoning=False) == []
    assert filter_thinking_parts([], include_reasoning=True) == []
