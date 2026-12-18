"""Persistent JSONL working memory and Markdown twin bridge."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError

SESSIONS_DIR: Final[Path] = Path("sessions")


class TurnTranscriptRecord(BaseModel):
    """One validated council persona turn persisted in the raw JSONL ledger."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    turn_id: str = Field(min_length=1)
    chat_id: int
    session_id: str = Field(min_length=1)
    persona: str = Field(min_length=1)
    round_num: int = Field(gt=0)
    timestamp: datetime
    content: str = Field(min_length=1)
    tokens_used: int = Field(ge=0)


type TurnHistory = list[TurnTranscriptRecord]
type SessionPaths = tuple[Path, Path]


def _validate_session_id(session_id: str) -> None:
    """Validate that the session identifier is non-empty and contains no traversal characters."""
    if not session_id or session_id.strip() != session_id:
        raise ValueError("session_id must be non-empty and have no surrounding whitespace")
    if "/" in session_id or "\\" in session_id:
        raise ValueError("session_id must not contain path separators")


def _session_stem(chat_id: int, session_id: str) -> str:
    """Build a session artifact stem without allowing path traversal."""
    _validate_session_id(session_id)
    return f"{chat_id}_{session_id}"


def get_session_paths(chat_id: int, session_id: str) -> SessionPaths:
    """Resolve the JSONL ledger and Markdown twin paths for one chat session."""
    _validate_session_id(session_id)
    chat_dir = SESSIONS_DIR / str(chat_id)
    new_jsonl = chat_dir / f"{session_id}.jsonl"
    new_md = chat_dir / f"{session_id}.md"
    legacy_stem = f"{chat_id}_{session_id}"
    legacy_jsonl = SESSIONS_DIR / f"{legacy_stem}.jsonl"
    legacy_md = SESSIONS_DIR / f"{legacy_stem}.md"
    if legacy_jsonl.is_file() and not new_jsonl.is_file():
        return legacy_jsonl, legacy_md
    return new_jsonl, new_md


_session_paths = get_session_paths


def _ensure_sessions_dir(target_dir: Path | None = None) -> None:
    """Create the configured session artifact directory when needed."""
    directory = target_dir or SESSIONS_DIR
    directory.mkdir(parents=True, exist_ok=True)


def _validate_record_scope(record: TurnTranscriptRecord, chat_id: int, session_id: str) -> None:
    """Reject records whose identity does not match the requested session."""
    if record.chat_id != chat_id or record.session_id != session_id:
        raise ValueError("record identity does not match chat_id and session_id")


def _atomic_write_text(target_path: Path, content: str) -> None:
    """Atomically write text via a sibling temporary file to guarantee file integrity."""
    _ensure_sessions_dir(target_path.parent)
    temp_path = target_path.with_name(f".{target_path.name}.tmp")
    try:
        temp_path.write_text(content, encoding="utf-8")
        temp_path.replace(target_path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise


def append_turn_record(chat_id: int, session_id: str, record: TurnTranscriptRecord) -> Path:
    """Append one raw turn and synchronously refresh its Markdown twin."""
    _validate_record_scope(record, chat_id, session_id)
    jsonl_path, _ = _session_paths(chat_id, session_id)
    _ensure_sessions_dir(jsonl_path.parent)
    with jsonl_path.open("a", encoding="utf-8") as handle:
        handle.write(record.model_dump_json() + "\n")
        handle.flush()
    render_md_twin(chat_id, session_id)
    return jsonl_path


def _parse_turn_line(line: str, line_number: int, path: Path) -> TurnTranscriptRecord:
    """Validate and parse a single turn line from a JSONL ledger."""
    if not line.strip():
        raise ValueError(f"blank line in {path} at line {line_number}")
    try:
        return TurnTranscriptRecord.model_validate_json(line)
    except ValidationError as exc:
        raise ValueError(f"invalid turn record in {path} at line {line_number}") from exc


def load_turn_history(chat_id: int, session_id: str) -> TurnHistory:
    """Load validated turns from a session JSONL ledger in append order."""
    jsonl_path, _ = _session_paths(chat_id, session_id)
    if not jsonl_path.is_file():
        return []

    records: TurnHistory = []
    with jsonl_path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            record = _parse_turn_line(line, line_number, jsonl_path)
            _validate_record_scope(record, chat_id, session_id)
            records.append(record)
    return records


def _render_turn(record: TurnTranscriptRecord) -> str:
    """Render one validated turn as a readable Markdown section."""
    timestamp = record.timestamp.isoformat()
    content = record.content.strip()
    return (
        f"## [{record.persona}] R{record.round_num}\n\n"
        f"- Turn ID: `{record.turn_id}`\n"
        f"- Timestamp: `{timestamp}`\n"
        f"- Tokens used: `{record.tokens_used}`\n\n"
        f"{content}\n"
    )


def _render_transcript(chat_id: int, session_id: str, records: TurnHistory) -> str:
    """Render a complete ordered transcript with session metadata."""
    lines = [
        "# Council Session Transcript",
        "",
        f"- Chat ID: `{chat_id}`",
        f"- Session ID: `{session_id}`",
        "",
    ]
    if not records:
        lines.append("_No turns recorded._")
        return "\n".join(lines) + "\n"

    for record in records:
        lines.append(_render_turn(record).rstrip("\n"))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# Bounded retention policy: max 50 turns or age-based (local constant).
# For policy-driven thresholds import get_context_budgets/get_token_policy.
MAX_SESSION_TURNS: Final[int] = 50
MAX_SESSION_AGE_DAYS: Final[int] = 30


def _is_within_age(record: TurnTranscriptRecord, now: datetime, max_age_days: int) -> bool:
    """Determine whether a turn record falls within the allowed retention window."""
    if record.timestamp.tzinfo is None:
        return False
    return (now - record.timestamp).days <= max_age_days


def _filter_by_age(records: TurnHistory, now: datetime, max_age_days: int) -> TurnHistory:
    """Filter records to those within the maximum age threshold."""
    return [r for r in records if _is_within_age(r, now, max_age_days)]


def _truncate_by_count(records: TurnHistory, max_turns: int) -> TurnHistory:
    return records[-max_turns:] if len(records) > max_turns else records


def prune_session_history(
    chat_id: int,
    session_id: str,
    max_turns: int = MAX_SESSION_TURNS,
    max_age_days: int = MAX_SESSION_AGE_DAYS,
) -> int:
    """Prune oldest turns exceeding count or age policy. Returns removed count."""
    records = load_turn_history(chat_id, session_id)
    if not records:
        return 0
    now = datetime.now(UTC)
    filtered = _filter_by_age(records, now, max_age_days)
    filtered = _truncate_by_count(filtered, max_turns)
    removed = len(records) - len(filtered)
    if removed == 0:
        return 0
    jsonl_path, _ = _session_paths(chat_id, session_id)
    payload = "".join(r.model_dump_json() + "\n" for r in filtered)
    _atomic_write_text(jsonl_path, payload)
    render_md_twin(chat_id, session_id)
    return removed


def render_md_twin(chat_id: int, session_id: str) -> str:
    """Render and persist the Markdown twin for a session's JSONL ledger."""
    _, md_path = _session_paths(chat_id, session_id)
    records = load_turn_history(chat_id, session_id)
    rendered = _render_transcript(chat_id, session_id, records)
    _atomic_write_text(md_path, rendered)
    return rendered


__all__ = [
    "MAX_SESSION_AGE_DAYS",
    "MAX_SESSION_TURNS",
    "SESSIONS_DIR",
    "SessionPaths",
    "TurnHistory",
    "TurnTranscriptRecord",
    "append_turn_record",
    "get_session_paths",
    "load_turn_history",
    "prune_session_history",
    "render_md_twin",
]
