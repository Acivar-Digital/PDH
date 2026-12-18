"""Per-chat serialization for concurrent council deliberations."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from pydantic import BaseModel, ConfigDict, PrivateAttr

from council.dag import DeliberationResult

logger = logging.getLogger(__name__)


class ChatDeliberationQueue(BaseModel):
    """Serialize deliberations within each chat without blocking other chats."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    _locks: dict[int, asyncio.Lock] = PrivateAttr(default_factory=dict)

    def is_deliberating(self, chat_id: int) -> bool:
        """Return whether a deliberation currently owns the chat lock."""
        lock = self._locks.get(chat_id)
        if lock is None:
            return False
        return lock.locked()

    async def submit_deliberation(
        self,
        chat_id: int,
        session_id: str,
        topic: str,
        deliberation_func: Callable[[int, str, str], Awaitable[DeliberationResult]],
        on_queued: Callable[[int], Awaitable[None]] | None = None,
    ) -> DeliberationResult:
        """Queue and execute one deliberation, notifying callers when it waits."""
        lock = self._locks.get(chat_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[chat_id] = lock

        if lock.locked():
            if on_queued is None:
                logger.info("Council deliberation queued for chat %s", chat_id)
            else:
                await on_queued(chat_id)

        await lock.acquire()
        try:
            return await deliberation_func(chat_id, session_id, topic)
        finally:
            lock.release()


_CHAT_QUEUE = ChatDeliberationQueue()


def get_chat_queue() -> ChatDeliberationQueue:
    """Return the process-wide per-chat deliberation queue."""
    return _CHAT_QUEUE


__all__ = ["ChatDeliberationQueue", "get_chat_queue"]
