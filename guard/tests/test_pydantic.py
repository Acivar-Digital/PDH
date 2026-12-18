"""Unit tests for guard.rules.pydantic_compliance (100% Pydantic compliance gate)."""

from __future__ import annotations

from pathlib import Path

from guard.rules.base import DiagnosticFinding
from guard.rules.pydantic_compliance import (
    NonPydanticClass,
    PydanticScanSummary,
    check_file_pydantic,
    check_pydantic_compliance,
    scan_pydantic_compliance,
    scan_source,
)


def _assert_finding_fields(f: DiagnosticFinding) -> None:
    assert isinstance(f, DiagnosticFinding)
    assert f.rule_id == "PYDANTIC_COMPLIANCE"
    assert f.symbol == "RawUserProfile"
    assert f.line == 2


def _assert_finding_tripartite(f: DiagnosticFinding) -> None:
    expected_what = (
        "Class 'RawUserProfile' does not inherit from a recognized Pydantic base "
        "(BaseModel, BaseSettings) or exempt in-code base (Enum, Exception, ABC, Protocol, etc.)"
    )
    expected_why = (
        "All domain objects and data structures must inherit from Pydantic models "
        "to guarantee strict schema validation, type safety, and serialization. "
        "Unvalidated plain Python classes are banned in active code."
    )
    expected_how = (
        '1. Inherit from BaseModel and add model_config = ConfigDict(extra="forbid")\n'
        "2. If representing fixed constants, inherit from Enum (class RawUserProfile(str, Enum))\n"
        "3. If an abstract interface, inherit from abc.ABC."
    )
    assert f.what == expected_what
    assert f.why == expected_why
    assert f.how == expected_how
    assert f.code_snippet == "class RawUserProfile:"


def _assert_finding_diagnostic_string(f: DiagnosticFinding) -> None:
    diag = f.format_diagnostic()
    assert "models.py:2: [PYDANTIC_COMPLIANCE] RawUserProfile" in diag
    assert "• WHAT:" in diag
    assert "• WHY:" in diag
    assert "• HOW:" in diag


def test_raw_class_is_non_compliant() -> None:
    """Verify standard Python class without Pydantic inheritance is flagged with DiagnosticFinding."""
    code = """
class RawUserProfile:
    name: str
    age: int
"""
    findings = scan_source(code, "models.py")
    assert len(findings) == 1
    _assert_finding_fields(findings[0])
    _assert_finding_tripartite(findings[0])
    _assert_finding_diagnostic_string(findings[0])


def test_pydantic_base_model_compliant() -> None:
    """Verify class inheriting from BaseModel is compliant."""
    code = """
from pydantic import BaseModel

class CleanUserProfile(BaseModel):
    name: str
    age: int
"""
    findings = scan_source(code, "models.py")
    assert len(findings) == 0


def test_pydantic_root_model_compliant() -> None:
    """Verify class inheriting from RootModel is compliant."""
    code = """
from pydantic import RootModel

class Scores(RootModel[list[int]]):
    pass
"""
    findings = scan_source(code, "models.py")
    assert len(findings) == 0


def test_allowed_enums_and_exceptions_compliant() -> None:
    """Verify Enum, StrEnum, Exception, and NodeVisitor classes are permitted."""
    code = """
import ast
from enum import Enum, StrEnum
from abc import ABC
from typing import Protocol
import unittest
from opentelemetry.sdk.trace import SpanProcessor

class Status(StrEnum):
    ACTIVE = "active"

class Priority(Enum):
    HIGH = 1

class CustomError(Exception):
    pass

class MyVisitor(ast.NodeVisitor):
    pass

class MyTransformer(ast.NodeTransformer):
    pass

class BaseSqlModel(DeclarativeBase):
    pass

class CustomSqlModel(Base):
    pass

class AbstractHandler(ABC):
    pass

class GreeterProto(Protocol):
    pass

class MyTestCase(unittest.TestCase):
    pass

class MyAsyncTestCase(unittest.IsolatedAsyncioTestCase):
    pass

class MySpanProcessor(SpanProcessor):
    pass

class SafeDict(dict):
    pass

class CustomStr(str):
    pass
"""
    findings = scan_source(code, "models.py")
    assert len(findings) == 0


def test_core_service_allowlist_allowed() -> None:
    """Verify classes in CORE_SERVICE_ALLOWLIST are accepted based on relative file path."""
    code = "class MemoryManager:\n    def __init__(self):\n        self.state = {}\n"
    findings_allowed = scan_source(code, "src2/core/memory/memory_manager.py")
    assert len(findings_allowed) == 0


def test_core_service_allowlist_rejected() -> None:
    """Verify classes outside CORE_SERVICE_ALLOWLIST are rejected."""
    code = "class MemoryManager:\n    def __init__(self):\n        self.state = {}\n"
    findings_rejected = scan_source(code, "src2/other/memory_manager.py")
    assert len(findings_rejected) == 1
    assert findings_rejected[0].symbol == "MemoryManager"


def test_pydantic_dataclass_decorator_compliant() -> None:
    """Verify class decorated with @pydantic.dataclass is compliant."""
    code = """
import pydantic

@pydantic.dataclass
class FastPayload:
    payload_id: str
"""
    findings = scan_source(code, "models.py")
    assert len(findings) == 0


def test_aliased_pydantic_import_compliant() -> None:
    """Verify class inheriting from aliased BaseModel (e.g. as BM) is compliant."""
    code = """
from pydantic import BaseModel as BM

class AliasedModel(BM):
    field_a: str
"""
    findings = scan_source(code, "models.py")
    assert len(findings) == 0


def test_classless_file_is_compliant() -> None:
    """Verify files without class definitions pass 100% Pydantic compliance."""
    code = """
def standalone_func(x: int) -> int:
    return x * 2
"""
    findings = scan_source(code, "utils.py")
    assert len(findings) == 0


def _assert_clean_pydantic_file(clean_f: Path) -> None:
    res = check_file_pydantic(clean_f)
    assert res.success
    assert res.total_classes == 1
    assert len(res.findings) == 0


def _assert_dirty_pydantic_file(dirty_f: Path) -> None:
    res = check_file_pydantic(dirty_f)
    assert not res.success
    assert len(res.findings) == 1
    assert isinstance(res.non_pydantic_classes[0], NonPydanticClass)
    assert res.findings[0].symbol == "NonPydantic"


def test_check_file_pydantic_outcomes(tmp_path: Path) -> None:
    """Verify check_file_pydantic outcomes on clean and dirty files."""
    clean_f = tmp_path / "clean_mod.py"
    clean_f.write_text("from pydantic import BaseModel\nclass M(BaseModel):\n    x: int\n", encoding="utf-8")
    dirty_f = tmp_path / "dirty_mod.py"
    dirty_f.write_text("class NonPydantic:\n    x: int\n", encoding="utf-8")

    _assert_clean_pydantic_file(clean_f)
    _assert_dirty_pydantic_file(dirty_f)


def _assert_dirty_diags(dirty_diags: list[str]) -> None:
    assert len(dirty_diags) == 1
    assert "dirty_diag.py:1: [PYDANTIC_COMPLIANCE] RawService" in dirty_diags[0]
    assert "• WHAT:" in dirty_diags[0]
    assert "• WHY:" in dirty_diags[0]


def test_check_pydantic_compliance_diagnostics(tmp_path: Path) -> None:
    """Verify check_pydantic_compliance returns formatted diagnostic strings."""
    clean_f = tmp_path / "clean_diag.py"
    clean_f.write_text("from pydantic import BaseModel\nclass M(BaseModel):\n    x: int\n", encoding="utf-8")
    dirty_f = tmp_path / "dirty_diag.py"
    dirty_f.write_text("class RawService:\n    y: str\n", encoding="utf-8")

    clean_diags = check_pydantic_compliance(clean_f)
    assert len(clean_diags) == 0
    _assert_dirty_diags(check_pydantic_compliance(dirty_f))


def _assert_scan_summary_counts(summary: PydanticScanSummary) -> None:
    assert summary.scanned_files == 2
    assert summary.compliant_files == 1
    assert summary.non_compliant_files == 1
    assert summary.total_violations == 1


def test_check_pydantic_compliance_directory(tmp_path: Path) -> None:
    """Verify check_pydantic_compliance accepts directory paths and returns diagnostics."""
    pkg = tmp_path / "pydantic_dir_pkg"
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "clean_mod.py").write_text(
        "from pydantic import BaseModel\nclass M(BaseModel):\n    x: int\n", encoding="utf-8"
    )
    (pkg / "dirty_mod.py").write_text("class NonPydantic:\n    x: int\n", encoding="utf-8")

    diags = check_pydantic_compliance(pkg)
    assert len(diags) == 1
    assert "NonPydantic" in diags[0]


def test_scan_pydantic_compliance_summary(tmp_path: Path) -> None:
    """Verify scan_pydantic_compliance across directory hierarchy."""
    pkg = tmp_path / "pydantic_summary_pkg"
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "clean_mod.py").write_text(
        "from pydantic import BaseModel\nclass M(BaseModel):\n    x: int\n", encoding="utf-8"
    )
    (pkg / "dirty_mod.py").write_text("class NonPydantic:\n    x: int\n", encoding="utf-8")

    summary = scan_pydantic_compliance([str(pkg)])
    _assert_scan_summary_counts(summary)
