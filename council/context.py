"""Token and context-budget helpers for council deliberation history."""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field
from pydantic_ai.messages import ModelRequest, ModelResponse, ThinkingPart

from council.memory import TurnTranscriptRecord

type TurnHistoryList = list[TurnTranscriptRecord]
type CouncilMessage = ModelRequest | ModelResponse
type MessageHistory = list[CouncilMessage]


class ContextBudget(BaseModel):
    """Validated token budget for history truncation."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True, frozen=True)

    max_tokens: int = Field(gt=0, description="Maximum token budget, must be positive")


def estimate_tokens(text: str) -> int:
    """Estimate token count for text with a chars//4 starter heuristic."""
    return len(text) // 4


def _take_newest_within_budget(turns: TurnHistoryList, max_tokens: int) -> TurnHistoryList:
    """Collect the newest turns whose estimated cost fits the budget."""
    total = 0
    count = 0
    for turn in reversed(turns):
        cost = estimate_tokens(turn.content)
        if total + cost > max_tokens:
            break
        total += cost
        count += 1
    if count == 0:
        return []
    return turns[len(turns) - count :]


def truncate_history_to_budget(turns: TurnHistoryList, max_tokens: int) -> TurnHistoryList:
    """Keep the newest turns whose estimated tokens fit within max_tokens."""
    budget = ContextBudget(max_tokens=max_tokens)
    if not turns:
        return []
    return _take_newest_within_budget(turns, budget.max_tokens)


def _strip_request(request: ModelRequest) -> ModelRequest:
    """Return a copy of one request with ThinkingPart entries removed."""
    kept = [part for part in request.parts if not isinstance(part, ThinkingPart)]
    return dataclasses.replace(request, parts=kept)


def _strip_response(response: ModelResponse) -> ModelResponse:
    """Return a copy of one response with ThinkingPart entries removed."""
    kept = [part for part in response.parts if not isinstance(part, ThinkingPart)]
    return dataclasses.replace(response, parts=kept)


def _strip_message(message: CouncilMessage) -> CouncilMessage:
    """Strip thinking parts from one request or response message."""
    if isinstance(message, ModelResponse):
        return _strip_response(message)
    return _strip_request(message)


def filter_thinking_parts(requests: Sequence[CouncilMessage], include_reasoning: bool) -> MessageHistory:
    """Filter ThinkingPart entries unless reasoning output is requested."""
    if include_reasoning:
        return list(requests)
    if not requests:
        return []
    return [_strip_message(message) for message in requests]


__all__ = [
    "ContextBudget",
    "CouncilMessage",
    "MessageHistory",
    "TurnHistoryList",
    "estimate_tokens",
    "filter_thinking_parts",
    "truncate_history_to_budget",
]
