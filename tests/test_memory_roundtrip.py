"""Memory roundtrip and transformer consistency test suite (ptc-zal.3)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic_ai.messages import ModelRequest, UserPromptPart

from council import memory
from council.dag import _build_prior_memory_history
from council.memory import (
    TurnTranscriptRecord,
    append_turn_record,
    load_turn_history,
    render_md_twin,
)

CHAT_ID = 7
SESSION_ID = "ptc-zal-session"
TIMESTAMP = datetime(2026, 9, 22, 14, 0, 0, tzinfo=UTC)


def _record(
    turn_id: str,
    persona: str,
    round_num: int,
    content: str,
    tokens: int = 42,
) -> TurnTranscriptRecord:
    return TurnTranscriptRecord(
        turn_id=turn_id,
        chat_id=CHAT_ID,
        session_id=SESSION_ID,
        persona=persona,
        round_num=round_num,
        timestamp=TIMESTAMP,
        content=content,
        tokens_used=tokens,
    )


@pytest.fixture
def isolated_sessions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "sessions"
    monkeypatch.setattr(memory, "SESSIONS_DIR", target)
    return target


def test_jsonl_serialization_identity(isolated_sessions: Path) -> None:
    """Serialize TurnTranscriptRecord to JSONL, reload, verify 100% field identity."""
    original = _record("turn-1", "creator", 1, "Initial proposal.", 99)
    append_turn_record(CHAT_ID, SESSION_ID, original)

    reloaded = load_turn_history(CHAT_ID, SESSION_ID)
    assert len(reloaded) == 1
    fields = [
        ("turn_id", original.turn_id, reloaded[0].turn_id),
        ("chat_id", original.chat_id, reloaded[0].chat_id),
        ("session_id", original.session_id, reloaded[0].session_id),
        ("persona", original.persona, reloaded[0].persona),
        ("round_num", original.round_num, reloaded[0].round_num),
        ("timestamp", original.timestamp, reloaded[0].timestamp),
        ("content", original.content, reloaded[0].content),
        ("tokens_used", original.tokens_used, reloaded[0].tokens_used),
    ]
    for name, expected, actual in fields:
        assert actual == expected, f"Field {name} mismatch"


def test_markdown_twin_deterministic_and_structured(isolated_sessions: Path) -> None:
    """render_md_twin produces deterministic Markdown sections matching turns."""
    r1 = _record("turn-a", "creator", 1, "First proposal.")
    r2 = _record("turn-b", "contrarian", 1, "Challenge.")
    append_turn_record(CHAT_ID, SESSION_ID, r1)
    append_turn_record(CHAT_ID, SESSION_ID, r2)

    md = render_md_twin(CHAT_ID, SESSION_ID)
    checks = [
        md.startswith("# Council Session Transcript"),
        ("- Chat ID: `" + str(CHAT_ID) + "`") in md,
        ("- Session ID: `" + SESSION_ID + "`") in md,
        "## [creator] R1" in md,
        "## [contrarian] R1" in md,
        "- Turn ID: `turn-a`" in md,
        "First proposal." in md,
        "Challenge." in md,
    ]
    for ok in checks:
        assert ok


def _extract_content_text(result: list[ModelRequest]) -> str:
    part = result[0].parts[0]
    assert isinstance(part, UserPromptPart)
    raw = part.content
    return raw if isinstance(raw, str) else str(raw)


def test_reinjection_into_model_request(isolated_sessions: Path) -> None:
    """_build_prior_memory_history transforms MD twin into ModelRequest with exact contents."""
    r = _record("turn-inject", "creator", 1, "Reinjection test.")
    append_turn_record(CHAT_ID, SESSION_ID, r)

    result = _build_prior_memory_history(CHAT_ID, SESSION_ID)
    assertions: list[bool] = [
        len(result) == 1,
        isinstance(result[0], ModelRequest),
        len(result[0].parts) == 1,
        isinstance(result[0].parts[0], UserPromptPart),
    ]
    for ok in assertions:
        assert ok
    content_text = _extract_content_text(result)
    content_assertions = [
        "=== PRIOR COUNCIL WORKING MEMORY ===" in content_text,
        "Reinjection test." in content_text,
        "# Council Session Transcript" in content_text,
    ]
    for ok in content_assertions:
        assert ok


def _assert_ids(history: list[TurnTranscriptRecord]) -> bool:
    return [h.turn_id for h in history] == ["t1", "t2", "t3", "t4"]


def _assert_continuity(md: str) -> list[bool]:
    return [
        md.count("## [creator]") == 2,
        md.count("## [contrarian]") == 1,
        md.count("## [synthesizer]") == 1,
        md.find("## [creator] R1") < md.find("## [creator] R2"),
    ]


def test_multi_round_continuity(isolated_sessions: Path) -> None:
    """Multi-round deliberation accumulates turns chronologically in JSONL and MD twin."""
    turns = [
        _record("t1", "creator", 1, "Creator R1."),
        _record("t2", "contrarian", 1, "Contrarian R1."),
        _record("t3", "synthesizer", 1, "Synthesizer R1."),
        _record("t4", "creator", 2, "Creator R2."),
    ]
    for t in turns:
        append_turn_record(CHAT_ID, SESSION_ID, t)

    history = load_turn_history(CHAT_ID, SESSION_ID)
    assert _assert_ids(history)

    md = render_md_twin(CHAT_ID, SESSION_ID)
    for ok in _assert_continuity(md):
        assert ok


def test_special_characters_unicode_nested_markdown(isolated_sessions: Path) -> None:
    """Emojis, code blocks, Chinese characters, and HTML tags preserved exactly."""
    content = (
        "🐍 Python code:\n"
        "```python\nprint('hello')\n```\n"
        "中文字符保持完整。\n"
        "<html>tags preserved</html>\n"
        "🎉 Emoji party!"
    )
    r = _record("turn-unicode", "creator", 3, content, 123)
    append_turn_record(CHAT_ID, SESSION_ID, r)

    md = render_md_twin(CHAT_ID, SESSION_ID)
    md_checks = [
        "🐍" in md,
        "```python" in md,
        "中文字符保持完整。" in md,
        "<html>tags preserved</html>" in md,
    ]
    for ok in md_checks:
        assert ok

    reloaded = load_turn_history(CHAT_ID, SESSION_ID)[0]
    assert reloaded.content == content


def test_empty_and_nonexistent_session(isolated_sessions: Path) -> None:
    """Empty/non-existent session produces clean empty transcript; reinjection is non-empty."""
    md_empty = render_md_twin(CHAT_ID, SESSION_ID)
    assert "_No turns recorded._" in md_empty

    result = _build_prior_memory_history(CHAT_ID, SESSION_ID)
    result_checks = [
        len(result) == 1,
        isinstance(result[0], ModelRequest),
        len(result[0].parts) == 1,
    ]
    for ok in result_checks:
        assert ok
    history_empty = load_turn_history(CHAT_ID, SESSION_ID)
    assert history_empty == []
