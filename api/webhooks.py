"""Webhook ingress endpoint for Telegram Bot API updates.

Validates Telegram webhook secret token, enforces whitelist security gate,
and dispatches welcome briefing on /start.
"""

import hmac
import ipaddress
import logging
from collections import OrderedDict
from typing import Final

from fastapi import APIRouter, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.config import _parse_allowed_chat_ids, settings
from core.telegram import format_failure_alert, send_chat_action, send_telegram_message
from council.dag import CouncilDeliberationError, run_council_deliberation
from council.queue import get_chat_queue
from council.runner import format_badged_reply, run_creator_turn
from council.session import get_or_create_session, reset_session

logger = logging.getLogger(__name__)

type WebhookResponse = dict[str, str]

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])

# Telegram Official Webhook Subnets (CIDRs)
TELEGRAM_SUBNETS = [
    ipaddress.ip_network("149.154.160.0/20"),
    ipaddress.ip_network("91.108.4.0/22"),
]

# In-memory deduplication cache (OrderedDict LRU) matching baziforecaster
PROCESSED_UPDATES: OrderedDict[int, bool] = OrderedDict()
MAX_PROCESSED_IDS = 10_000


def check_deduplication(update_id: int | None) -> bool:
    """Check and record update_id to prevent replay attacks and duplicate processing.

    Returns True if the update is a duplicate, False if it is new.
    """
    if not update_id:
        return False
    if update_id in PROCESSED_UPDATES:
        logger.info("Ignoring duplicate update_id %s", update_id)
        return True
    PROCESSED_UPDATES[update_id] = True
    if len(PROCESSED_UPDATES) > MAX_PROCESSED_IDS:
        PROCESSED_UPDATES.popitem(last=False)
    return False


def clear_processed_updates() -> None:
    """Clear in-memory deduplication cache."""
    PROCESSED_UPDATES.clear()


def _is_telegram_subnet(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    for subnet in TELEGRAM_SUBNETS:
        if ip in subnet:
            return True
    return False


def _parse_client_ip(client_ip: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    raw_ip = client_ip.split(",")[0].strip()
    try:
        return ipaddress.ip_address(raw_ip)
    except ValueError:
        logger.warning("Failed to parse client IP: %s", raw_ip)
    return None


def _is_trusted_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if ip.is_loopback or ip.is_private:
        return True
    return _is_telegram_subnet(ip)


def is_valid_telegram_ip(client_ip: str | None) -> bool:
    """Verify client IP originates from official Telegram Bot API subnets.

    Returns True if client_ip is None, loopback/private (local tests/internal calls),
    or matches Telegram's subnets.
    """
    if not client_ip:
        return True
    ip = _parse_client_ip(client_ip)
    if ip is None:
        return False
    return _is_trusted_ip(ip)


BRIEFING_MESSAGE = (
    "🏛️ <b>Pydantic Telegram Council</b> is online.\n\n"
    "Deliberative multi-agent council:\n"
    "• <b>Creator</b>: Formulates structured propositions & actionable solutions.\n"
    "• <b>Contrarian</b>: Stress-tests assumptions, edge cases & vulnerabilities.\n"
    "• <b>Synthesizer</b>: Arbitrates consensus & compiles final actionable decisions.\n\n"
    "Send a message or proposal to begin deliberation."
)


def format_onboarding_briefing(session_id: str) -> str:
    """Format rich Telegram HTML onboarding briefing with council personas and session UUID."""
    return (
        "🏛️ <b>Pydantic Telegram Council</b> is online.\n\n"
        "Deliberative multi-agent council:\n"
        "• <b>Creator</b>: Formulates structured propositions & actionable solutions.\n"
        "• <b>Contrarian</b>: Stress-tests assumptions, edge cases & vulnerabilities.\n"
        "• <b>Synthesizer</b>: Arbitrates consensus & compiles final actionable decisions.\n\n"
        f"<b>Session:</b> <code>{session_id}</code>\n\n"
        "Send a message or proposal to begin deliberation."
    )


# =====================================================================
# INGRESS BOUNDARY TOLERANCE (outer tolerant / inner strict)
# =====================================================================
# Telegram Bot API adds new fields without notice. The outer ingress
# models below stay tolerant: a mode="before" validator drops unknown
# keys (with a warning log) BEFORE strict validation runs. Inner domain
# contracts (TurnTranscriptRecord / metrics / queue) keep extra="forbid"
# with no such stripping, so desyncs still fail loud.

_TELEGRAM_CHAT_FIELDS: Final[frozenset[str]] = frozenset({"id", "type", "title", "username"})

_TELEGRAM_USER_FIELDS: Final[frozenset[str]] = frozenset({"id", "is_bot", "first_name", "last_name", "username"})

_TELEGRAM_MESSAGE_FIELDS: Final[frozenset[str]] = frozenset({"message_id", "from", "from_user", "chat", "text", "date"})

_TELEGRAM_CALLBACK_FIELDS: Final[frozenset[str]] = frozenset({"id", "from", "from_user", "message", "data"})

_TELEGRAM_UPDATE_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "update_id",
        "message",
        "edited_message",
        "channel_post",
        "edited_channel_post",
        "callback_query",
    }
)


def _find_dropped_keys(payload: dict[str, object], known: frozenset[str]) -> list[str]:
    """List sorted payload keys absent from the known ingress schema."""
    return sorted(key for key in payload if key not in known)


def _filter_known_fields(
    payload: dict[str, object],
    known: frozenset[str],
) -> dict[str, object]:
    """Rebuild payload keeping only known ingress schema keys."""
    return {key: value for key, value in payload.items() if key in known}


def _strip_unknown_fields(
    data: object,
    known: frozenset[str],
    model_name: str,
) -> object:
    """Drop unknown ingress keys with a warning; pass through non-dicts."""
    if not isinstance(data, dict):
        return data
    dropped = _find_dropped_keys(data, known)
    if not dropped:
        return data
    logger.warning("Dropping unknown %s fields: %s", model_name, dropped)
    return _filter_known_fields(data, known)


# =====================================================================
# PYDANTIC INGRESS DATA CONTRACTS
# =====================================================================
class TelegramChat(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        validate_assignment=True,
    )

    id: int
    type: str | None = None
    title: str | None = None
    username: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _tolerate_unknown(cls, data: object) -> object:
        return _strip_unknown_fields(data, _TELEGRAM_CHAT_FIELDS, "TelegramChat")


class TelegramUser(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        validate_assignment=True,
    )

    id: int
    is_bot: bool = False
    first_name: str = ""
    last_name: str | None = None
    username: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _tolerate_unknown(cls, data: object) -> object:
        return _strip_unknown_fields(data, _TELEGRAM_USER_FIELDS, "TelegramUser")


class TelegramMessage(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        populate_by_name=True,
        validate_assignment=True,
    )

    message_id: int
    from_user: TelegramUser | None = Field(default=None, alias="from")
    chat: TelegramChat
    text: str | None = None
    date: int | None = None

    @model_validator(mode="before")
    @classmethod
    def _tolerate_unknown(cls, data: object) -> object:
        return _strip_unknown_fields(data, _TELEGRAM_MESSAGE_FIELDS, "TelegramMessage")


class TelegramCallbackQuery(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        populate_by_name=True,
        validate_assignment=True,
    )

    id: str
    from_user: TelegramUser = Field(alias="from")
    message: TelegramMessage | None = None
    data: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _tolerate_unknown(cls, data: object) -> object:
        return _strip_unknown_fields(data, _TELEGRAM_CALLBACK_FIELDS, "TelegramCallbackQuery")


class TelegramUpdate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        validate_assignment=True,
    )

    update_id: int
    message: TelegramMessage | None = None
    edited_message: TelegramMessage | None = None
    channel_post: TelegramMessage | None = None
    edited_channel_post: TelegramMessage | None = None
    callback_query: TelegramCallbackQuery | None = None

    @model_validator(mode="before")
    @classmethod
    def _tolerate_unknown(cls, data: object) -> object:
        return _strip_unknown_fields(data, _TELEGRAM_UPDATE_FIELDS, "TelegramUpdate")


def _get_update_message(update: TelegramUpdate) -> TelegramMessage | None:
    for candidate in (
        update.message,
        update.edited_message,
        update.channel_post,
        update.edited_channel_post,
    ):
        if candidate is not None:
            return candidate
    return None


def _get_callback_chat_id(query: TelegramCallbackQuery | None) -> int | None:
    if query is not None and query.message is not None:
        return query.message.chat.id
    return None


def extract_chat_id(update: TelegramUpdate) -> int | None:
    """Extract destination chat_id across messages, channels, and callbacks."""
    msg = _get_update_message(update)
    if msg is not None:
        return msg.chat.id
    return _get_callback_chat_id(update.callback_query)


def _get_callback_text(query: TelegramCallbackQuery | None) -> str | None:
    if query is not None:
        return query.data
    return None


def extract_text(update: TelegramUpdate) -> str | None:
    """Extract user message text or callback data from update."""
    msg = _get_update_message(update)
    if msg is not None:
        return msg.text
    return _get_callback_text(update.callback_query)


# =====================================================================
# INGRESS PIPELINE HELPERS
# =====================================================================
def _verify_client_ip(
    cf_connecting_ip: str | None,
    x_forwarded_for: str | None,
) -> None:
    client_ip = cf_connecting_ip or x_forwarded_for
    if not client_ip:
        return
    if not is_valid_telegram_ip(client_ip):
        logger.warning("Rejected webhook request from unauthorized IP: %s", client_ip)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: untrusted origin IP",
        )


def _is_invalid_secret(secret_token: str | None, expected_secret: str) -> bool:
    if not secret_token:
        return True
    return not hmac.compare_digest(secret_token, expected_secret)


def _verify_webhook_secret(secret_token: str | None) -> None:
    expected = settings.TELEGRAM_WEBHOOK_SECRET
    if not expected:
        return
    if _is_invalid_secret(secret_token, expected):
        logger.warning("Webhook request rejected: invalid or missing secret token")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized: invalid secret token",
        )


def _check_duplicate_update(update_id: int) -> WebhookResponse | None:
    if check_deduplication(update_id):
        return {"status": "ignored", "reason": "duplicate_update"}
    return None


def _is_allowed_chat_id(chat_id: int) -> bool:
    allowed = settings.ALLOWED_CHAT_IDS
    if not allowed:
        return True
    return chat_id in _parse_allowed_chat_ids(allowed)


def _authorize_chat_id(chat_id: int) -> WebhookResponse | None:
    if not _is_allowed_chat_id(chat_id):
        logger.warning("Unauthorized update received from chat_id %s; dropping silently", chat_id)
        return {"status": "ignored", "reason": "unauthorized_chat"}
    return None


async def _send_welcome_briefing(chat_id: int, session_id: str) -> None:
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        return
    briefing_text = format_onboarding_briefing(session_id)
    try:
        await send_telegram_message(
            bot_token=token,
            chat_id=chat_id,
            text=briefing_text,
            parse_mode="HTML",
        )
    except Exception as exc:
        logger.error("Failed to send /start briefing to chat %s: %s", chat_id, exc)


async def _send_creator_reply(chat_id: int, text: str) -> None:
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        return
    try:
        await send_chat_action(bot_token=token, chat_id=chat_id, action="typing")
    except Exception as exc:
        logger.warning("Failed to send typing indicator to chat %s: %s", chat_id, exc)

    badged_reply = await run_creator_turn(text)
    await send_telegram_message(
        bot_token=token,
        chat_id=chat_id,
        text=badged_reply,
        parse_mode="HTML",
    )


async def _send_failure_alert(chat_id: int, persona: str, error: Exception) -> None:
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        return
    try:
        await send_telegram_message(
            bot_token=token,
            chat_id=chat_id,
            text=format_failure_alert(persona, str(error)),
            parse_mode="HTML",
        )
    except Exception as exc:
        logger.error("Failed to deliver deliberation failure alert to chat %s: %s", chat_id, exc)


async def _send_consensus_reply(chat_id: int, consensus_text: str) -> None:
    badged_reply = format_badged_reply(agent_name="Synthesizer", round_num=1, content=consensus_text)
    await send_telegram_message(
        bot_token=settings.TELEGRAM_BOT_TOKEN,
        chat_id=chat_id,
        text=badged_reply,
        parse_mode="HTML",
    )


async def _handle_council_deliberation_error(
    chat_id: int,
    exc: CouncilDeliberationError,
) -> WebhookResponse:
    persona = exc.failed_persona or "unknown"
    logger.error("Council deliberation failed for chat %s: %s", chat_id, exc)
    await _send_failure_alert(chat_id, persona, exc)
    return {
        "status": "error",
        "reason": "deliberation_failed",
        "failed_persona": persona,
    }


async def _handle_unexpected_deliberation_error(
    chat_id: int,
    exc: Exception,
) -> WebhookResponse:
    logger.error("Unexpected deliberation failure for chat %s: %s", chat_id, exc)
    await _send_failure_alert(chat_id, "council", exc)
    return {"status": "error", "reason": "deliberation_failed"}


async def _handle_deliberation(chat_id: int, text: str) -> WebhookResponse:
    session_id = get_or_create_session(chat_id)
    queue = get_chat_queue()
    try:
        result = await queue.submit_deliberation(
            chat_id=chat_id,
            session_id=session_id,
            topic=text,
            deliberation_func=run_council_deliberation,
        )
        await _send_consensus_reply(chat_id, result.consensus_text)
        return {"status": "ok", "action": "deliberation_completed", "session_id": session_id}
    except CouncilDeliberationError as exc:
        return await _handle_council_deliberation_error(chat_id, exc)
    except Exception as exc:
        return await _handle_unexpected_deliberation_error(chat_id, exc)


async def _dispatch_update(chat_id: int, update: TelegramUpdate) -> WebhookResponse:
    text = (extract_text(update) or "").strip()
    if not text:
        logger.info("Update %s has no text content; ignoring", update.update_id)
        return {"status": "ignored", "reason": "empty_text"}
    if text.startswith("/start"):
        session_id = reset_session(chat_id)
        await _send_welcome_briefing(chat_id, session_id)
        return {"status": "ok", "action": "welcomed", "session_id": session_id}
    return await _handle_deliberation(chat_id, text)


# =====================================================================
# INGRESS ROUTE
# =====================================================================
@router.post("")
@router.post("/")
async def handle_telegram_webhook(
    update: TelegramUpdate,
    x_telegram_bot_api_secret_token: str | None = Header(
        default=None,
        alias="X-Telegram-Bot-Api-Secret-Token",
    ),
    cf_connecting_ip: str | None = Header(
        default=None,
        alias="CF-Connecting-IP",
    ),
    x_forwarded_for: str | None = Header(
        default=None,
        alias="X-Forwarded-For",
    ),
) -> WebhookResponse:
    """Handle incoming Telegram webhook POST requests.

    Security & Ingress Pipeline (following baziforecaster pattern):
    1. Origin IP Check: Verifies CF-Connecting-IP originates from Telegram CIDRs.
    2. Secret Token Gate: Validates X-Telegram-Bot-Api-Secret-Token via constant-time hmac.compare_digest.
    3. Replay Protection: In-memory OrderedDict LRU deduplication drops duplicate update_ids.
    4. Chat ID Whitelist: Drops unauthorized chat_ids with 200 OK (silent drop, no Telegram retries).
    5. Command Handling: Handles /start with onboarding briefing.
    """
    _verify_client_ip(cf_connecting_ip, x_forwarded_for)
    _verify_webhook_secret(x_telegram_bot_api_secret_token)

    dup_result = _check_duplicate_update(update.update_id)
    if dup_result is not None:
        return dup_result

    chat_id = extract_chat_id(update)
    if chat_id is None:
        logger.info("Update %s has no identifiable chat_id; ignoring", update.update_id)
        return {"status": "ignored", "reason": "no_chat_id"}

    auth_result = _authorize_chat_id(chat_id)
    if auth_result is not None:
        return auth_result

    return await _dispatch_update(chat_id, update)


__all__ = [
    "BRIEFING_MESSAGE",
    "MAX_PROCESSED_IDS",
    "PROCESSED_UPDATES",
    "TELEGRAM_SUBNETS",
    "TelegramCallbackQuery",
    "TelegramChat",
    "TelegramMessage",
    "TelegramUpdate",
    "TelegramUser",
    "WebhookResponse",
    "check_deduplication",
    "clear_processed_updates",
    "extract_chat_id",
    "extract_text",
    "format_onboarding_briefing",
    "handle_telegram_webhook",
    "is_valid_telegram_ip",
    "router",
]
