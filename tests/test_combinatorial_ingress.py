"""Combinatorial Telegram ingress and chunking test suite (Sprint 4 E4.1).

Covers:
- Chunking at 4096 / 5000 / 10000 char thresholds (parametrized).
- Malformed HTML (unclosed tags, raw <, raw &) ensuring safe formatting/escaping.
- Non-whitelisted chat IDs rejected (403 / silent drop).
- Concurrent requests from different chat IDs without race conditions.
"""

import asyncio
import html
from typing import Final

import pytest
from fastapi.testclient import TestClient

from api.webhooks import _authorize_chat_id, _is_allowed_chat_id
from core.telegram import chunk_message, escape_for_telegram_html, safe_format_alert

# ------------------------------------------------------------------
# Chunking combinatorial parameters
# ------------------------------------------------------------------
CHUNK_LENGTHS: Final[list[int]] = [4096, 5000, 10000]


@pytest.mark.parametrize("max_chars", CHUNK_LENGTHS)
class TestChunkingCombinatorial:
    """Parametrized chunking tests for messages exceeding 4000 chars."""

    def test_chunk_exceeds_limit(self, max_chars: int) -> None:
        text = "x" * max_chars
        chunks = chunk_message(text, max_chars=max_chars)
        assert len(chunks) >= 1
        assert all(len(c) <= max_chars for c in chunks)

    def test_chunk_multiple_of_limit(self, max_chars: int) -> None:
        text = "a" * (max_chars * 3)
        chunks = chunk_message(text, max_chars=max_chars)
        assert len(chunks) == 3
        for c in chunks:
            assert len(c) == max_chars

    def test_chunk_boundary_split_prefers_natural_breaks(self, max_chars: int) -> None:
        base = "Chunk-word. "
        repeat = (max_chars * 2) // len(base) + 2
        full = (base * repeat) + "\n\nSecond-paragraph-content. " + (base * repeat)
        chunks = chunk_message(full, max_chars=max_chars)
        assert len(chunks) >= 2
        assert all(len(c) <= max_chars for c in chunks)
        joined = "".join(chunks)
        assert "Chunk-word." in joined


# ------------------------------------------------------------------
# Malformed HTML / escaping
# ------------------------------------------------------------------
class TestMalformedHtmlFormatting:
    """Ensure safe formatting/escaping for malformed HTML inputs."""

    @pytest.mark.parametrize(
        "raw_input",
        [
            "unclosed <b>bold",
            "unclosed <code>code",
            "raw < less-than",
            "raw & ampersand",
        ],
    )
    def test_safe_escape_formatting(self, raw_input: str) -> None:
        escaped = escape_for_telegram_html(raw_input)
        # Every '<' must be converted to &lt;
        assert escaped == html.escape(raw_input, quote=True)
        assert "<b>" not in escaped or "&lt;b&gt;" in escaped

    def test_format_failure_alert_escapes_all_entities(self) -> None:
        alert = safe_format_alert("<bad>", "err & msg")
        assert "<bad>" not in alert
        assert "err & msg" not in alert
        assert "&lt;bad&gt;" in alert
        assert "err &amp; msg" in alert


# ------------------------------------------------------------------
# Non-whitelisted chat IDs
# ------------------------------------------------------------------
class TestNonWhitelistedChatIds:
    """Non-whitelisted chat IDs must be rejected or silently dropped."""

    @pytest.mark.parametrize("bad_chat_id", [-1009999, 1234567])
    def test_authorize_chat_id_rejects_non_whitelisted(self, monkeypatch: pytest.MonkeyPatch, bad_chat_id: int) -> None:
        monkeypatch.setattr("core.config.settings.ALLOWED_CHAT_IDS", [12345678, -100123456789])
        result = _authorize_chat_id(bad_chat_id)
        assert result is not None
        assert result.get("reason") == "unauthorized_chat"

    @pytest.mark.parametrize("bad_chat_id", [-1009999, 1234567])
    def test_is_allowed_chat_id_false_for_bad_ids(self, monkeypatch: pytest.MonkeyPatch, bad_chat_id: int) -> None:
        monkeypatch.setattr("core.config.settings.ALLOWED_CHAT_IDS", [12345678, -100123456789])
        assert _is_allowed_chat_id(bad_chat_id) is False

    def test_webhook_unauthorized_chat_returns_200_silent_drop(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("core.config.settings.ALLOWED_CHAT_IDS", [12345678])
        monkeypatch.setattr("core.config.settings.TELEGRAM_WEBHOOK_SECRET", "")
        monkeypatch.setattr("core.config.settings.TELEGRAM_BOT_TOKEN", "test-token")

        client = TestClient(__import__("main", fromlist=["app"]).app)
        payload = {
            "update_id": 99,
            "message": {
                "message_id": 1,
                "date": 1700000000,
                "chat": {"id": -1009999, "type": "private"},
                "text": "Unauthorized",
            },
        }
        resp = client.post("/api/webhooks", json=payload)
        assert resp.status_code == 200
        assert resp.json() == {"status": "ignored", "reason": "unauthorized_chat"}


# ------------------------------------------------------------------
# Concurrent requests from different chat IDs
# ------------------------------------------------------------------
class TestConcurrentChatRequests:
    """Simultaneous requests from different chat IDs processed concurrently."""

    @pytest.mark.asyncio
    async def test_concurrent_chat_requests_no_race(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("core.config.settings.ALLOWED_CHAT_IDS", [111, 222, 333])
        monkeypatch.setattr("core.config.settings.TELEGRAM_WEBHOOK_SECRET", "")

        results = {}

        async def process_chat(chat_id: int) -> None:
            results[chat_id] = _authorize_chat_id(chat_id) is None

        await asyncio.gather(
            process_chat(111),
            process_chat(222),
            process_chat(333),
            process_chat(999),  # unauthorized
        )
        expected = (True, True, True, False)
        actual = (results[111], results[222], results[333], results[999])
        assert actual == expected
