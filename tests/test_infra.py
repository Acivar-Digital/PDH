"""Infrastructure and core functionality tests for Pydantic Telegram Council.

Covers:
- Configuration parsing (ALLOWED_CHAT_IDS, defaults, env handling)
- Personas YAML specification loading
- Model factory and LiteRouter provider resolution
- Telegram message chunking logic & async client operations
- Webhook ingress security gate, secret token verification, and /start dispatch
- Health check route
"""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from core.config import Settings, load_personas_config, settings
from core.controls import get_model, get_provider
from core.telegram import (
    chunk_message,
    delete_webhook,
    get_webhook_info,
    send_chat_action,
    send_telegram_message,
    set_webhook,
)
from main import app


# =====================================================================
# 1. CONFIGURATION TESTS
# =====================================================================
class TestConfig:
    def test_allowed_chat_ids_comma_separated_string(self) -> None:
        cfg = Settings(ALLOWED_CHAT_IDS="-100123456789, 12345678, 999")
        assert cfg.ALLOWED_CHAT_IDS == [-100123456789, 12345678, 999]

    def test_allowed_chat_ids_int_list(self) -> None:
        cfg = Settings(ALLOWED_CHAT_IDS=[-100123456789, 12345678])
        assert cfg.ALLOWED_CHAT_IDS == [-100123456789, 12345678]

    def test_allowed_chat_ids_string_list(self) -> None:
        cfg = Settings(ALLOWED_CHAT_IDS=["12345", "67890"])
        assert cfg.ALLOWED_CHAT_IDS == [12345, 67890]

    def test_allowed_chat_ids_single_int(self) -> None:
        cfg = Settings(ALLOWED_CHAT_IDS=123456)
        assert cfg.ALLOWED_CHAT_IDS == [123456]

    def test_allowed_chat_ids_empty(self) -> None:
        cfg1 = Settings(ALLOWED_CHAT_IDS="")
        assert cfg1.ALLOWED_CHAT_IDS == []
        cfg2 = Settings(ALLOWED_CHAT_IDS=None)
        assert cfg2.ALLOWED_CHAT_IDS == []

    def test_allowed_chat_ids_invalid(self) -> None:
        with pytest.raises(ValidationError):
            Settings(ALLOWED_CHAT_IDS="not-a-number, 123")

    def test_settings_defaults(self) -> None:
        cfg = Settings()
        actual = (
            cfg.LITEROUTER_BASE_URL,
            cfg.MODEL_CREATOR,
            cfg.MODEL_CONTRARIAN,
            cfg.MODEL_SYNTHESIZER,
            cfg.LOGFIRE_SERVICE_NAME,
            isinstance(cfg.LOGFIRE_SEND_TO_LOGFIRE, bool),
        )
        expected = (
            "http://localhost:7766/v1",
            "gemini-3.8-flash-low",
            "gemini-3.8-flash-low",
            "gemini-3.8-flash-low",
            "pydantic-telegram-council",
            True,
        )
        assert actual == expected


# =====================================================================
# 2. PERSONAS YAML LOADING TESTS
# =====================================================================
class TestPersonas:
    def test_load_personas_config_default(self) -> None:
        personas = load_personas_config()
        assert set(personas.keys()) >= {"creator", "contrarian", "synthesizer"}

        creator = personas["creator"]
        creator_checks = (
            creator.name,
            creator.role,
            creator.model_alias,
            len(creator.system_instruction) > 20,
            {"state_inspect"}.issubset(creator.tools),
        )
        assert creator_checks == ("Creator", "Creator / Proposer", "MODEL_CREATOR", True, True)

        synthesizer = personas["synthesizer"]
        synth_checks = (synthesizer.name, synthesizer.role, synthesizer.model_alias)
        assert synth_checks == ("Synthesizer", "Synthesizer / Arbitrator", "MODEL_SYNTHESIZER")

    def test_load_personas_config_nonexistent_file(self, tmp_path: Path) -> None:
        missing = tmp_path / "does_not_exist.yaml"
        res = load_personas_config(missing)
        assert res == {}

    def test_load_personas_config_custom_file(self, tmp_path: Path) -> None:
        custom_yaml = tmp_path / "custom_personas.yaml"
        custom_yaml.write_text(
            """
personas:
  arbiter:
    name: "Arbiter"
    role: "Judge"
    model_alias: "MODEL_CREATOR"
    system_instruction: "Make final decisions."
    tools:
      - state_inspect
""",
            encoding="utf-8",
        )
        res = load_personas_config(custom_yaml)
        assert "arbiter" in res
        assert res["arbiter"].name == "Arbiter"
        assert res["arbiter"].tools == ["state_inspect"]


# =====================================================================
# 3. CONTROLS & MODEL FACTORY TESTS
# =====================================================================
class TestControls:
    def test_get_provider_success(self) -> None:
        provider = get_provider("antigravity_manager")
        assert "8045" in str(provider.base_url)
        lr_provider = get_provider("literouter")
        assert "7766" in str(lr_provider.base_url)

    def test_get_provider_unknown(self) -> None:
        with pytest.raises(ValueError, match="not recognized"):
            get_provider("nonexistent")

    def test_get_model_direct(self) -> None:
        model = get_model("gemini-3.8-flash-low")
        assert model.model_name == "gemini-3.8-flash-low"

    def test_get_model_alias_resolution(self) -> None:
        model = get_model("MODEL_SYNTHESIZER")
        assert model.model_name == "gemini-3.8-flash-low"

    def test_control_sheet_singleton(self) -> None:
        from core.controls import CONTROL_SHEET

        # Current build assigns all personas and tools to gemini_flash_low (gemini-3.8-flash-low)
        facade_models = (
            CONTROL_SHEET.creator_model,
            CONTROL_SHEET.contrarian_model,
            CONTROL_SHEET.synthesizer_model,
            CONTROL_SHEET.default_model,
            CONTROL_SHEET.web_search_model,
        )
        assert all(m.model_name == "gemini-3.8-flash-low" for m in facade_models)

    def test_council_agents_initialization(self) -> None:
        from council.agents import (
            contrarian_agent,
            creator_agent,
            get_council_agent,
            synthesizer_agent,
        )

        assert getattr(creator_agent.model, "model_name", None) == "gemini-3.8-flash-low"
        assert getattr(contrarian_agent.model, "model_name", None) == "gemini-3.8-flash-low"
        assert getattr(synthesizer_agent.model, "model_name", None) == "gemini-3.8-flash-low"

        # Verify dynamic agent factory retrieval
        dynamic_creator = get_council_agent("creator")
        assert getattr(dynamic_creator.model, "model_name", None) == "gemini-3.8-flash-low"

    def test_council_web_app_initialization(self) -> None:
        from starlette.applications import Starlette

        from council.web import app, create_council_web_app

        assert isinstance(app, Starlette)
        creator_web = create_council_web_app("creator")
        assert isinstance(creator_web, Starlette)

    @pytest.mark.asyncio
    async def test_web_transcript_middleware_persists_turn(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from collections.abc import MutableMapping

        from starlette.types import Receive, Scope, Send

        import council.memory as memory
        from council.web import WebTranscriptMiddleware

        monkeypatch.setattr(memory, "SESSIONS_DIR", tmp_path / "sessions")

        async def dummy_app(scope: Scope, receive: Receive, send: Send) -> None:
            await receive()
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send(
                {
                    "type": "http.response.body",
                    "body": b'data: {"type":"text-delta","delta":"Consensus reached."}\n\n',
                }
            )

        middleware = WebTranscriptMiddleware(dummy_app, persona="synthesizer")
        scope: Scope = {
            "type": "http",
            "path": "/api/chat",
            "method": "POST",
            "headers": [(b"x-session-id", b"test-web-turn-1"), (b"x-chat-id", b"123456789")],
        }

        async def mock_receive() -> MutableMapping[str, object]:
            return {"type": "http.request", "body": b'{"id":"turn-1"}'}

        sent: list[MutableMapping[str, object]] = []

        async def mock_send(packet: MutableMapping[str, object]) -> None:
            sent.append(packet)

        await middleware(scope, mock_receive, mock_send)
        history = memory.load_turn_history(123456789, "test-web-turn-1")
        assert len(history) == 1
        assert "Consensus reached." in history[0].content
        _, md_path = memory.get_session_paths(123456789, "test-web-turn-1")
        assert md_path.is_file()
        assert "Consensus reached." in md_path.read_text(encoding="utf-8")


# =====================================================================
# 4. TELEGRAM CHUNKING LOGIC TESTS
# =====================================================================
class TestTelegramChunker:
    def test_empty_string(self) -> None:
        assert chunk_message("") == []

    def test_short_message(self) -> None:
        msg = "Short telegram announcement."
        assert chunk_message(msg, max_chars=4000) == [msg]

    def test_exact_limit(self) -> None:
        msg = "a" * 4000
        assert chunk_message(msg, max_chars=4000) == [msg]

    def test_paragraph_split_preference(self) -> None:
        p1 = "First paragraph content. " * 100  # ~2500 chars
        p2 = "Second paragraph content. " * 100  # ~2600 chars
        full = f"{p1}\n\n{p2}"

        chunks = chunk_message(full, max_chars=4000)
        assert len(chunks) == 2
        assert chunks[0] == p1.rstrip()
        assert chunks[1] == p2.lstrip()
        assert all(len(c) <= 4000 for c in chunks)

    def test_line_split_preference(self) -> None:
        l1 = "Line content. " * 150  # ~2100 chars
        l2 = "Second line content. " * 150  # ~3150 chars
        full = f"{l1}\n{l2}"

        chunks = chunk_message(full, max_chars=4000)
        assert len(chunks) == 2
        assert all(len(c) <= 4000 for c in chunks)

    def test_continuous_string_hard_split(self) -> None:
        long_str = "x" * 9500
        chunks = chunk_message(long_str, max_chars=4000)
        assert [len(c) for c in chunks] == [4000, 4000, 1500]
        assert "".join(chunks) == long_str


# =====================================================================
# 5. TELEGRAM ASYNC CLIENT TESTS
# =====================================================================
class TestTelegramClient:
    @pytest.mark.asyncio
    async def test_send_telegram_message_mocked(self) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"ok": True, "result": {"message_id": 101}}
        mock_resp.raise_for_status.return_value = None

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_resp

        res = await send_telegram_message(
            bot_token="test-token",
            chat_id=12345,
            text="Hello from test",
            client=mock_client,
        )
        assert len(res) == 1
        result_payload = res[0]["result"]
        assert isinstance(result_payload, dict)
        assert result_payload.get("message_id") == 101
        mock_client.post.assert_called_once()

    @pytest.mark.asyncio
    async def test_send_chat_action_mocked(self) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"ok": True, "result": True}
        mock_resp.raise_for_status.return_value = None

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_resp

        res = await send_chat_action(
            bot_token="test-token",
            chat_id=12345,
            action="typing",
            client=mock_client,
        )
        assert res["ok"] is True
        mock_client.post.assert_called_once()

    @pytest.mark.asyncio
    async def test_webhook_helpers(self) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"ok": True}
        mock_resp.raise_for_status.return_value = None

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_resp
        mock_client.get.return_value = mock_resp

        res_set = await set_webhook(
            bot_token="test-token",
            url="https://example.com/api/webhooks",
            secret_token="sec",
            client=mock_client,
        )
        assert res_set["ok"] is True

        res_del = await delete_webhook(
            bot_token="test-token",
            client=mock_client,
        )
        assert res_del["ok"] is True

        res_info = await get_webhook_info(
            bot_token="test-token",
            client=mock_client,
        )
        assert res_info["ok"] is True


# =====================================================================
# 6. WEBHOOK INGRESS & SECURITY TESTS
# =====================================================================
class TestWebhookIngress:
    @pytest.fixture(autouse=True)
    def setup_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "ALLOWED_CHAT_IDS", [12345678, -100123456789])
        monkeypatch.setattr(settings, "TELEGRAM_WEBHOOK_SECRET", "")
        monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", "test-token")
        monkeypatch.setattr("api.webhooks.send_chat_action", AsyncMock(return_value={"ok": True}))
        monkeypatch.setattr("api.webhooks.send_telegram_message", AsyncMock(return_value=[{"ok": True}]))
        monkeypatch.setattr(
            "api.webhooks._handle_deliberation",
            AsyncMock(
                return_value={
                    "status": "ok",
                    "action": "deliberation_completed",
                    "session_id": "test-session",
                }
            ),
        )

    def test_health_check(self) -> None:
        client = TestClient(app)
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "healthy"}

    def test_health_models_check(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from unittest.mock import AsyncMock, MagicMock

        from pydantic_ai import Agent

        mock_res = MagicMock()
        mock_res.output = "PONG"
        monkeypatch.setattr(Agent, "run", AsyncMock(return_value=mock_res))

        client = TestClient(app)
        resp = client.get("/health/models")
        assert resp.status_code == 200
        data = resp.json()
        creator = data.get("models", {}).get("creator_model", {})
        assert (data.get("status"), creator.get("status"), creator.get("response")) == (
            "ok",
            "ready",
            "PONG",
        )

    def test_webhook_unauthorized_chat_id_silent_drop(self) -> None:
        client = TestClient(app)
        payload = {
            "update_id": 1,
            "message": {
                "message_id": 10,
                "date": 1700000000,
                "chat": {"id": 99999999, "type": "private"},
                "text": "Hello unauthorized",
            },
        }
        resp = client.post("/api/webhooks", json=payload)
        # Must return 200 OK to prevent Telegram from retrying
        assert resp.status_code == 200
        assert resp.json() == {
            "status": "ignored",
            "reason": "unauthorized_chat",
        }

    def test_webhook_missing_chat_id(self) -> None:
        client = TestClient(app)
        payload = {"update_id": 2}
        resp = client.post("/api/webhooks", json=payload)
        assert resp.status_code == 200
        assert resp.json() == {"status": "ignored", "reason": "no_chat_id"}

    @patch("api.webhooks.send_telegram_message", new_callable=AsyncMock)
    def test_webhook_authorized_start_command(self, mock_send: AsyncMock) -> None:
        client = TestClient(app)
        mock_send.return_value = [{"ok": True}]
        payload = {
            "update_id": 3,
            "message": {
                "message_id": 12,
                "date": 1700000000,
                "chat": {"id": 12345678, "type": "private"},
                "text": "/start",
            },
        }
        resp = client.post("/api/webhooks", json=payload)
        data = resp.json()
        resp_tuple = (resp.status_code, data.get("status"), data.get("action"), "session_id" in data)
        assert resp_tuple == (200, "ok", "welcomed", True)
        mock_send.assert_called_once()
        _, kwargs = mock_send.call_args
        msg_text = str(kwargs.get("text", ""))
        sent_tuple = (kwargs.get("chat_id"), "Pydantic Telegram Council" in msg_text, data["session_id"] in msg_text)
        assert sent_tuple == (12345678, True, True)

    @patch("api.webhooks.send_chat_action", new_callable=AsyncMock)
    @patch("api.webhooks.send_telegram_message", new_callable=AsyncMock)
    @patch("api.webhooks._handle_deliberation", new_callable=AsyncMock)
    def test_webhook_authorized_general_message(
        self,
        mock_handle: AsyncMock,
        mock_send: AsyncMock,
        mock_chat_action: AsyncMock,
    ) -> None:
        mock_handle.return_value = {
            "status": "ok",
            "action": "deliberation_completed",
            "session_id": "test-session",
        }
        mock_send.return_value = [{"ok": True}]
        mock_chat_action.return_value = {"ok": True}

        client = TestClient(app)
        payload = {
            "update_id": 4,
            "message": {
                "message_id": 13,
                "date": 1700000000,
                "chat": {"id": -100123456789, "type": "supergroup"},
                "text": "Deliberate this proposal",
            },
        }
        resp = client.post("/api/webhooks", json=payload)
        assert resp.status_code == 200
        assert resp.json() == {
            "status": "ok",
            "action": "deliberation_completed",
            "session_id": "test-session",
        }
        mock_handle.assert_awaited_once_with(-100123456789, "Deliberate this proposal")

    def test_webhook_secret_token_validation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "TELEGRAM_WEBHOOK_SECRET", "super-secret-token")
        client = TestClient(app)
        payload = {
            "update_id": 5,
            "message": {
                "message_id": 14,
                "date": 1700000000,
                "chat": {"id": 12345678, "type": "private"},
                "text": "Hello",
            },
        }

        # 1. Missing secret header -> 401 Unauthorized (matching baziforecaster)
        resp_missing = client.post("/api/webhooks", json=payload)
        assert resp_missing.status_code == 401

        # 2. Wrong secret header -> 401 Unauthorized
        resp_wrong = client.post(
            "/api/webhooks",
            json=payload,
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong-secret"},
        )
        assert resp_wrong.status_code == 401

        # 3. Correct secret header -> 200
        resp_ok = client.post(
            "/api/webhooks",
            json=payload,
            headers={"X-Telegram-Bot-Api-Secret-Token": "super-secret-token"},
        )
        assert resp_ok.status_code == 200
        assert resp_ok.json() == {
            "status": "ok",
            "action": "deliberation_completed",
            "session_id": "test-session",
        }

    def test_webhook_deduplication_replay_protection(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "TELEGRAM_WEBHOOK_SECRET", "")
        client = TestClient(app)
        payload = {
            "update_id": 999123,
            "message": {
                "message_id": 1,
                "chat": {"id": 12345678, "type": "private"},
                "text": "Initial message",
            },
        }
        # First delivery -> 200 deliberation_completed
        resp1 = client.post("/api/webhooks", json=payload)
        assert resp1.status_code == 200
        assert resp1.json() == {
            "status": "ok",
            "action": "deliberation_completed",
            "session_id": "test-session",
        }

        # Duplicate replay delivery -> 200 ignored
        resp2 = client.post("/api/webhooks", json=payload)
        assert resp2.status_code == 200
        assert resp2.json() == {"status": "ignored", "reason": "duplicate_update"}

    def test_webhook_origin_ip_validation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "TELEGRAM_WEBHOOK_SECRET", "")
        client = TestClient(app)
        payload = {
            "update_id": 888123,
            "message": {
                "message_id": 1,
                "chat": {"id": 12345678, "type": "private"},
                "text": "IP test",
            },
        }

        # 1. Untrusted public scanner IP -> 403 Forbidden
        resp_blocked = client.post(
            "/api/webhooks",
            json=payload,
            headers={"CF-Connecting-IP": "45.11.152.174"},
        )
        assert resp_blocked.status_code == 403

        # 2. Legitimate Telegram subnet IP -> 200 OK
        resp_telegram = client.post(
            "/api/webhooks",
            json=payload,
            headers={"CF-Connecting-IP": "149.154.167.220"},
        )
        assert resp_telegram.status_code == 200
        assert resp_telegram.json() == {
            "status": "ok",
            "action": "deliberation_completed",
            "session_id": "test-session",
        }
