"""Root pytest configuration to enforce zero external network / LLM calls."""

from collections.abc import Generator
from pathlib import Path

import pytest
from pydantic_ai import models


@pytest.fixture(autouse=True)
def disallow_all_model_requests() -> Generator[None, None, None]:
    """Globally disallow real model requests during all tests."""
    original_allow = models.ALLOW_MODEL_REQUESTS
    models.ALLOW_MODEL_REQUESTS = False
    try:
        yield
    finally:
        models.ALLOW_MODEL_REQUESTS = original_allow


@pytest.fixture(autouse=True)
def isolate_sessions_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Globally isolate session persistence artifacts to temporary storage during tests."""
    monkeypatch.setattr("council.memory.SESSIONS_DIR", tmp_path / "sessions")
