"""Audit connectivity, latency, and readiness for all configured models in CONTROL_SHEET.

Patterned directly after baziforecaster/admin/controls/test_model_readiness.py.
Usage:
    uv run python -m core.test_model_readiness
"""

import asyncio
import sys
import time
from collections.abc import Coroutine
from typing import Any

from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIChatModel

from core.controls import CONTROL_SHEET

# ANSI color codes
GREEN = "\033[92m"
RED = "\033[91m"
BOLD = "\033[1m"
RESET = "\033[0m"

PRODUCTION_ROLES: set[str] = {
    "creator_model",
    "contrarian_model",
    "synthesizer_model",
    "default_model",
    "web_search_model",
}


async def test_role_readiness(role: str, model: OpenAIChatModel) -> bool:
    """Test readiness of a model facade by executing a minimal ping-pong prompt."""
    success = False
    model_name = getattr(model, "model_name", str(model))
    try:
        agent = Agent(model, instructions="Respond with exactly the word 'PONG'.")
        start_time = time.time()
        res = await agent.run("PING")
        latency = time.time() - start_time
        response_text = str(res.output).strip()
        print(
            f"| {role:<20} | {model_name:<30} | {GREEN}[READY]{RESET} | Latency: {latency:.2f}s | Response: '{response_text}'"
        )
        success = True
    except Exception as exc:
        print(f"| {role:<20} | {model_name:<30} | {RED}[FAILED]{RESET} | Error: {exc}")
    return success


def _print_header() -> None:
    print("=" * 90)
    print(f"      🏛️  {BOLD}Pydantic Telegram Council (PTC) Model Readiness Audit{RESET}  🏛️")
    print("=" * 90)
    print(f"| {'Role':<20} | {'Model Mapped':<30} | {'Status':<7} | Details")
    print("-" * 90)


def _print_footer(all_ok: bool) -> None:
    print("=" * 90)
    if all_ok:
        print(f"\n{GREEN}🎉 All Council model facades are ONLINE, RESPONDING, and ready!{RESET}")
    else:
        print(f"\n{RED}❌ Model readiness audit failed. Check connection errors above.{RESET}")


def _collect_tasks() -> list[Coroutine[Any, Any, bool]]:
    tasks: list[Coroutine[Any, Any, bool]] = []
    for role, model in CONTROL_SHEET:
        if role in PRODUCTION_ROLES and isinstance(model, OpenAIChatModel):
            tasks.append(test_role_readiness(role, model))
    return tasks


async def run_audit() -> bool:
    _print_header()
    tasks = _collect_tasks()
    results = await asyncio.gather(*tasks)
    all_ok = all(results)
    _print_footer(all_ok)
    return all_ok


def main() -> None:
    all_ok = asyncio.run(run_audit())
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
