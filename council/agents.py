"""Council persona agent factory with declarative tool attachment."""

from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIChatModel

from core.config import PersonaConfig, load_personas_config
from core.controls import CONTROL_SHEET
from council.tools import get_tool_instance

type CouncilAgent = Agent[object, str]

_PERSONAS_CONFIG = load_personas_config()

_MODEL_ALIAS_TO_CONTROL: dict[str, str] = {
    "MODEL_CREATOR": "creator_model",
    "MODEL_CONTRARIAN": "contrarian_model",
    "MODEL_SYNTHESIZER": "synthesizer_model",
}

_PERSONA_BADGES: dict[str, str] = {
    "creator": "🏛️ [Council • Creator]",
    "contrarian": "⚖️ [Council • Contrarian]",
    "synthesizer": "✨ [Council • Synthesizer]",
}


def _normalize_persona_name(persona_name: str) -> str:
    """Normalize and validate a persona lookup key."""
    normalized = persona_name.strip().lower()
    if not normalized:
        raise ValueError("Persona name cannot be empty")
    return normalized


def _resolve_persona_model(persona: PersonaConfig) -> OpenAIChatModel:
    """Resolve a persona model alias through the centralized control sheet."""
    control_name = _MODEL_ALIAS_TO_CONTROL.get(persona.model_alias)
    if control_name is None:
        raise KeyError(f"Unknown model alias: {persona.model_alias}")
    return getattr(CONTROL_SHEET, control_name)


def _build_agent(persona_key: str, persona: PersonaConfig) -> CouncilAgent:
    """Build one persona agent from its declarative configuration."""
    tools = [get_tool_instance(name) for name in persona.tools]
    return Agent(
        model=_resolve_persona_model(persona),
        system_prompt=persona.system_instruction,
        name=persona.name,
        description=persona.role,
        tools=tools,
    )


def build_council_agents() -> dict[str, CouncilAgent]:
    """Build all Council agents declared in personas.yaml."""
    return {persona_key: _build_agent(persona_key, persona) for persona_key, persona in _PERSONAS_CONFIG.items()}


def _lookup_persona(persona_name: str) -> PersonaConfig:
    """Normalize a persona key and return its validated configuration."""
    normalized = _normalize_persona_name(persona_name)
    persona = _PERSONAS_CONFIG.get(normalized)
    if persona is None:
        raise KeyError(f"Unknown Council persona: {normalized}")
    return persona


def get_persona_tools(persona_name: str) -> list[str]:
    """Return the declarative tool names assigned to a persona."""
    return list(_lookup_persona(persona_name).tools)


def get_persona_reasoning(persona_name: str) -> bool:
    """Return whether a persona keeps reasoning (ThinkingPart) content."""
    return _lookup_persona(persona_name).include_reasoning


COUNCIL_AGENTS: dict[str, CouncilAgent] = build_council_agents()

creator_agent: CouncilAgent = COUNCIL_AGENTS["creator"]
contrarian_agent: CouncilAgent = COUNCIL_AGENTS["contrarian"]
synthesizer_agent: CouncilAgent = COUNCIL_AGENTS["synthesizer"]

PERSONA_BADGES: dict[str, str] = {persona_key: _PERSONA_BADGES[persona_key] for persona_key in COUNCIL_AGENTS}


def get_council_agent(persona_name: str) -> CouncilAgent:
    """Retrieve the cached Agent instance for a declared Council persona."""
    normalized = _normalize_persona_name(persona_name)
    agent = COUNCIL_AGENTS.get(normalized)
    if agent is None:
        raise KeyError(f"Unknown Council persona: {normalized}")
    return agent


__all__ = [
    "COUNCIL_AGENTS",
    "PERSONA_BADGES",
    "CouncilAgent",
    "build_council_agents",
    "contrarian_agent",
    "creator_agent",
    "get_council_agent",
    "get_persona_reasoning",
    "get_persona_tools",
    "synthesizer_agent",
]
