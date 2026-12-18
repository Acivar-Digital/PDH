"""Shared pytest fixtures and test helpers for the guard test suite."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import BaseModel, ConfigDict

type TempFileWriter = Callable[[str, str], Path]


class SampleCodeSnippets(BaseModel):
    """Pydantic model holding sample code snippets for guardrail testing."""

    model_config = ConfigDict(extra="forbid")

    clean_file: str
    dirty_style: str
    dirty_async: str
    dirty_banned: str
    dirty_complexity: str
    dirty_pydantic: str
    dirty_airlock: str
    dirty_any_types: str


@pytest.fixture
def create_temp_file(tmp_path: Path) -> TempFileWriter:
    """Fixture returning a factory function to write code strings to temporary Python files."""

    def _writer(code: str, filename: str = "temp_module.py") -> Path:
        target_path = tmp_path / filename
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(code, encoding="utf-8")
        return target_path

    return _writer


@pytest.fixture
def sample_snippets() -> SampleCodeSnippets:
    """Fixture providing standardized clean and dirty code snippets for pipeline tests."""
    clean = '''"""Clean sample module adhering to all repository guardrails."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class UserModel(BaseModel):
    """Clean Pydantic user model."""

    model_config = ConfigDict(extra="forbid")
    user_id: int
    username: str


def compute_total(values: list[int]) -> int:
    """Compute sum of integers."""
    total: int = 0
    for v in values:
        total += v
    return total
'''

    dirty_style = '''"""Module with bad style violations."""

def bad_func(items: list[int] = []) -> None:
    try:
        f = open("unsafe.txt")
        content = f.read()
    except:
        pass
'''

    dirty_async = '''"""Module with sync blocking calls in async function."""

import time

async def async_worker() -> None:
    time.sleep(1)
'''

    dirty_banned = '''"""Module importing from banned legacy packages."""

import src.config.config
from pydantic import BaseModel

class M(BaseModel):
    x: int = 1
'''

    dirty_complexity = '''"""Module with deep nesting and high CC."""

def complex_nested(a: int, b: int, c: int, d: int) -> int:
    if a > 0:
        for i in range(b):
            while c > 0:
                if d > 0:
                    return i + c + d
    return 0
'''

    dirty_pydantic = '''"""Module with non-Pydantic raw classes."""

class RawPerson:
    def __init__(self, name: str) -> None:
        self.name = name
'''

    dirty_airlock = '''"""Module with telegram leak in engine."""

import telegram
from pydantic import BaseModel

class LeakModel(BaseModel):
    pass
'''

    dirty_any_types = '''"""Module with Any types and unannotated arguments."""

from typing import Any

def process_data(payload: Any, extra) -> Any:
    return payload
'''

    return SampleCodeSnippets(
        clean_file=clean,
        dirty_style=dirty_style,
        dirty_async=dirty_async,
        dirty_banned=dirty_banned,
        dirty_complexity=dirty_complexity,
        dirty_pydantic=dirty_pydantic,
        dirty_airlock=dirty_airlock,
        dirty_any_types=dirty_any_types,
    )
