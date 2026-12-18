"""Unit tests for the declarative Council tool registry, agent factory, and TestModel mocking."""

import json
from collections.abc import Generator

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic_ai import Agent, capture_run_messages, models
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.models.test import TestModel
from pydantic_ai.tools import Tool
from pydantic_ai.toolsets import FunctionToolset

from core.config import PersonaConfig, load_personas_config
from core.controls import CONTROL_SHEET
from council.agents import (
    COUNCIL_AGENTS,
    CouncilAgent,
    build_council_agents,
    get_council_agent,
    get_persona_tools,
)
from council.tools import TOOL_REGISTRY, state_inspect_tool

EXPECTED_TOOLS: dict[str, list[str]] = {
    "creator": ["state_inspect", "web_search"],
    "contrarian": ["state_inspect", "web_search"],
    "synthesizer": ["state_inspect", "web_search"],
}


class PersonaEvalReport(BaseModel):
    """Structured output schema used for agent testing."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    persona: str
    verdict: str
    confidence: float


@pytest.fixture(autouse=True)
def enforce_zero_network_calls() -> Generator[None, None, None]:
    """Globally disallow real model requests during all agent tests."""
    original_allow = models.ALLOW_MODEL_REQUESTS
    models.ALLOW_MODEL_REQUESTS = False
    try:
        yield
    finally:
        models.ALLOW_MODEL_REQUESTS = original_allow


def _registered_tool_names(agent: CouncilAgent) -> list[str]:
    """Read the registered function-tool names from an Agent."""
    if not agent.toolsets:
        raise AssertionError("Agent has no registered toolsets")
    toolset = agent.toolsets[0]
    if not isinstance(toolset, FunctionToolset):
        raise AssertionError(f"Expected FunctionToolset, got {type(toolset).__name__}")
    return sorted(toolset.tools)


def _assert_agent_metadata(agent: CouncilAgent, persona: PersonaConfig) -> None:
    """Assert agent name and role match persona configuration."""
    assert (agent.name, agent.description) == (persona.name, persona.role)


def _assert_agent_wiring(persona_key: str, agent: CouncilAgent, persona: PersonaConfig) -> None:
    """Assert agent model, system prompt, and tools match persona configuration."""
    expected_model = getattr(CONTROL_SHEET, f"{persona_key}_model")
    assert agent.model is expected_model
    assert agent._system_prompts == (persona.system_instruction,)
    assert _registered_tool_names(agent) == EXPECTED_TOOLS[persona_key]


def _assert_agent_contract(persona_key: str, agent: CouncilAgent, persona: PersonaConfig) -> None:
    """Assert one persona's model, instruction, identity, and tool contract."""
    _assert_agent_metadata(agent, persona)
    _assert_agent_wiring(persona_key, agent, persona)


def test_tool_registry_contains_declarative_tools() -> None:
    """The registry exposes exactly the tools referenced by personas.yaml."""
    assert set(TOOL_REGISTRY) == {"state_inspect", "web_search"}
    assert callable(TOOL_REGISTRY["state_inspect"])
    assert callable(TOOL_REGISTRY["web_search"])


def test_state_inspect_tool_returns_current_state() -> None:
    """State inspection reports the target and the active registry."""
    expected = {
        "target": "creator",
        "state": "active",
        "available_tools": ["state_inspect", "web_search"],
    }
    assert json.loads(state_inspect_tool("creator")) == expected


def test_state_inspect_tool_rejects_empty_target() -> None:
    """State inspection fails loudly for an empty target."""
    with pytest.raises(ValueError, match="Inspection target cannot be empty"):
        state_inspect_tool("  ")


def test_web_search_tool_instance_resolution() -> None:
    """The tool instance registry resolves web_search and state_inspect as Pydantic AI Tool instances."""
    from council.tools import INSTANTIATED_TOOLS, get_tool_instance, web_search_tool

    assert get_tool_instance("web_search") is web_search_tool
    assert web_search_tool.name == "web_search"
    assert "state_inspect" in INSTANTIATED_TOOLS
    assert "web_search" in INSTANTIATED_TOOLS

    with pytest.raises(KeyError, match="Unknown Council tool instance"):
        get_tool_instance("nonexistent_tool")


@pytest.mark.asyncio
async def test_gemini_web_search_tool_rejects_empty_query() -> None:
    """Web search tool rejects blank or whitespace query immediately."""
    from council.tools import gemini_web_search_tool

    with pytest.raises(ValueError, match="Search query cannot be empty"):
        await gemini_web_search_tool("   ")


def test_build_council_agents_uses_persona_configuration() -> None:
    """Every YAML persona becomes an Agent with its configured model and tools."""
    built_agents = build_council_agents()
    personas = load_personas_config()

    assert set(built_agents) == {"creator", "contrarian", "synthesizer"}
    for persona_key, agent in built_agents.items():
        _assert_agent_contract(persona_key, agent, personas[persona_key])


def test_build_council_agents_attaches_only_declared_tools() -> None:
    """Tool attachment is declarative rather than a shared all-tools set."""
    built_agents = build_council_agents()

    assert _registered_tool_names(built_agents["creator"]) == ["state_inspect", "web_search"]
    assert _registered_tool_names(built_agents["contrarian"]) == ["state_inspect", "web_search"]
    assert _registered_tool_names(built_agents["synthesizer"]) == ["state_inspect", "web_search"]


def test_get_persona_tools_returns_defensive_lists() -> None:
    """Persona tool lookups preserve YAML order and cannot mutate configuration."""
    creator_tools = get_persona_tools("creator")
    creator_tools.append("unexpected")

    assert creator_tools == ["state_inspect", "web_search", "unexpected"]
    assert get_persona_tools("creator") == EXPECTED_TOOLS["creator"]
    assert get_persona_tools(" SYNTHESIZER ") == ["state_inspect", "web_search"]


def test_get_council_agent_returns_cached_declared_agent() -> None:
    """Normalized lookups return the factory's cached persona Agent."""
    cached_agent = get_council_agent(" CREATOR ")
    rebuilt_agent = build_council_agents()["creator"]

    assert cached_agent is COUNCIL_AGENTS["creator"]
    assert (cached_agent.name, cached_agent.model) == (rebuilt_agent.name, rebuilt_agent.model)
    assert _registered_tool_names(cached_agent) == _registered_tool_names(rebuilt_agent)


def test_get_council_agent_rejects_unknown_persona() -> None:
    """Unknown personas fail loudly rather than falling back to a default model."""
    with pytest.raises(KeyError, match="Unknown Council persona"):
        get_council_agent("unknown")


def test_registered_tool_can_execute_through_pydantic_ai() -> None:
    """A Tool built from the registry function executes through Pydantic AI."""
    agent: Agent[None, str] = Agent(
        model=TestModel(call_tools=["state_inspect"]),
        tools=[Tool(state_inspect_tool, name="state_inspect")],
    )

    result = agent.run_sync("Inspect state for creator")
    outer_payload = json.loads(result.output)
    state_payload = json.loads(outer_payload["state_inspect"])

    assert state_payload["target"] == "creator"


def test_unmocked_agent_fails_when_network_disallowed() -> None:
    """Real network calls are strictly blocked when ALLOW_MODEL_REQUESTS is False."""
    agent = get_council_agent("creator")
    with pytest.raises(RuntimeError, match="Model requests are not allowed"):
        agent.run_sync("Attempt live call without mock")


def test_council_agent_override_with_test_model() -> None:
    """Council agents support deterministic execution via agent.override(model=TestModel(...))."""
    agent = get_council_agent("synthesizer")
    with agent.override(model=TestModel(custom_output_text="Deterministic synthesis complete")):
        result = agent.run_sync("Synthesize findings")
    assert result.output == "Deterministic synthesis complete"


def test_council_agent_state_inspect_tool_execution() -> None:
    """Council agent executes state_inspect tool deterministically with TestModel."""
    agent = get_council_agent("creator")
    with agent.override(model=TestModel(call_tools=["state_inspect"])):
        result = agent.run_sync("inspect state")
    outer_payload = json.loads(result.output)
    inspect_payload = json.loads(outer_payload["state_inspect"])
    assert inspect_payload["target"] == "creator"
    assert inspect_payload["state"] == "active"


def test_capture_run_messages_with_test_model() -> None:
    """Agent run messages are captured deterministically during execution."""
    agent = get_council_agent("creator")
    test_model = TestModel(custom_output_text="Deliberation draft")
    with agent.override(model=test_model), capture_run_messages() as messages:
        result = agent.run_sync("Deliberate proposal")
    assert result.output == "Deliberation draft"
    assert len(messages) >= 2


def test_structured_output_with_test_model() -> None:
    """Test structured output validation using TestModel and custom output args."""
    agent: Agent[None, PersonaEvalReport] = Agent(
        model=TestModel(
            custom_output_args={
                "persona": "creator",
                "verdict": "innovative",
                "confidence": 0.95,
            }
        ),
        output_type=PersonaEvalReport,
    )
    result = agent.run_sync("Evaluate design")
    expected = PersonaEvalReport(
        persona="creator",
        verdict="innovative",
        confidence=0.95,
    )
    assert result.output == expected


def test_structured_output_validation_failure_loud() -> None:
    """Malformed structured output args fail fast and loud when retries are exceeded."""
    agent: Agent[None, PersonaEvalReport] = Agent(
        model=TestModel(
            custom_output_args={
                "persona": "creator",
            }
        ),
        output_type=PersonaEvalReport,
    )
    with pytest.raises(UnexpectedModelBehavior, match="Exceeded maximum output retries"):
        agent.run_sync("Evaluate incomplete data")


def test_persona_eval_report_rejects_extra_fields() -> None:
    """Helper model strictly forbids extra fields per model_config."""
    raw_payload = '{"persona": "creator", "verdict": "innovative", "confidence": 0.95, "extra": "forbidden"}'
    with pytest.raises(ValidationError):
        PersonaEvalReport.model_validate_json(raw_payload)
