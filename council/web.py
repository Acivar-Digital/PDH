"""Web browser chat interface for Council Deliberation Chamber with SSE streaming and session persistence."""

from __future__ import annotations

import json
import os
import time
from abc import ABC
from collections.abc import MutableMapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Final
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, ValidationError
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from council.agents import PERSONA_BADGES
from council.memory import TurnTranscriptRecord, append_turn_record, load_turn_history, render_md_twin
from council.streaming import DeliberationRequest, stream_deliberation_events

type AsgiPacket = MutableMapping[str, object]

INDEX_HTML_PATH: Final[Path] = Path(__file__).resolve().parent / "static" / "index.html"


class WebChatMetadata(BaseModel):
    """Metadata extracted from incoming web chat request."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    session_id: str


class SessionDetailResponse(BaseModel):
    """Payload for session history and markdown twin details."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    session_id: str
    chat_id: int
    turns: list[TurnTranscriptRecord]
    markdown: str


def _parse_sse_payload(line: str) -> str:
    """Strip SSE prefix and return payload string."""
    if not line.startswith("data: "):
        return ""
    return line.removeprefix("data: ").strip()


def _delta_from_dict(data: dict[str, object]) -> str:
    """Extract delta from a parsed dictionary."""
    if data.get("type") == "text-delta":
        return str(data.get("delta", ""))
    return ""


def _extract_line_delta(line: str) -> str:
    """Extract text delta from a single SSE line if valid."""
    payload = _parse_sse_payload(line)
    if not payload.startswith("{"):
        return ""
    return _delta_from_dict(json.loads(payload))


def _accumulate_deltas(chunk_bytes: bytes, deltas: list[str]) -> None:
    """Parse SSE chunk and append any text deltas to the collection."""
    chunk = chunk_bytes.decode("utf-8", errors="ignore")
    for line in chunk.splitlines():
        delta = _extract_line_delta(line)
        if delta:
            deltas.append(delta)


def _is_integer_str(val: str) -> bool:
    """Check if string represents a valid signed or unsigned integer."""
    return bool(val and val.removeprefix("-").isdigit())


def _resolve_chat_id(headers: dict[bytes, bytes]) -> int:
    """Resolve integer chat ID from headers or environment fallback."""
    raw_header = headers.get(b"x-chat-id", b"").decode("utf-8").strip()
    if _is_integer_str(raw_header):
        return int(raw_header)
    fallback = os.getenv("COUNCIL_WEB_DEFAULT_CHAT_ID", "0").strip()
    return int(fallback) if _is_integer_str(fallback) else 0


def _clean_session_id(raw: str) -> str:
    """Clean session ID string to alphanumeric and safe characters."""
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.")
    cleaned = "".join(c for c in raw if c in allowed)
    return cleaned or f"web-{int(time.time())}"


def _session_id_from_body(body_bytes: bytes) -> str:
    """Attempt extracting session ID from chat request JSON body."""
    if not body_bytes:
        return f"web-{int(time.time())}"
    try:
        data = json.loads(body_bytes)
        raw_id = str(data.get("id") or data.get("session_id", ""))
    except json.JSONDecodeError as exc:
        raise ValueError("Malformed chat request body JSON") from exc
    if raw_id:
        return _clean_session_id(f"web-{raw_id}")
    return f"web-{int(time.time())}"


def _resolve_session_id(headers: dict[bytes, bytes], body_bytes: bytes) -> str:
    """Resolve session ID from headers or request payload."""
    raw_header = headers.get(b"x-session-id", b"").decode("utf-8").strip()
    if raw_header:
        return _clean_session_id(raw_header)
    return _session_id_from_body(body_bytes)


def _persist_web_turn(
    chat_id: int,
    session_id: str,
    persona: str,
    content: str,
) -> None:
    """Persist one completed web turn into JSONL and Markdown twin."""
    text = content.strip()
    if not text:
        return
    history = load_turn_history(chat_id, session_id)
    round_num = len(history) + 1
    badge = PERSONA_BADGES.get(persona, f"🏛️ [Council • {persona.capitalize()}]")
    badged_content = f"{badge} R{round_num}\n\n{text}"
    tokens_est = max(1, len(text.split()) * 4 // 3)
    record = TurnTranscriptRecord(
        turn_id=str(uuid4()),
        chat_id=chat_id,
        session_id=session_id,
        persona=persona,
        round_num=round_num,
        timestamp=datetime.now(UTC),
        content=badged_content,
        tokens_used=tokens_est,
    )
    append_turn_record(chat_id, session_id, record)


class WebTranscriptMiddleware(ABC):
    """ASGI middleware to capture and persist web chat turns into Council transcripts."""

    def __init__(self, app: ASGIApp, persona: str) -> None:
        self.app = app
        self.persona = persona

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        deltas: list[str] = []
        body_chunks: list[bytes] = []

        async def rec_receive() -> AsgiPacket:
            packet = await receive()
            if packet.get("type") == "http.request":
                chunk = packet.get("body", b"")
                if isinstance(chunk, bytes):
                    body_chunks.append(chunk)
            return packet

        async def rec_send(packet: AsgiPacket) -> None:
            if packet.get("type") == "http.response.body":
                body = packet.get("body", b"")
                if isinstance(body, bytes):
                    _accumulate_deltas(body, deltas)
            await send(packet)

        await self.app(scope, rec_receive, rec_send)
        if not deltas:
            return
        session_id = _resolve_session_id(headers, b"".join(body_chunks))
        chat_id = _resolve_chat_id(headers)
        _persist_web_turn(chat_id, session_id, self.persona, "".join(deltas))


def _resolve_session_chat_id(request: Request) -> int:
    """Extract chat_id from query params, headers, or environment default."""
    query_val = request.query_params.get("chat_id", "").strip()
    if _is_integer_str(query_val):
        return int(query_val)
    header_val = request.headers.get("x-chat-id", "").strip()
    if _is_integer_str(header_val):
        return int(header_val)
    fallback = os.getenv("COUNCIL_WEB_DEFAULT_CHAT_ID", "0").strip()
    return int(fallback) if _is_integer_str(fallback) else 0


async def handle_index(_request: Request) -> HTMLResponse:
    """Serve the Council Deliberation Chamber single-page HTML interface."""
    content = INDEX_HTML_PATH.read_text(encoding="utf-8")
    return HTMLResponse(content)


async def handle_health(_request: Request) -> JSONResponse:
    """Return service health status."""
    return JSONResponse({"status": "healthy", "service": "council-deliberation-chamber"})


async def handle_deliberate(request: Request) -> Response:
    """Process deliberation request and stream council events as SSE."""
    body = await request.body()
    try:
        req = DeliberationRequest.model_validate_json(body)
    except (ValidationError, ValueError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)

    session_id = req.resolve_session_id()
    event_stream = stream_deliberation_events(
        chat_id=req.chat_id,
        session_id=session_id,
        topic=req.topic,
        round_num=req.round_num,
    )
    return StreamingResponse(event_stream, media_type="text/event-stream")


async def handle_session(request: Request) -> Response:
    """Return JSON session history turns and rendered markdown twin."""
    session_id = request.path_params.get("session_id", "").strip()
    if not session_id:
        return JSONResponse({"error": "Missing session_id parameter"}, status_code=400)
    chat_id = _resolve_session_chat_id(request)
    try:
        turns = load_turn_history(chat_id, session_id)
        markdown = render_md_twin(chat_id, session_id)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)

    detail = SessionDetailResponse(
        session_id=session_id,
        chat_id=chat_id,
        turns=turns,
        markdown=markdown,
    )
    return JSONResponse(detail.model_dump(mode="json"))


def create_council_web_app(persona_name: str | None = None) -> Starlette:
    """Create Starlette app for the Council Deliberation Chamber."""
    target_persona = persona_name or os.getenv("COUNCIL_WEB_PERSONA", "synthesizer")
    routes = [
        Route("/", endpoint=handle_index, methods=["GET"]),
        Route("/health", endpoint=handle_health, methods=["GET"]),
        Route("/api/deliberate", endpoint=handle_deliberate, methods=["POST"]),
        Route("/api/session/{session_id}", endpoint=handle_session, methods=["GET"]),
    ]
    middleware = [Middleware(WebTranscriptMiddleware, persona=target_persona)]
    return Starlette(routes=routes, middleware=middleware)


app: Starlette = create_council_web_app()

__all__ = [
    "SessionDetailResponse",
    "WebChatMetadata",
    "WebTranscriptMiddleware",
    "app",
    "create_council_web_app",
    "handle_deliberate",
    "handle_health",
    "handle_index",
    "handle_session",
]
