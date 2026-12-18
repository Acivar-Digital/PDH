"""Unit tests for guard.rules.any_types (Any annotations, unannotated params, raw dict returns)."""

from __future__ import annotations

import ast
from pathlib import Path

from guard.rules.any_types import (
    check_any_types,
    is_any_node,
    is_dict_node,
    scan_source,
)
from guard.rules.base import DiagnosticFinding


def _extract_ann(expr_str: str) -> ast.AST | None:
    stmt = ast.parse(expr_str).body[0]
    return stmt.annotation if isinstance(stmt, ast.AnnAssign) else None


def test_is_any_node_positive() -> None:
    """Verify is_any_node recognizes direct Any name and qualified module.Any attributes."""
    assert is_any_node(_extract_ann("x: Any"))
    assert is_any_node(_extract_ann("x: typing.Any"))


def test_is_any_node_negative() -> None:
    """Verify is_any_node returns False for non-Any annotations."""
    assert not is_any_node(_extract_ann("x: int"))
    assert not is_any_node(None)


def test_is_dict_node_plain() -> None:
    """Verify is_dict_node recognizes plain dict and rejects other types."""
    assert is_dict_node(_extract_ann("x: dict"))
    assert not is_dict_node(_extract_ann("x: int"))


def test_is_dict_node_subscripted() -> None:
    """Verify is_dict_node recognizes subscripted dict/Dict."""
    assert is_dict_node(_extract_ann("x: dict[str, int]"))
    assert is_dict_node(_extract_ann("x: typing.Dict[str, int]"))
    assert not is_dict_node(None)


def test_is_dict_node_paths() -> None:
    """Verify is_dict_node differentiates between engine and non-engine paths."""
    sub_node = _extract_ann("x: dict[str, int]")
    bare_node = _extract_ann("x: dict")
    assert is_dict_node(sub_node, "src2/engine/calc.py")
    assert is_dict_node(bare_node, "src2/engine/calc.py")
    assert not is_dict_node(sub_node, "src2/interfaces/service.py")
    assert is_dict_node(bare_node, "src2/interfaces/service.py")


def test_return_any_finding_attributes() -> None:
    """Verify returning Any triggers DiagnosticFinding with ANY_TYPE rule_id."""
    code = "from typing import Any\ndef calculate_score(val: int) -> Any:\n    return val\n"
    findings = scan_source(code, "calc.py")
    assert len(findings) == 1
    finding = findings[0]
    assert isinstance(finding, DiagnosticFinding)
    assert finding.rule_id == "ANY_TYPE"


def test_return_any_diagnostic_text() -> None:
    """Verify format_diagnostic text contains What/Why/How sections."""
    code = "from typing import Any\ndef calculate_score(val: int) -> Any:\n    return val\n"
    finding = scan_source(code, "calc.py")[0]
    diagnostic = finding.format_diagnostic()
    assert "calc.py:2: [ANY_TYPE]" in diagnostic
    assert "• WHAT: Function 'calculate_score' returns 'Any'" in diagnostic
    assert "• WHY:  Zero-Any policy" in diagnostic
    assert "• HOW:  1. Replace `Any`" in diagnostic


def test_return_raw_dict_violation() -> None:
    """Verify returning raw dict in engine triggers DiagnosticFinding for dict returns."""
    code = "def get_user_data(user_id: int) -> dict[str, str]:\n    return {'id': str(user_id)}\n"
    findings = scan_source(code, "src2/engine/service.py")
    assert len(findings) == 1
    finding = findings[0]
    assert finding.rule_id == "ANY_TYPE"
    assert "returns raw 'dict'" in finding.what


def test_return_bare_dict_outside_engine_violation() -> None:
    """Verify returning bare unparameterized dict outside engine triggers violation."""
    code = "def get_user_data(user_id: int) -> dict:\n    return {'id': str(user_id)}\n"
    findings = scan_source(code, "service.py")
    assert len(findings) == 1
    finding = findings[0]
    assert finding.rule_id == "ANY_TYPE"
    assert "returns raw 'dict'" in finding.what


def test_return_parameterized_dict_outside_engine_allowed() -> None:
    """Verify returning parameterized dict outside engine is allowed."""
    code = "def get_user_data(user_id: int) -> dict[str, str]:\n    return {'id': str(user_id)}\n"
    findings = scan_source(code, "service.py")
    assert len(findings) == 0


def test_unannotated_parameter_violation() -> None:
    """Verify unannotated parameter triggers DiagnosticFinding."""
    code = "def process(data, count: int) -> int:\n    return count\n"
    findings = scan_source(code, "worker.py")
    assert len(findings) == 1
    assert "process(data)" in findings[0].symbol
    assert "Parameter 'data'" in findings[0].what


def test_parameter_any_violation() -> None:
    """Verify parameter typed as Any triggers DiagnosticFinding."""
    code = "from typing import Any\ndef handle_event(event: Any) -> bool:\n    return True\n"
    findings = scan_source(code, "handler.py")
    assert len(findings) == 1
    assert "handle_event(event: Any)" in findings[0].symbol
    assert "Parameter 'event'" in findings[0].what


def test_self_and_cls_ignored() -> None:
    """Verify self and cls method arguments are not flagged as unannotated."""
    code = "class S:\n    def m(self, x: int) -> int:\n        return x\n"
    assert len(scan_source(code, "service.py")) == 0


def test_clean_annotated_function() -> None:
    """Verify fully annotated function without Any or dict returns has 0 findings."""
    code = "def compute(x: int, y: int) -> int:\n    return x + y\n"
    assert len(scan_source(code, "clean.py")) == 0


def test_check_any_types_clean_file(tmp_path: Path) -> None:
    """Verify check_any_types returns empty list on clean file."""
    clean_file = tmp_path / "clean.py"
    clean_file.write_text("def f(x: int) -> int: return x\n", encoding="utf-8")
    assert check_any_types(clean_file) == []


def test_check_any_types_dirty_file(tmp_path: Path) -> None:
    """Verify check_any_types returns formatted diagnostics on dirty file."""
    dirty_file = tmp_path / "dirty.py"
    dirty_file.write_text("def f(x) -> int: return 1\n", encoding="utf-8")
    dirty_res = check_any_types(dirty_file)
    assert len(dirty_res) == 1
    assert "[ANY_TYPE]" in dirty_res[0]
    assert "• WHAT:" in dirty_res[0]


def test_check_any_types_dir_and_source(tmp_path: Path) -> None:
    """Verify check_any_types handles directory scanning and inline source."""
    pkg_dir = tmp_path / "pkg"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    (pkg_dir / "dirty.py").write_text("def f(x) -> int: return 1\n", encoding="utf-8")
    assert len(check_any_types(pkg_dir)) == 1
    res = check_any_types("virtual.py", source="def foo(data): pass")
    assert len(res) == 1
