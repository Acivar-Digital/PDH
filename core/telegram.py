"""Telegram API integration module.

Provides message chunking (respecting Telegram's 4096-char ceiling),
async message delivery, chat action indicators, and webhook management helpers.
"""

import argparse
import asyncio
import html
import logging
import sys
from collections.abc import Callable

import httpx

from core.config import settings
from core.controls import get_context_budgets, get_token_policy

logger = logging.getLogger(__name__)

TELEGRAM_API_BASE = "https://api.telegram.org"


def format_failure_alert(persona: str, error_msg: str) -> str:
    """Format a safe HTML failure notice for the originating Telegram chat."""
    safe_persona = html.escape(persona.strip(), quote=True)
    safe_error_msg = html.escape(error_msg.strip(), quote=True)
    return (
        f"⚠️ <b>Council Error</b>\n\n<b>Failed Persona:</b> <code>{safe_persona}</code>\n<b>Error:</b> {safe_error_msg}"
    )


def _split_by_delimiter(segment: str, delimiter: str, min_pos: int) -> int | None:
    """Find rightmost split index for delimiter occurring strictly past min_pos."""
    idx = segment.rfind(delimiter)
    if idx > min_pos:
        return idx + len(delimiter)
    return None


def _split_by_paragraph(segment: str, min_pos: int) -> int | None:
    """Attempt splitting on paragraph boundary (double newline)."""
    return _split_by_delimiter(segment, "\n\n", min_pos)


def _split_by_line(segment: str, min_pos: int) -> int | None:
    """Attempt splitting on line boundary (single newline)."""
    return _split_by_delimiter(segment, "\n", min_pos)


def _split_by_word(segment: str, min_pos: int) -> int | None:
    """Attempt splitting on whitespace boundary."""
    return _split_by_delimiter(segment, " ", min_pos)


def _hard_split_token(max_chars: int) -> int:
    """Fallback to hard cutting at maximum allowed chunk length."""
    return max_chars


def _find_preferred_split(segment: str, min_pos: int) -> int | None:
    """Search for paragraph, line, or word split boundary occurring after min_pos."""
    return _split_by_paragraph(segment, min_pos) or _split_by_line(segment, min_pos) or _split_by_word(segment, min_pos)


def _find_split_point(segment: str, max_chars: int) -> int:
    """Determine the best split position within segment, preferring natural boundaries."""
    latter_half_split = _find_preferred_split(segment, max_chars // 2)
    if latter_half_split is not None:
        return latter_half_split

    earlier_split = _find_preferred_split(segment, 0)
    if earlier_split is not None:
        return earlier_split

    return _hard_split_token(max_chars)


def _extract_next_chunk(remaining: str, max_chars: int) -> tuple[str, str]:
    """Extract next valid chunk from remaining text."""
    segment = remaining[:max_chars]
    split_idx = _find_split_point(segment, max_chars)
    chunk = remaining[:split_idx].rstrip()
    next_remaining = remaining[split_idx:].lstrip()
    return chunk, next_remaining


def _collect_chunks(remaining: str, max_chars: int) -> list[str]:
    """Iteratively segment text exceeding max_chars."""
    chunks: list[str] = []
    while len(remaining) > max_chars:
        chunk, remaining = _extract_next_chunk(remaining, max_chars)
        if chunk:
            chunks.append(chunk)
    if remaining:
        chunks.append(remaining)
    return chunks


def safe_format_alert(persona: str, error_msg: str) -> str:
    """Format safe HTML failure alert with strict escaping."""
    safe_p = html.escape(persona.strip(), quote=True)
    safe_e = html.escape(error_msg.strip(), quote=True)
    return f"⚠️ <b>Council Error</b>\n<b>Failed Persona:</b> <code>{safe_p}</code>\n<b>Error:</b> {safe_e}"


def escape_for_telegram_html(text: str) -> str:
    """Escape raw text for safe Telegram HTML formatting."""
    return html.escape(text, quote=True)


def chunk_message(text: str, max_chars: int = 4000) -> list[str]:
    """Split a long text into chunks of at most max_chars.

    Prefers splits at paragraph boundaries (\n\n), newline boundaries (\n),
    or whitespace (' ') before resorting to hard cuts.
    """
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]
    return _collect_chunks(text, max_chars)


def _prepare_payload(
    chat_id: int,
    text: str,
    parse_mode: str | None,
) -> dict[str, object]:
    """Prepare payload dictionary for Telegram sendMessage API."""
    payload: dict[str, object] = {
        "chat_id": chat_id,
        "text": text,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    return payload


def _should_retry_without_parse_mode(
    resp: httpx.Response,
    parse_mode: str | None,
) -> bool:
    """Return True if Telegram rejected formatting entities with a 400 error."""
    if not parse_mode:
        return False
    if resp.status_code != 400:
        return False
    return "can't parse entities" in resp.text.lower()


async def _dispatch_http_request(
    client: httpx.AsyncClient,
    url: str,
    chat_id: int,
    chunk: str,
    parse_mode: str | None,
) -> dict[str, object]:
    """Dispatch HTTP request for a single chunk, retrying without parse_mode if needed."""
    payload = _prepare_payload(chat_id, chunk, parse_mode)
    resp = await client.post(url, json=payload)

    if _should_retry_without_parse_mode(resp, parse_mode):
        logger.warning("HTML parsing failed; retrying chunk without parse_mode")
        payload.pop("parse_mode", None)
        resp = await client.post(url, json=payload)

    resp.raise_for_status()
    return resp.json()


async def _send_all_chunks(
    client: httpx.AsyncClient,
    url: str,
    chat_id: int,
    chunks: list[str],
    parse_mode: str | None,
) -> list[dict[str, object]]:
    """Dispatch all message chunks sequentially to the Telegram API."""
    responses: list[dict[str, object]] = []
    for chunk in chunks:
        res = await _dispatch_http_request(client, url, chat_id, chunk, parse_mode)
        responses.append(res)
    return responses


async def send_telegram_message(
    bot_token: str,
    chat_id: int,
    text: str,
    parse_mode: str | None = "HTML",
    client: httpx.AsyncClient | None = None,
) -> list[dict[str, object]]:
    """Send a message to a Telegram chat, automatically chunking if > 4000 characters.

    Gracefully falls back to plain text if HTML entity parsing fails.
    """
    chunks = chunk_message(text, max_chars=get_context_budgets().chunk_ceiling)
    if not chunks:
        return []

    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/sendMessage"
    own_client = client is None
    active_client = client if client is not None else httpx.AsyncClient(timeout=get_token_policy().timeout_s)

    try:
        return await _send_all_chunks(active_client, url, chat_id, chunks, parse_mode)
    finally:
        if own_client:
            await active_client.aclose()


async def send_chat_action(
    bot_token: str,
    chat_id: int,
    action: str = "typing",
    client: httpx.AsyncClient | None = None,
) -> dict[str, object]:
    """Broadcast a chat action (e.g. 'typing', 'upload_document') to a chat."""
    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/sendChatAction"
    payload = {
        "chat_id": chat_id,
        "action": action,
    }

    own_client = False
    if client is None:
        client = httpx.AsyncClient(timeout=get_token_policy().timeout_s)
        own_client = True

    try:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        return resp.json()
    finally:
        if own_client:
            await client.aclose()


# =====================================================================
# CLI / WEBHOOK LIFECYCLE HELPERS
# =====================================================================
async def set_webhook(
    bot_token: str,
    url: str,
    secret_token: str | None = None,
    drop_pending_updates: bool = False,
    client: httpx.AsyncClient | None = None,
) -> dict[str, object]:
    """Register a Telegram webhook URL with optional secret token."""
    api_url = f"{TELEGRAM_API_BASE}/bot{bot_token}/setWebhook"
    payload: dict[str, object] = {
        "url": url,
        "drop_pending_updates": drop_pending_updates,
    }
    if secret_token:
        payload["secret_token"] = secret_token

    own_client = False
    if client is None:
        client = httpx.AsyncClient(timeout=get_token_policy().timeout_s)
        own_client = True

    try:
        resp = await client.post(api_url, json=payload)
        resp.raise_for_status()
        return resp.json()
    finally:
        if own_client:
            await client.aclose()


async def delete_webhook(
    bot_token: str,
    drop_pending_updates: bool = False,
    client: httpx.AsyncClient | None = None,
) -> dict[str, object]:
    """Remove the active webhook registration from Telegram."""
    api_url = f"{TELEGRAM_API_BASE}/bot{bot_token}/deleteWebhook"
    payload = {
        "drop_pending_updates": drop_pending_updates,
    }

    own_client = False
    if client is None:
        client = httpx.AsyncClient(timeout=get_token_policy().timeout_s)
        own_client = True

    try:
        resp = await client.post(api_url, json=payload)
        resp.raise_for_status()
        return resp.json()
    finally:
        if own_client:
            await client.aclose()


async def get_webhook_info(
    bot_token: str,
    client: httpx.AsyncClient | None = None,
) -> dict[str, object]:
    """Query current webhook status and diagnostics from Telegram."""
    api_url = f"{TELEGRAM_API_BASE}/bot{bot_token}/getWebhookInfo"

    own_client = False
    if client is None:
        client = httpx.AsyncClient(timeout=get_token_policy().timeout_s)
        own_client = True

    try:
        resp = await client.get(api_url)
        resp.raise_for_status()
        return resp.json()
    finally:
        if own_client:
            await client.aclose()


# =====================================================================
# CLI DISPATCHER
# =====================================================================
def _build_cli_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for Telegram webhook commands."""
    parser = argparse.ArgumentParser(description="Telegram Webhook Management CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # set_webhook
    set_parser = subparsers.add_parser("set_webhook", help="Set Telegram webhook")
    set_parser.add_argument("--url", required=True, help="Webhook URL")
    set_parser.add_argument("--token", default=settings.TELEGRAM_BOT_TOKEN, help="Bot token")
    set_parser.add_argument("--secret", default=settings.TELEGRAM_WEBHOOK_SECRET, help="Secret token")
    set_parser.add_argument("--drop-pending", action="store_true", help="Drop pending updates")

    # delete_webhook
    del_parser = subparsers.add_parser("delete_webhook", help="Delete Telegram webhook")
    del_parser.add_argument("--token", default=settings.TELEGRAM_BOT_TOKEN, help="Bot token")
    del_parser.add_argument("--drop-pending", action="store_true", help="Drop pending updates")

    # get_webhook_info
    info_parser = subparsers.add_parser("get_webhook_info", help="Get Telegram webhook info")
    info_parser.add_argument("--token", default=settings.TELEGRAM_BOT_TOKEN, help="Bot token")

    return parser


def _cli_set_webhook(args: argparse.Namespace) -> None:
    """Handle CLI set_webhook command."""
    secret = args.secret if args.secret else None
    res = asyncio.run(
        set_webhook(
            args.token,
            args.url,
            secret_token=secret,
            drop_pending_updates=args.drop_pending,
        )
    )
    print("Webhook set:", res)


def _cli_delete_webhook(args: argparse.Namespace) -> None:
    """Handle CLI delete_webhook command."""
    res = asyncio.run(delete_webhook(args.token, drop_pending_updates=args.drop_pending))
    print("Webhook deleted:", res)


def _cli_get_webhook_info(args: argparse.Namespace) -> None:
    """Handle CLI get_webhook_info command."""
    res = asyncio.run(get_webhook_info(args.token))
    print("Webhook info:", res)


CLI_COMMAND_DISPATCH: dict[str, Callable[[argparse.Namespace], None]] = {
    "set_webhook": _cli_set_webhook,
    "delete_webhook": _cli_delete_webhook,
    "get_webhook_info": _cli_get_webhook_info,
}


def _dispatch_cli_command(args: argparse.Namespace) -> None:
    """Route parsed CLI arguments to command handler."""
    handler = CLI_COMMAND_DISPATCH.get(args.command)
    if handler is not None:
        handler(args)


def main() -> None:
    """CLI helper entrypoint for managing Telegram bot webhooks."""
    parser = _build_cli_parser()
    args = parser.parse_args()

    if not args.token:
        print("Error: bot token must be provided via --token or TELEGRAM_BOT_TOKEN env", file=sys.stderr)
        sys.exit(1)

    _dispatch_cli_command(args)


if __name__ == "__main__":
    main()
