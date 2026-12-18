"""Unit tests for guard.rules.strict_schema (Pydantic schema strictness and extra='forbid' enforcement)."""

from __future__ import annotations

from pathlib import Path

from guard.rules.base import DiagnosticFinding
from guard.rules.strict_schema import (
    check_strict_schema,
    scan_source,
)


def test_strict_model_with_extra_forbid_passes() -> None:
    """Verify BaseModel with model_config = ConfigDict(extra='forbid') passes cleanly."""
    code = """
from pydantic import BaseModel, ConfigDict

class UserProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    age: int
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 0


def _assert_finding_fields(f: DiagnosticFinding) -> None:
    assert f.rule_id == "STRICT_SCHEMA"
    assert f.symbol == "LazyPayload"
    assert "extra='ignore'" in f.what


def _assert_finding_guidance(f: DiagnosticFinding) -> None:
    assert "calculation data integrity" in f.why
    assert 'model_config = ConfigDict(extra="forbid")' in f.how


def test_model_with_extra_ignore_flagged() -> None:
    """Verify BaseModel with extra='ignore' is flagged as schema violation."""
    code = """
from pydantic import BaseModel, ConfigDict

class LazyPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    raw_data: str
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_finding_fields(findings[0])
    _assert_finding_guidance(findings[0])


def _assert_formatted_header_and_what(v: str) -> None:
    assert "test.py:4: [STRICT_SCHEMA] LazyPayload" in v
    assert "• WHAT: Pydantic model 'LazyPayload' specifies extra='ignore'." in v


def _assert_formatted_why_how_code(v: str) -> None:
    assert "• WHY:  In BaziForecaster, extra='ignore' or extra='allow'" in v
    assert "• HOW:  Add or update the model configuration" in v
    assert "• CODE:\n    class LazyPayload(BaseModel):" in v


def test_model_with_extra_ignore_message_format() -> None:
    """Verify violation output format for extra='ignore'."""
    code = """
from pydantic import BaseModel, ConfigDict

class LazyPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    raw_data: str
"""
    violations = check_strict_schema("test.py", source=code)
    assert len(violations) == 1
    _assert_formatted_header_and_what(violations[0])
    _assert_formatted_why_how_code(violations[0])


def test_model_with_extra_allow_flagged() -> None:
    """Verify BaseModel with extra='allow' is flagged as schema violation."""
    code = """
from pydantic import BaseModel, ConfigDict

class LooseModel(BaseModel):
    model_config = ConfigDict(extra='allow')

    title: str
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    f = findings[0]
    assert f.rule_id == "STRICT_SCHEMA"
    assert f.symbol == "LooseModel"
    assert "extra='allow'" in f.what


def test_missing_model_config_flagged() -> None:
    """Verify BaseModel missing model_config is flagged."""
    code = """
from pydantic import BaseModel

class UnconfiguredModel(BaseModel):
    title: str
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    f = findings[0]
    assert f.rule_id == "STRICT_SCHEMA"
    assert f.symbol == "UnconfiguredModel"
    assert "missing explicit model_config = ConfigDict(extra='forbid')" in f.what


def test_model_config_without_extra_forbid_flagged() -> None:
    """Verify model_config lacking extra='forbid' is flagged."""
    code = """
from pydantic import BaseModel, ConfigDict

class IncompleteModel(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    title: str
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    f = findings[0]
    assert f.rule_id == "STRICT_SCHEMA"
    assert f.symbol == "IncompleteModel"
    assert "missing explicit model_config = ConfigDict(extra='forbid')" in f.what


def test_v1_config_class_extra_ignore_flagged() -> None:
    """Verify legacy class Config with extra='ignore' is flagged."""
    code = """
from pydantic import BaseModel

class LegacyModel(BaseModel):
    class Config:
        extra = "ignore"

    value: int
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    f = findings[0]
    assert f.rule_id == "STRICT_SCHEMA"
    assert f.symbol == "LegacyModel"
    assert "extra='ignore'" in f.what


def test_v1_config_class_extra_forbid_passes() -> None:
    """Verify legacy class Config with extra='forbid' passes."""
    code = """
from pydantic import BaseModel

class LegacyStrictModel(BaseModel):
    class Config:
        extra = "forbid"

    value: int
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 0


def test_non_pydantic_classes_exempt() -> None:
    """Verify Enums, Exceptions, and standard classes are exempt."""
    code = """
from enum import Enum

class Color(str, Enum):
    RED = "red"
    BLUE = "blue"

class CustomError(Exception):
    pass

class Helper:
    def execute(self) -> None:
        pass
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 0


def test_file_scan_with_tmp_path(tmp_path: Path) -> None:
    """Verify check_strict_schema works when reading directly from file path on disk."""
    clean_file = tmp_path / "clean_model.py"
    clean_file.write_text(
        "from pydantic import BaseModel, ConfigDict\n\n"
        "class Valid(BaseModel):\n"
        "    model_config = ConfigDict(extra='forbid')\n"
        "    val: int\n",
        encoding="utf-8",
    )
    violations = check_strict_schema(clean_file)
    assert len(violations) == 0

    bad_file = tmp_path / "bad_model.py"
    bad_file.write_text(
        "from pydantic import BaseModel, ConfigDict\n\n"
        "class Invalid(BaseModel):\n"
        "    model_config = ConfigDict(extra='ignore')\n"
        "    val: int\n",
        encoding="utf-8",
    )
    bad_violations = check_strict_schema(bad_file)
    assert len(bad_violations) == 1
    assert "[STRICT_SCHEMA] Invalid" in bad_violations[0]


def test_directory_scan(tmp_path: Path) -> None:
    """Verify check_strict_schema scans all python files in a directory."""
    pkg_dir = tmp_path / "pkg"
    pkg_dir.mkdir()
    f1 = pkg_dir / "clean.py"
    f1.write_text(
        "from pydantic import BaseModel, ConfigDict\n\n"
        "class Valid(BaseModel):\n"
        "    model_config = ConfigDict(extra='forbid')\n",
        encoding="utf-8",
    )
    f2 = pkg_dir / "bad.py"
    f2.write_text(
        "from pydantic import BaseModel, ConfigDict\n\n"
        "class Invalid(BaseModel):\n"
        "    model_config = ConfigDict(extra='ignore')\n",
        encoding="utf-8",
    )
    violations = check_strict_schema(pkg_dir)
    assert len(violations) == 1
    assert "[STRICT_SCHEMA] Invalid" in violations[0]


def test_nonexistent_file_handling() -> None:
    """Verify check_strict_schema returns descriptive error for nonexistent files."""
    violations = check_strict_schema("nonexistent_path_12345.py")
    assert len(violations) == 1
    assert "File not found" in violations[0]
