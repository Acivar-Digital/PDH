"""Tests for the Council Deliberation Chamber web interface."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from starlette.testclient import TestClient

from council.memory import TurnTranscriptRecord, append_turn_record
from council.web import SessionDetailResponse, app


def _make_record(
    turn_id: str,
    chat_id: int,
    session_id: str,
    persona: str,
    round_num: int,
    content: str,
    tokens: int,
) -> TurnTranscriptRecord:
    """Construct a validated TurnTranscriptRecord fixture."""
    return TurnTranscriptRecord(
        turn_id=turn_id,
        chat_id=chat_id,
        session_id=session_id,
        persona=persona,
        round_num=round_num,
        timestamp=datetime.now(UTC),
        content=content,
        tokens_used=tokens,
    )


def _extract_sse_events(sse_text: str) -> list[str]:
    """Extract event names from raw SSE text."""
    prefix = "event: "
    return [line.removeprefix(prefix).strip() for line in sse_text.splitlines() if line.startswith(prefix)]


def _assert_sse_events(events: list[str]) -> None:
    """Assert sequential order of deliberation SSE events."""
    expected = [
        "council_phase",
        "turn_completed",
        "council_phase",
        "turn_completed",
        "council_phase",
        "turn_completed",
        "deliberation_complete",
    ]
    assert events == expected


def _assert_sse_content(stream_text: str) -> None:
    """Assert presence of persona outputs in the SSE stream."""
    assert "Proposal A" in stream_text
    assert "Rebuttal B" in stream_text
    assert "Consensus C" in stream_text


def _assert_session_metadata(
    data: SessionDetailResponse,
    expected_chat_id: int,
    expected_session_id: str,
) -> None:
    """Assert session metadata envelope fields."""
    assert data.session_id == expected_session_id
    assert data.chat_id == expected_chat_id
    assert len(data.turns) == 2


def _assert_session_turn_records(turns: list[TurnTranscriptRecord]) -> None:
    """Assert persisted turn records match expected personas."""
    assert turns[0].turn_id == "turn-c1"
    assert turns[0].persona == "creator"
    assert turns[1].turn_id == "turn-k1"
    assert turns[1].persona == "contrarian"


def _assert_markdown_twin(markdown_twin: str) -> None:
    """Assert markdown twin contains expected sections and content."""
    assert "# Council Session Transcript" in markdown_twin
    assert "## [creator]" in markdown_twin
    assert "Initial design" in markdown_twin
    assert "Risk analysis" in markdown_twin


def test_chamber_get_root() -> None:
    """Verify GET / serves chamber HTML UI without reasoningEffort leakage."""
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
    assert "Council Deliberation Chamber" in response.text
    assert "reasoningEffort" not in response.text


def test_chamber_get_health() -> None:
    """Verify GET /health returns service health descriptor."""
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "service": "council-deliberation-chamber",
    }


@pytest.mark.parametrize(
    "invalid_payload",
    [
        "{}",
        "invalid json body",
        '{"topic": ""}',
    ],
)
def test_chamber_deliberate_validation_failure(invalid_payload: str) -> None:
    """Verify POST /api/deliberate returns HTTP 400 on malformed payloads."""
    client = TestClient(app)
    response = client.post(
        "/api/deliberate",
        content=invalid_payload,
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 400
    assert "error" in response.json()


def test_chamber_deliberate_sse_stream() -> None:
    """Verify POST /api/deliberate streams sequential SSE deliberation events."""
    chat_id = 42
    session_id = "test-sse-session"
    creator_turn = _make_record("t1", chat_id, session_id, "creator", 1, "Proposal A", 10)
    contra_turn = _make_record("t2", chat_id, session_id, "contrarian", 1, "Rebuttal B", 12)
    synth_turn = _make_record("t3", chat_id, session_id, "synthesizer", 1, "Consensus C", 15)

    with (
        patch("council.streaming._run_creator_step", new_callable=AsyncMock) as mock_creator,
        patch("council.streaming._run_contrarian_step", new_callable=AsyncMock) as mock_contra,
        patch("council.streaming._run_synthesizer_step", new_callable=AsyncMock) as mock_synth,
    ):
        mock_creator.return_value = creator_turn
        mock_contra.return_value = contra_turn
        mock_synth.return_value = synth_turn

        client = TestClient(app)
        response = client.post(
            "/api/deliberate",
            json={
                "topic": "Synthesize a strategy",
                "chat_id": chat_id,
                "session_id": session_id,
                "round_num": 1,
            },
        )

    assert response.status_code == 200
    assert "text/event-stream" in response.headers.get("content-type", "")
    _assert_sse_events(_extract_sse_events(response.text))
    _assert_sse_content(response.text)


def test_chamber_get_session() -> None:
    """Verify GET /api/session/{session_id} returns turn records and markdown twin."""
    chat_id = 99
    session_id = "test-session-twin"
    creator_turn = _make_record("turn-c1", chat_id, session_id, "creator", 1, "Initial design", 20)
    contra_turn = _make_record("turn-k1", chat_id, session_id, "contrarian", 1, "Risk analysis", 25)

    append_turn_record(chat_id, session_id, creator_turn)
    append_turn_record(chat_id, session_id, contra_turn)

    client = TestClient(app)
    response = client.get(f"/api/session/{session_id}?chat_id={chat_id}")
    assert response.status_code == 200

    data = SessionDetailResponse.model_validate(response.json())
    _assert_session_metadata(data, chat_id, session_id)
    _assert_session_turn_records(data.turns)
    _assert_markdown_twin(data.markdown)
