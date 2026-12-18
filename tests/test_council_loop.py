"""Tests for Council deliberation loop, session state, and badged replies."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.webhooks import format_onboarding_briefing
from core.config import settings
from council.runner import (
    CouncilTurnOutput,
    PersonaTurnResult,
    execute_persona_turn,
    format_badged_reply,
    run_creator_turn,
    validate_turn_output,
)
from council.session import (
    clear_all_sessions,
    create_session,
    get_or_create_session,
    get_session_id,
    reset_session,
)
from main import app


class TestCouncilSession:
    """Test per-chat session UUID management."""

    def setup_method(self) -> None:
        clear_all_sessions()

    def test_create_and_get_session(self) -> None:
        s1 = create_session(12345)
        is_valid_uuid = len(s1) == 36 and get_session_id(12345) == s1
        assert is_valid_uuid
        assert get_session_id(99999) is None

    def test_get_or_create_session(self) -> None:
        s1 = get_or_create_session(111)
        s2 = get_or_create_session(111)
        assert len(s1) == 36 and s1 == s2

    def test_reset_session(self) -> None:
        s1 = create_session(222)
        s2 = reset_session(222)
        assert s1 != s2 and get_session_id(222) == s2


class TestCouncilRunner:
    """Test Council single persona execution and reply formatting."""

    def test_persona_turn_result_model(self) -> None:
        res = PersonaTurnResult(
            persona="Creator",
            round_num=1,
            content="Proposal details",
            badged_text="<b>[Creator] R1</b>\n\nProposal details",
        )
        assert (res.persona, res.round_num, res.content) == ("Creator", 1, "Proposal details")

    def test_format_badged_reply(self) -> None:
        formatted = format_badged_reply(agent_name="Creator", round_num=1, content="Draft proposal")
        assert formatted == "<b>[Creator] R1</b>\n\nDraft proposal"

    async def test_run_creator_turn_empty_prompt_raises(self) -> None:
        with pytest.raises(ValueError, match="Prompt cannot be empty"):
            await run_creator_turn("   ")

    async def test_run_creator_turn_success(self) -> None:
        mock_res = MagicMock()
        mock_res.output = "Concrete architectural proposition."
        with patch("council.runner.get_council_agent") as mock_get_agent:
            mock_agent = MagicMock()
            mock_agent.run = AsyncMock(return_value=mock_res)
            mock_get_agent.return_value = mock_agent

            reply = await run_creator_turn("Propose architecture")
            mock_agent.run.assert_awaited_once_with("Propose architecture")
            assert "<b>[Creator] R1</b>" in reply
            assert "Concrete architectural proposition." in reply

    def test_council_turn_output_build_and_validation(self) -> None:
        turn = CouncilTurnOutput.build(
            persona="Synthesizer",
            content="Consensus synthesis reached.",
            round_num=3,
            tokens_used=120,
        )
        actual = (turn.persona, turn.round_num, turn.content, turn.badged_text, turn.tokens_used)
        expected = (
            "Synthesizer",
            3,
            "Consensus synthesis reached.",
            "<b>[Synthesizer] R3</b>\n\nConsensus synthesis reached.",
            120,
        )
        assert actual == expected

    def test_council_turn_output_envelope_unwrapping(self) -> None:
        payload = {
            "data": {
                "persona": "Contrarian",
                "round_num": 2,
                "content": "Potential race conditions exist.",
                "badged_text": "<b>[Contrarian] R2</b>\n\nPotential race conditions exist.",
                "tokens_used": 55,
            }
        }
        validated = CouncilTurnOutput.model_validate(payload)
        assert (validated.persona, validated.content) == ("Contrarian", "Potential race conditions exist.")

    def test_validate_turn_output_coercion(self) -> None:
        turn = CouncilTurnOutput.build(persona="Creator", content="Initial thesis.")
        assert validate_turn_output(turn) is turn

        from_json = validate_turn_output(turn.model_dump_json())
        assert from_json.persona == turn.persona

        from_dict = validate_turn_output(turn.model_dump())
        assert from_dict.content == turn.content

        with pytest.raises(ValueError, match="Turn output JSON cannot be empty"):
            validate_turn_output("   ")

        with pytest.raises(TypeError, match="Unsupported turn output type"):
            validate_turn_output(12345)

    def test_turn_output_and_persona_result_conversions(self) -> None:
        turn = CouncilTurnOutput.build(persona="Creator", content="Proposal")
        result = turn.to_persona_result()
        roundtrip = result.to_turn_output()
        assert isinstance(result, PersonaTurnResult) and isinstance(roundtrip, CouncilTurnOutput)
        assert (result.content, roundtrip.persona) == ("Proposal", "Creator")

    async def test_execute_persona_turn_success(self) -> None:
        mock_res = MagicMock()
        mock_res.output = "Exposing edge cases and latency bottlenecks."
        mock_res.usage = MagicMock(total_tokens=78)

        with patch("council.runner.get_council_agent") as mock_get_agent:
            mock_agent = MagicMock()
            mock_agent.run = AsyncMock(return_value=mock_res)
            mock_get_agent.return_value = mock_agent

            output = await execute_persona_turn(
                persona_name="contrarian",
                prompt="Review architectural draft",
                round_num=2,
            )
            mock_agent.run.assert_awaited_once_with("Review architectural draft")
            actual = (output.persona, output.round_num, output.content, output.tokens_used)
            expected = ("Contrarian", 2, "Exposing edge cases and latency bottlenecks.", 78)
            assert actual == expected
            assert "<b>[Contrarian] R2</b>" in output.badged_text


class TestWebhookDeliberationLoop:
    """Test webhook ingress integration with Creator deliberation loop and sessions."""

    @pytest.fixture(autouse=True)
    def setup_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "ALLOWED_CHAT_IDS", [12345678, -100123456789])
        monkeypatch.setattr(settings, "TELEGRAM_WEBHOOK_SECRET", "")
        monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", "test-token")
        clear_all_sessions()

    def test_format_onboarding_briefing(self) -> None:
        briefing = format_onboarding_briefing("test-session-uuid")
        expected_tokens = ("Pydantic Telegram Council", "Creator", "Contrarian", "Synthesizer", "test-session-uuid")
        assert all(token in briefing for token in expected_tokens)

    def test_webhook_empty_message_ignored(self) -> None:
        client = TestClient(app)
        payload = {
            "update_id": 991,
            "message": {
                "message_id": 1,
                "chat": {"id": 12345678, "type": "private"},
                "text": "   ",
            },
        }
        resp = client.post("/api/webhooks", json=payload)
        assert resp.status_code == 200 and resp.json() == {"status": "ignored", "reason": "empty_text"}

    @patch("api.webhooks.run_council_deliberation", new_callable=AsyncMock)
    @patch("api.webhooks.send_telegram_message", new_callable=AsyncMock)
    def test_webhook_deliberation_failure_handling(
        self,
        mock_send: AsyncMock,
        mock_deliberation: AsyncMock,
    ) -> None:
        mock_deliberation.side_effect = RuntimeError("LiteRouter gateway unavailable")
        mock_send.return_value = [{"ok": True}]

        client = TestClient(app)
        payload = {
            "update_id": 992,
            "message": {
                "message_id": 2,
                "chat": {"id": 12345678, "type": "private"},
                "text": "Deliberate something",
            },
        }
        resp = client.post("/api/webhooks", json=payload)
        assert resp.status_code == 200
        assert resp.json() == {"status": "error", "reason": "deliberation_failed"}
        mock_send.assert_awaited_once()
        _, kwargs = mock_send.call_args
        assert kwargs["chat_id"] == 12345678 and "Council Error" in kwargs["text"]
