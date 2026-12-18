"""Declarative tool implementations for Council personas."""

from collections.abc import Awaitable, Callable
from typing import Annotated

import httpx
from pydantic import BaseModel, ConfigDict, Field
from pydantic_ai.tools import Tool

from core.config import settings

type ToolCallable = Callable[[str], str] | Callable[[str], Awaitable[str]]


class CouncilInspectionState(BaseModel):
    """Current declarative tool state inspected by a Council agent."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True, frozen=True)

    target: str = Field(min_length=1, description="Inspected target identifier")
    state: str = Field(min_length=1, description="Operational state of target")
    available_tools: list[str] = Field(min_length=1, description="List of available tools")


def state_inspect_tool(
    target: Annotated[
        str,
        Field(
            min_length=1,
            description="Target persona or component to inspect declarative state",
            examples=["creator"],
        ),
    ],
) -> str:
    """Return the current Council inspection state for a target."""
    normalized_target = target.strip()
    if not normalized_target:
        raise ValueError("Inspection target cannot be empty")
    state = CouncilInspectionState(
        target=normalized_target,
        state="active",
        available_tools=sorted(TOOL_REGISTRY),
    )
    return state.model_dump_json()


# =====================================================================
# Google Search Grounding Tool via LiteRouter (gemini-3.5-flash-lite)
# =====================================================================


def _build_search_payload(query: str) -> dict[str, object]:
    """Construct Google Search Grounding payload for LiteRouter."""
    return {
        "contents": [{"parts": [{"text": query}]}],
        "tools": [{"google_search": {}}],
    }


def _format_source_chunk(chunk: object) -> str | None:
    """Format a single grounding chunk into a markdown citation."""
    if not isinstance(chunk, dict):
        return None
    web = chunk.get("web")
    if not isinstance(web, dict):
        return None
    title = str(web.get("title", "")).strip()
    uri = str(web.get("uri", "")).strip()
    if not uri:
        return None
    header = title if title else uri
    return f"- {header}: {uri}"


def _extract_grounding_citations(grounding: object) -> list[str]:
    """Extract and format citation links from groundingMetadata."""
    if not isinstance(grounding, dict):
        return []
    chunks = grounding.get("groundingChunks")
    if not isinstance(chunks, list):
        return []
    sources: list[str] = []
    for chunk in chunks:
        formatted = _format_source_chunk(chunk)
        if formatted is not None:
            sources.append(formatted)
    return sources


def _extract_part_text(part: object) -> str:
    """Extract text from a single part object."""
    if isinstance(part, dict) and "text" in part:
        return str(part["text"])
    return ""


def _extract_candidate_parts(candidate: object) -> list[object]:
    """Extract content parts list from a candidate dictionary."""
    if not isinstance(candidate, dict):
        raise ValueError("Invalid candidate: expected dict")
    content = candidate.get("content")
    if not isinstance(content, dict):
        raise ValueError("Invalid candidate: missing content")
    parts = content.get("parts")
    if not isinstance(parts, list):
        raise ValueError("Invalid candidate: missing parts")
    return parts


def _extract_candidate_text(candidate: object) -> str:
    """Extract concatenated text parts from a Gemini candidate."""
    parts = _extract_candidate_parts(candidate)
    answer = "".join(_extract_part_text(p) for p in parts).strip()
    if not answer:
        raise ValueError("Gemini returned empty candidate text")
    return answer


def _format_search_output(answer_text: str, citations: list[str]) -> str:
    """Format final answer with citations if present."""
    if not citations:
        return answer_text
    sources_block = "\n".join(citations)
    return f"{answer_text}\n\nSources:\n{sources_block}"


def _extract_first_candidate(data: object) -> dict[str, object]:
    """Validate LiteRouter response payload and return first candidate dict."""
    if not isinstance(data, dict):
        raise ValueError("Invalid response payload from LiteRouter search")
    candidates = data.get("candidates")
    if not isinstance(candidates, list) or len(candidates) == 0:
        raise ValueError("LiteRouter Gemini search returned no candidate responses")
    first = candidates[0]
    if not isinstance(first, dict):
        raise ValueError("First candidate must be a dict")
    return first


async def _post_search_request(payload: dict[str, object]) -> object:
    """Execute async HTTP request to LiteRouter search endpoint."""
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {settings.LITEROUTER_SEARCH_DIRECTIVE}",
    }
    async with httpx.AsyncClient(timeout=settings.LITEROUTER_SEARCH_TIMEOUT_SECONDS) as client:
        res = await client.post(
            settings.LITEROUTER_SEARCH_URL,
            json=payload,
            headers=headers,
        )
        res.raise_for_status()
        return res.json()


async def gemini_web_search_tool(
    query: Annotated[
        str,
        Field(
            min_length=2,
            max_length=500,
            description="Specific query to search on Google via live web grounding.",
        ),
    ],
) -> str:
    """Execute live web search using Gemini 3.5 Flash Lite via LiteRouter."""
    clean_query = query.strip()
    if not clean_query:
        raise ValueError("Search query cannot be empty")

    payload = _build_search_payload(clean_query)
    data = await _post_search_request(payload)
    first_candidate = _extract_first_candidate(data)
    answer_text = _extract_candidate_text(first_candidate)
    citations = _extract_grounding_citations(first_candidate.get("groundingMetadata"))
    return _format_search_output(answer_text, citations)


# =====================================================================
# Instantiated Pydantic AI Tools & Registries
# =====================================================================

state_inspect_tool_instance: Tool[object] = Tool(
    state_inspect_tool,
    name="state_inspect",
    description="Inspect operational and declarative state of a Council target.",
)

web_search_tool: Tool[object] = Tool(
    gemini_web_search_tool,
    name="web_search",
    description="Search the live web using Gemini 3.5 Flash Lite with Google Search Grounding.",
)

TOOL_REGISTRY: dict[str, ToolCallable] = {
    "state_inspect": state_inspect_tool,
    "web_search": gemini_web_search_tool,
}

INSTANTIATED_TOOLS: dict[str, Tool[object]] = {
    "state_inspect": state_inspect_tool_instance,
    "web_search": web_search_tool,
}


def get_registered_tool(name: str) -> ToolCallable:
    """Resolve a registered Council tool callable by name."""
    tool = TOOL_REGISTRY.get(name.strip())
    if tool is None:
        raise KeyError(f"Unknown Council tool: {name}")
    return tool


def get_tool_instance(name: str) -> Tool[object]:
    """Resolve an instantiated Pydantic AI Tool by name."""
    tool = INSTANTIATED_TOOLS.get(name.strip())
    if tool is None:
        raise KeyError(f"Unknown Council tool instance: {name}")
    return tool


__all__ = [
    "CouncilInspectionState",
    "INSTANTIATED_TOOLS",
    "TOOL_REGISTRY",
    "ToolCallable",
    "gemini_web_search_tool",
    "get_registered_tool",
    "get_tool_instance",
    "state_inspect_tool",
    "state_inspect_tool_instance",
    "web_search_tool",
]
