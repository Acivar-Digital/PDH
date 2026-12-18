"""Unit tests for the Council JSONL and Markdown working-memory bridge."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from council import memory
from council.memory import TurnTranscriptRecord

CHAT_ID = 42
SESSION_ID = "session-1"
TIMESTAMP = datetime(2026, 9, 22, 12, 30, tzinfo=UTC)


def make_record(
    turn_id: str,
    persona: str,
    round_num: int,
    content: str,
    tokens_used: int,
) -> TurnTranscriptRecord:
    """Build a valid transcript record for persistence tests."""
    return TurnTranscriptRecord(
        turn_id=turn_id,
        chat_id=CHAT_ID,
        session_id=SESSION_ID,
        persona=persona,
        round_num=round_num,
        timestamp=TIMESTAMP,
        content=content,
        tokens_used=tokens_used,
    )


@pytest.fixture
def sessions_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect all session artifacts to an isolated temporary directory."""
    target = tmp_path / "sessions"
    monkeypatch.setattr(memory, "SESSIONS_DIR", target)
    return target


def test_turn_transcript_record_is_strict_and_validates_assignment() -> None:
    """The record rejects invalid assigned values under its strict configuration."""
    record = make_record("turn-1", "Creator", 1, "First proposal.", 123)

    with pytest.raises(ValidationError):
        record.persona = ""

    assert record.persona == "Creator"
    assert record.tokens_used == 123


def test_turn_transcript_record_rejects_invalid_values() -> None:
    """Required identity, positive round, non-negative tokens, and content are enforced."""
    with pytest.raises(ValidationError):
        make_record("turn-1", "Creator", 1, "First proposal.", -1)
    with pytest.raises(ValidationError):
        make_record("turn-1", "Creator", 0, "First proposal.", 123)
    with pytest.raises(ValidationError):
        make_record("turn-1", "Creator", 1, "", 123)
    with pytest.raises(ValidationError):
        make_record("", "Creator", 1, "First proposal.", 123)


def _assert_markdown_contains_expected_turn(markdown: str) -> None:
    """Assert that the Markdown twin contains the persisted turn metadata."""
    assert "# Council Session Transcript" in markdown
    assert "## [Creator] R1" in markdown
    assert "- Tokens used: `123`" in markdown
    assert "First proposal." in markdown


def _assert_jsonl_path(jsonl_path: Path, sessions_dir: Path) -> None:
    """Assert that append resolves to the expected raw ledger path."""
    assert jsonl_path == sessions_dir / "42" / "session-1.jsonl"


def test_append_creates_directory_jsonl_and_markdown_twin(sessions_dir: Path) -> None:
    """Appending creates the exact session artifacts and reloads the persisted record."""
    jsonl_path = memory.append_turn_record(
        CHAT_ID,
        SESSION_ID,
        make_record("turn-1", "Creator", 1, "First proposal.", 123),
    )
    md_path = sessions_dir / "42" / "session-1.md"

    _assert_jsonl_path(jsonl_path, sessions_dir)
    assert jsonl_path.is_file()
    assert md_path.is_file()
    records = memory.load_turn_history(CHAT_ID, SESSION_ID)
    assert len(records) == 1
    assert records[0].turn_id == "turn-1"


def test_append_renders_structured_markdown_twin(sessions_dir: Path) -> None:
    """The Markdown twin is clean, readable, and includes turn metadata."""
    memory.append_turn_record(
        CHAT_ID,
        SESSION_ID,
        make_record("turn-1", "Creator", 1, "First proposal.", 123),
    )

    _assert_markdown_contains_expected_turn((sessions_dir / "42" / "session-1.md").read_text(encoding="utf-8"))


def test_append_preserves_jsonl_and_markdown_chronology(sessions_dir: Path) -> None:
    """Multiple appends remain ordered in both persistence formats."""
    first = make_record("turn-1", "Creator", 1, "First proposal.", 123)
    second = make_record("turn-2", "Contrarian", 1, "Second perspective.", 88)

    memory.append_turn_record(CHAT_ID, SESSION_ID, first)
    memory.append_turn_record(CHAT_ID, SESSION_ID, second)
    jsonl_path = sessions_dir / "42" / "session-1.jsonl"
    persisted = [
        TurnTranscriptRecord.model_validate_json(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()
    ]

    assert [record.turn_id for record in persisted] == ["turn-1", "turn-2"]
    markdown = memory.render_md_twin(CHAT_ID, SESSION_ID)
    creator_index = markdown.index("## [Creator] R1")
    contrarian_index = markdown.index("## [Contrarian] R1")
    assert creator_index < contrarian_index
    assert memory.load_turn_history(CHAT_ID, SESSION_ID) == persisted


def test_load_returns_empty_when_ledger_missing(sessions_dir: Path) -> None:
    """A cold session has no turns but still returns the strict record list type."""
    assert memory.load_turn_history(CHAT_ID, SESSION_ID) == []


def test_load_rejects_blank_jsonl_line(sessions_dir: Path) -> None:
    """Blank records are corrupt ledger entries and fail loudly."""
    jsonl_path = sessions_dir / "42_session-1.jsonl"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path.write_text("\n", encoding="utf-8")

    with pytest.raises(ValueError, match="blank line"):
        memory.load_turn_history(CHAT_ID, SESSION_ID)


def test_load_rejects_malformed_jsonl_record(sessions_dir: Path) -> None:
    """Malformed JSONL is contextualized with its source line."""
    jsonl_path = sessions_dir / "42_session-1.jsonl"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path.write_text("not-json\n", encoding="utf-8")

    with pytest.raises(ValueError, match="invalid turn record"):
        memory.load_turn_history(CHAT_ID, SESSION_ID)


def test_load_rejects_record_from_wrong_session(sessions_dir: Path) -> None:
    """Reloaded records must belong to the requested chat session."""
    jsonl_path = sessions_dir / "42_session-1.jsonl"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    foreign = TurnTranscriptRecord(
        turn_id="turn-1",
        chat_id=CHAT_ID,
        session_id="other-session",
        persona="Creator",
        round_num=1,
        timestamp=TIMESTAMP,
        content="Foreign session.",
        tokens_used=123,
    )
    jsonl_path.write_text(foreign.model_dump_json() + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="identity does not match"):
        memory.load_turn_history(CHAT_ID, SESSION_ID)


def test_append_rejects_record_identity_mismatch_before_writing(sessions_dir: Path) -> None:
    """A scope mismatch cannot create a partially persisted twin."""
    foreign = TurnTranscriptRecord(
        turn_id="turn-1",
        chat_id=CHAT_ID,
        session_id="other-session",
        persona="Creator",
        round_num=1,
        timestamp=TIMESTAMP,
        content="Foreign session.",
        tokens_used=123,
    )

    with pytest.raises(ValueError, match="identity does not match"):
        memory.append_turn_record(CHAT_ID, SESSION_ID, foreign)

    assert not sessions_dir.exists()


def test_render_empty_session_creates_clean_markdown(sessions_dir: Path) -> None:
    """Rendering a cold session creates an explicit empty transcript."""
    rendered = memory.render_md_twin(CHAT_ID, SESSION_ID)

    assert rendered == (
        "# Council Session Transcript\n\n- Chat ID: `42`\n- Session ID: `session-1`\n\n_No turns recorded._\n"
    )
    assert (sessions_dir / "42" / "session-1.md").read_text(encoding="utf-8") == rendered


def test_render_rejects_path_separator_in_session_id(sessions_dir: Path) -> None:
    """Session identifiers cannot escape the sessions artifact directory."""
    with pytest.raises(ValueError, match="path separators"):
        memory.render_md_twin(CHAT_ID, "../session-1")

    assert not sessions_dir.exists()
