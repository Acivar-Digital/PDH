"""Server-Sent Events (SSE) streaming runner and models for the Council Chamber."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncGenerator
from typing import Self
from uuid import uuid4

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from council.dag import (
    CouncilDeliberationError,
    _run_contrarian_step,
    _run_creator_step,
    _run_synthesizer_step,
)
from council.memory import (
    TurnTranscriptRecord,
    append_turn_record,
    get_session_paths,
)

logger = logging.getLogger(__name__)

type SseEventData = BaseModel | dict[str, object] | str


class DeliberationRequest(BaseModel):
    """Payload for initiating a Council deliberation round."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    topic: str = Field(min_length=1)
    chat_id: int = Field(default=0)
    session_id: str | None = Field(default=None)
    round_num: int = Field(default=1, gt=0, validation_alias=AliasChoices("round_num", "round"))

    @property
    def round(self) -> int:
        """Return round sequence number."""
        return self.round_num

    def resolve_session_id(self) -> str:
        """Return explicit session_id or generate a unique identifier."""
        clean = (self.session_id or "").strip()
        if clean:
            return clean
        return f"web-{uuid4().hex[:12]}"


class CouncilPhasePayload(BaseModel):
    """Payload emitted when the deliberation transitions to a new council persona."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    persona: str = Field(min_length=1)
    round: int = Field(default=1, gt=0, validation_alias=AliasChoices("round", "round_num"))
    status: str = Field(default="started")
    phase: str = Field(default="started")

    @property
    def round_num(self) -> int:
        """Return round sequence number."""
        return self.round


class TokenDeltaPayload(BaseModel):
    """Payload emitted for streamed token fragments."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    persona: str = Field(min_length=1)
    delta: str
    round_num: int = Field(default=1, gt=0, validation_alias=AliasChoices("round_num", "round"))

    @property
    def round(self) -> int:
        """Return round sequence number."""
        return self.round_num


class TurnCompletePayload(BaseModel):
    """Payload emitted when an individual council persona turn completes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    persona: str = Field(min_length=1)
    round_num: int = Field(default=1, gt=0, validation_alias=AliasChoices("round_num", "round"))
    content: str = Field(min_length=1)
    turn_id: str = Field(min_length=1)
    tokens_used: int = Field(default=0, ge=0)

    @property
    def round(self) -> int:
        """Return round sequence number."""
        return self.round_num

    @classmethod
    def from_record(cls, record: TurnTranscriptRecord) -> Self:
        """Create payload from persisted turn record."""
        return cls(
            persona=record.persona,
            round_num=record.round_num,
            content=record.content,
            turn_id=record.turn_id,
            tokens_used=record.tokens_used,
        )


class DeliberationCompletePayload(BaseModel):
    """Payload emitted when the council deliberation sequence completes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    session_id: str = Field(min_length=1)
    transcript_path: str = Field(min_length=1)
    consensus_text: str = Field(default="")
    turns_count: int = Field(default=3, ge=0)
    chat_id: int = Field(default=0)


def _serialize_sse_data(data: SseEventData) -> str:
    """Serialize event data into a string payload."""
    if isinstance(data, BaseModel):
        return data.model_dump_json()
    if isinstance(data, dict):
        return json.dumps(data)
    return data


def format_sse_event(event: str, data: BaseModel | dict[str, object] | str) -> str:
    """Format an SSE event packet with event name and data lines."""
    payload = _serialize_sse_data(data)
    lines = payload.splitlines()
    if not lines:
        return f"event: {event}\ndata: \n\n"
    data_block = "\n".join(f"data: {line}" for line in lines)
    return f"event: {event}\n{data_block}\n\n"


def _normalize_topic(topic: str) -> str:
    """Return a non-empty deliberation topic."""
    normalized = topic.strip()
    if not normalized:
        raise ValueError("Topic cannot be empty for council deliberation")
    return normalized


def _validate_round(round_num: int) -> None:
    """Reject non-positive deliberation round numbers."""
    if round_num <= 0:
        raise ValueError("round_num must be greater than zero")


def _validate_inputs(topic: str, round_num: int, chat_id: int, session_id: str) -> str:
    """Validate deliberation request inputs before launching agents."""
    get_session_paths(chat_id, session_id)
    _validate_round(round_num)
    return _normalize_topic(topic)


def _build_error_payload(exc: Exception, session_id: str) -> dict[str, object]:
    """Construct structured error details for SSE packet."""
    if isinstance(exc, CouncilDeliberationError):
        return {
            "error": str(exc),
            "session_id": session_id,
            "failed_persona": exc.failed_persona,
        }
    return {"error": str(exc), "session_id": session_id}


def _build_complete_event(
    chat_id: int,
    session_id: str,
    consensus_text: str,
    turns_count: int,
) -> str:
    """Build the final deliberation_complete SSE event."""
    _, md_path = get_session_paths(chat_id, session_id)
    payload = DeliberationCompletePayload(
        session_id=session_id,
        transcript_path=str(md_path),
        consensus_text=consensus_text,
        turns_count=turns_count,
        chat_id=chat_id,
    )
    return format_sse_event("deliberation_complete", payload)


async def _stream_deliberation_pipeline(
    chat_id: int,
    session_id: str,
    topic: str,
    round_num: int,
) -> AsyncGenerator[str, None]:
    """Emit phase, run step, and emit completion packets for all three personas."""
    yield format_sse_event(
        "council_phase",
        CouncilPhasePayload(persona="creator", round=round_num, status="started"),
    )
    creator = await _run_creator_step(chat_id, session_id, topic, round_num)
    yield format_sse_event("turn_completed", TurnCompletePayload.from_record(creator))

    yield format_sse_event(
        "council_phase",
        CouncilPhasePayload(persona="contrarian", round=round_num, status="started"),
    )
    contrarian = await _run_contrarian_step(chat_id, session_id, creator.content, round_num)
    yield format_sse_event("turn_completed", TurnCompletePayload.from_record(contrarian))

    yield format_sse_event(
        "council_phase",
        CouncilPhasePayload(persona="synthesizer", round=round_num, status="started"),
    )
    synthesizer = await _run_synthesizer_step(chat_id, session_id, creator.content, contrarian.content, round_num)
    yield format_sse_event("turn_completed", TurnCompletePayload.from_record(synthesizer))

    yield _build_complete_event(chat_id, session_id, synthesizer.content, 3)


async def stream_deliberation_events(
    chat_id: int,
    session_id: str,
    topic: str,
    round_num: int = 1,
) -> AsyncGenerator[str, None]:
    """Execute sequential Creator -> Contrarian -> Synthesizer deliberation and stream SSE events."""
    try:
        clean_topic = _validate_inputs(topic, round_num, chat_id, session_id)
        async for packet in _stream_deliberation_pipeline(chat_id, session_id, clean_topic, round_num):
            yield packet
    except Exception as exc:
        logger.error(
            "Deliberation streaming failed for chat %d session %s: %s",
            chat_id,
            session_id,
            exc,
        )
        yield format_sse_event("error", _build_error_payload(exc, session_id))


__all__ = [
    "CouncilPhasePayload",
    "DeliberationCompletePayload",
    "DeliberationRequest",
    "TokenDeltaPayload",
    "TurnCompletePayload",
    "append_turn_record",
    "format_sse_event",
    "get_session_paths",
    "stream_deliberation_events",
]
