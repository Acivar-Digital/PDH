"""Session management for Pydantic Telegram Council.

Tracks active session UUIDs per chat for state continuity and deliberation history.
"""

import uuid

type SessionID = str

_ACTIVE_SESSIONS: dict[int, SessionID] = {}


def create_session(chat_id: int) -> SessionID:
    """Generate and register a new session UUID for the given chat_id."""
    new_id: SessionID = str(uuid.uuid4())
    _ACTIVE_SESSIONS[chat_id] = new_id
    return new_id


def get_session_id(chat_id: int) -> SessionID | None:
    """Retrieve the currently active session UUID for the given chat_id."""
    return _ACTIVE_SESSIONS.get(chat_id)


def get_or_create_session(chat_id: int) -> SessionID:
    """Retrieve the active session UUID or create one if none exists."""
    existing = get_session_id(chat_id)
    if existing is not None:
        return existing
    return create_session(chat_id)


def reset_session(chat_id: int) -> SessionID:
    """Reset and return a fresh session UUID for the given chat_id."""
    return create_session(chat_id)


def clear_all_sessions() -> None:
    """Clear all active sessions (primarily for testing isolation)."""
    _ACTIVE_SESSIONS.clear()
