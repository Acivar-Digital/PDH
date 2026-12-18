"""Tests for deliberation-level token and cost attribution."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from council.memory import TurnTranscriptRecord
from council.telemetry import (
    DeliberationMetrics,
    calculate_deliberation_metrics,
    log_deliberation_summary,
)

CHAT_ID = 42
SESSION_ID = "metrics-session"
TIMESTAMP = datetime(2026, 9, 22, 12, 30, tzinfo=UTC)


def _turn(persona: str, tokens_used: int) -> TurnTranscriptRecord:
    """Build one validated transcript record for metrics aggregation."""
    return TurnTranscriptRecord(
        turn_id=f"{persona}-turn",
        chat_id=CHAT_ID,
        session_id=SESSION_ID,
        persona=persona,
        round_num=1,
        timestamp=TIMESTAMP,
        content=f"{persona} output",
        tokens_used=tokens_used,
    )


def test_calculate_deliberation_metrics_aggregates_tokens_cost_and_personas() -> None:
    """A completed deliberation reports totals and per-persona token attribution."""
    turns = [
        _turn("creator", 11),
        _turn("contrarian", 17),
        _turn("synthesizer", 23),
    ]

    metrics = calculate_deliberation_metrics(turns)

    assert metrics.model_dump() == {
        "total_tokens": 51,
        "request_tokens": 51,
        "response_tokens": 0,
        "estimated_cost_usd": 0.0000255,
        "persona_tokens": {
            "creator": 11,
            "contrarian": 17,
            "synthesizer": 23,
        },
    }


def test_calculate_deliberation_metrics_combines_repeated_personas() -> None:
    """Multiple turns by one persona are combined in the attribution map."""
    turns = [_turn("creator", 7), _turn("creator", 9), _turn("synthesizer", 5)]

    metrics = calculate_deliberation_metrics(turns)

    expected = (21, 21, 0, 0.0000105, {"creator": 16, "synthesizer": 5})
    actual = (
        metrics.total_tokens,
        metrics.request_tokens,
        metrics.response_tokens,
        metrics.estimated_cost_usd,
        metrics.persona_tokens,
    )
    assert actual == expected


def test_calculate_deliberation_metrics_supports_an_empty_deliberation() -> None:
    """A deliberation with no persisted turns has zero aggregate usage."""
    metrics = calculate_deliberation_metrics([])

    assert metrics.model_dump() == {
        "total_tokens": 0,
        "request_tokens": 0,
        "response_tokens": 0,
        "estimated_cost_usd": 0.0,
        "persona_tokens": {},
    }


def test_deliberation_metrics_is_strict_and_validates_assignment() -> None:
    """Metrics reject unknown fields and validate direct field assignment."""
    metrics = DeliberationMetrics(
        total_tokens=10,
        request_tokens=7,
        response_tokens=3,
        estimated_cost_usd=0.000005,
        persona_tokens={"creator": 10},
    )

    invalid_data: dict[str, object] = {
        "total_tokens": 10,
        "request_tokens": 7,
        "response_tokens": 3,
        "estimated_cost_usd": 0.000005,
        "persona_tokens": {"creator": 10},
    }
    invalid_data["unknown_field"] = 1
    with pytest.raises(ValidationError):
        DeliberationMetrics.model_validate(invalid_data)

    with pytest.raises(ValidationError):
        metrics.total_tokens = -1

    assert metrics.total_tokens == 10


def test_log_deliberation_summary_emits_session_scoped_attributes() -> None:
    """The summary event carries query identity, totals, cost, and persona attribution."""
    from unittest.mock import MagicMock, patch

    metrics = DeliberationMetrics(
        total_tokens=20,
        request_tokens=14,
        response_tokens=6,
        estimated_cost_usd=0.00001,
        persona_tokens={"creator": 8, "contrarian": 6, "synthesizer": 6},
    )

    mock_func = MagicMock()
    with patch("council.telemetry.logfire.info", mock_func):
        log_deliberation_summary(CHAT_ID, SESSION_ID, metrics)
        assert mock_func.call_args is not None
        call_args = mock_func.call_args
        assert call_args[0][0] == "council.deliberation.summary"
        assert call_args.kwargs == {
            "chat_id": CHAT_ID,
            "session_id": SESSION_ID,
            "total_tokens": 20,
            "request_tokens": 14,
            "response_tokens": 6,
            "estimated_cost_usd": 0.00001,
            "persona_tokens": {"creator": 8, "contrarian": 6, "synthesizer": 6},
        }


__all__ = [
    "test_calculate_deliberation_metrics_aggregates_tokens_cost_and_personas",
    "test_calculate_deliberation_metrics_combines_repeated_personas",
    "test_calculate_deliberation_metrics_supports_an_empty_deliberation",
    "test_deliberation_metrics_is_strict_and_validates_assignment",
    "test_log_deliberation_summary_emits_session_scoped_attributes",
]
