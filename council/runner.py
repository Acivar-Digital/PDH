"""Execution runner for Council persona deliberation rounds.

Implements single-turn persona execution with deterministic badged replies,
structured turn output validation, and typed agent orchestration.
"""

from __future__ import annotations

import logging
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_ai import AgentRunResult

from council.agents import CouncilAgent, get_council_agent
from council.context import MessageHistory

logger = logging.getLogger(__name__)


class CouncilTurnOutput(BaseModel):
    """Structured output representation for a council deliberation turn."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        validate_assignment=True,
    )

    persona: str = Field(..., min_length=1, description="Council persona identifier")
    round_num: int = Field(default=1, ge=1, description="Deliberation round sequence number")
    content: str = Field(..., min_length=1, description="Deliberation turn content")
    badged_text: str = Field(..., min_length=1, description="Deterministic HTML-badged turn text")
    tokens_used: int = Field(default=0, ge=0, description="Tokens consumed during the turn")

    @model_validator(mode="before")
    @classmethod
    def _unwrap_envelope(cls, data: object) -> object:
        """Airlock: unwrap common outer envelopes before validation."""
        if not isinstance(data, dict):
            return data
        for key in ("data", "payload", "result", "output"):
            inner = data.get(key)
            if isinstance(inner, dict):
                return inner
        return data

    @classmethod
    def build(
        cls,
        persona: str,
        content: str,
        round_num: int = 1,
        tokens_used: int = 0,
    ) -> Self:
        """Construct a validated CouncilTurnOutput with generated badged text."""
        clean_persona = persona.strip()
        if not clean_persona:
            raise ValueError("Persona identifier cannot be empty")
        clean_content = content.strip()
        if not clean_content:
            raise ValueError("Deliberation content cannot be empty")
        if round_num < 1:
            raise ValueError("Round number must be greater than zero")
        badged = format_badged_reply(
            agent_name=clean_persona,
            round_num=round_num,
            content=clean_content,
        )
        return cls(
            persona=clean_persona,
            round_num=round_num,
            content=clean_content,
            badged_text=badged,
            tokens_used=max(0, tokens_used),
        )

    def to_persona_result(self) -> PersonaTurnResult:
        """Convert to PersonaTurnResult representation."""
        return PersonaTurnResult(
            persona=self.persona,
            round_num=self.round_num,
            content=self.content,
            badged_text=self.badged_text,
            tokens_used=self.tokens_used,
        )


class PersonaTurnResult(CouncilTurnOutput):
    """Result of a single persona deliberation turn."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        validate_assignment=True,
    )

    def to_turn_output(self) -> CouncilTurnOutput:
        """Convert to canonical CouncilTurnOutput."""
        return CouncilTurnOutput(
            persona=self.persona,
            round_num=self.round_num,
            content=self.content,
            badged_text=self.badged_text,
            tokens_used=self.tokens_used,
        )


def format_badged_reply(agent_name: str, round_num: int, content: str) -> str:
    """Format an agent response with a deterministic badge [AgentName] R{n}."""
    clean_agent = agent_name.strip()
    if not clean_agent:
        raise ValueError("Agent name cannot be empty")
    if round_num < 1:
        raise ValueError("Round number must be greater than zero")
    clean_content = content.strip()
    return f"<b>[{clean_agent}] R{round_num}</b>\n\n{clean_content}"


def _validate_json_turn_output(raw_json: str) -> CouncilTurnOutput:
    """Parse and validate raw JSON turn output."""
    stripped = raw_json.strip()
    if not stripped:
        raise ValueError("Turn output JSON cannot be empty")
    return CouncilTurnOutput.model_validate_json(stripped)


def validate_turn_output(data: object) -> CouncilTurnOutput:
    """Validate and coerce raw data into a strict CouncilTurnOutput."""
    if isinstance(data, CouncilTurnOutput):
        return data
    if isinstance(data, str):
        return _validate_json_turn_output(data)
    if isinstance(data, dict):
        return CouncilTurnOutput.model_validate(data)
    raise TypeError(f"Unsupported turn output type: {type(data).__name__}")


def _resolve_persona_display(normalized_key: str) -> str:
    """Resolve normalized persona key to official display label."""
    mapping = {
        "creator": "Creator",
        "contrarian": "Contrarian",
        "synthesizer": "Synthesizer",
    }
    return mapping.get(normalized_key, normalized_key.title())


def _extract_total_tokens(result: object) -> int:
    """Safely extract total tokens used from an AgentRunResult or double."""
    usage = getattr(result, "usage", None)
    if usage is None:
        return 0
    total = getattr(usage, "total_tokens", 0)
    if isinstance(total, int) and total > 0:
        return total
    return 0


def _validate_turn_inputs(persona_name: str, prompt: str, round_num: int) -> tuple[str, str]:
    """Validate inputs for turn execution and return normalized key and prompt."""
    clean_prompt = prompt.strip()
    if not clean_prompt:
        raise ValueError("Prompt cannot be empty for deliberation")
    if round_num < 1:
        raise ValueError("Round number must be greater than zero")
    normalized_key = persona_name.strip().lower()
    if not normalized_key:
        raise ValueError("Persona name cannot be empty")
    return normalized_key, clean_prompt


def _extract_turn_output_text(result: object, persona_name: str) -> str:
    """Extract and validate non-empty text from an agent run result."""
    raw_output = getattr(result, "output", None)
    if raw_output is None:
        raise ValueError(f"Persona '{persona_name}' produced empty deliberation output")
    text = str(raw_output).strip()
    if not text:
        raise ValueError(f"Persona '{persona_name}' produced empty deliberation output")
    return text


async def _run_agent_prompt(
    agent: CouncilAgent,
    prompt: str,
    history: MessageHistory | None,
) -> AgentRunResult[str]:
    """Invoke the Council agent with or without message history."""
    if history is not None:
        return await agent.run(prompt, message_history=history)
    return await agent.run(prompt)


async def execute_persona_turn(
    persona_name: str,
    prompt: str,
    round_num: int = 1,
    message_history: MessageHistory | None = None,
) -> CouncilTurnOutput:
    """Execute a single Council persona turn and return structured output."""
    normalized_key, clean_prompt = _validate_turn_inputs(persona_name, prompt, round_num)
    agent = get_council_agent(normalized_key)
    result = await _run_agent_prompt(agent, clean_prompt, message_history)
    output_str = _extract_turn_output_text(result, persona_name)
    display_name = _resolve_persona_display(normalized_key)
    tokens_used = _extract_total_tokens(result)
    return CouncilTurnOutput.build(
        persona=display_name,
        content=output_str,
        round_num=round_num,
        tokens_used=tokens_used,
    )


async def run_creator_turn(prompt: str) -> str:
    """Execute a single Creator persona turn for a user prompt."""
    turn_output = await execute_persona_turn(
        persona_name="creator",
        prompt=prompt,
        round_num=1,
    )
    return turn_output.badged_text


__all__ = [
    "CouncilTurnOutput",
    "PersonaTurnResult",
    "execute_persona_turn",
    "format_badged_reply",
    "run_creator_turn",
    "validate_turn_output",
]
