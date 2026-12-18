"""Unit tests for guard.rules.no_type_ignore (detection of type suppression comments)."""

from __future__ import annotations

from pathlib import Path

from guard.rules.base import DiagnosticFinding
from guard.rules.no_type_ignore import (
    check_no_type_ignore,
    scan_source,
)


def _assert_finding_identity(finding: DiagnosticFinding) -> None:
    assert finding.rule_id == "NO_TYPE_IGNORE"
    assert finding.symbol == "# type: ignore"


def _assert_finding_explanation(finding: DiagnosticFinding) -> None:
    assert "type: ignore" in finding.what
    assert "Pydantic" in finding.why
    assert "PEP 695" in finding.how


def _assert_finding_format(formatted: str) -> None:
    assert "test.py:3: [NO_TYPE_IGNORE] # type: ignore" in formatted
    assert "• WHAT:" in formatted
    assert "• WHY:" in formatted
    assert "• HOW:" in formatted


def test_type_ignore_flagged() -> None:
    """Verify '# type: ignore' comment is flagged."""
    code = """
def calculate(val: int) -> int:
    result = val + 1  # type: ignore
    return result
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_finding_identity(findings[0])
    _assert_finding_explanation(findings[0])
    _assert_finding_format(findings[0].format_diagnostic())


def test_type_ignore_with_rule_code_flagged() -> None:
    """Verify '# type: ignore[attr-defined]' is flagged."""
    code = """
def fetch_attr(obj: object) -> str:
    return obj.attr  # type: ignore[attr-defined]
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    assert findings[0].rule_id == "NO_TYPE_IGNORE"
    assert findings[0].symbol == "# type: ignore[attr-defined]"
    assert "type: ignore[attr-defined]" in findings[0].what


def test_pyright_ignore_flagged() -> None:
    """Verify '# pyright: ignore' comment is flagged."""
    code = """
def fetch_item(items: list[str]) -> str:
    return items[0]  # pyright: ignore
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    assert findings[0].rule_id == "NO_TYPE_IGNORE"
    assert findings[0].symbol == "# pyright: ignore"
    assert "pyright: ignore" in findings[0].what


def test_pyright_ignore_with_rule_code_flagged() -> None:
    """Verify '# pyright: ignore[reportOptionalMemberAccess]' is flagged."""
    code = """
def get_prop(item: object | None) -> str:
    return item.name  # pyright: ignore[reportOptionalMemberAccess]
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    assert findings[0].rule_id == "NO_TYPE_IGNORE"
    assert findings[0].symbol == "# pyright: ignore[reportOptionalMemberAccess]"
    assert "pyright: ignore[reportOptionalMemberAccess]" in findings[0].what


def test_case_insensitive_type_ignore_flagged() -> None:
    """Verify uppercase '# TYPE: IGNORE' is flagged."""
    code = """
x = 10  # TYPE: IGNORE
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    assert findings[0].rule_id == "NO_TYPE_IGNORE"
    assert findings[0].symbol == "# TYPE: IGNORE"


def test_benign_comments_pass() -> None:
    """Verify normal code comments containing the words type or ignore pass cleanly."""
    code = """
# This function calculates the Day Master type
# Note: we ignore temporary cache misses in calculation
def calculate_day_master(stem: str) -> str:
    return stem
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 0


def _assert_bad_file_violations(violations: list[str]) -> None:
    assert len(violations) == 1
    assert "[NO_TYPE_IGNORE]" in violations[0]
    assert "• WHAT:" in violations[0]


def test_file_scan_with_tmp_path(tmp_path: Path) -> None:
    """Verify check_no_type_ignore works when reading directly from file path."""
    clean_file = tmp_path / "clean_code.py"
    clean_file.write_text("x: int = 1\n", encoding="utf-8")
    assert len(check_no_type_ignore(clean_file)) == 0

    bad_file = tmp_path / "bad_code.py"
    bad_file.write_text("x = 1  # type: ignore\n", encoding="utf-8")
    _assert_bad_file_violations(check_no_type_ignore(bad_file))


def test_directory_scan(tmp_path: Path) -> None:
    """Verify check_no_type_ignore works when scanning a directory recursively."""
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "clean.py").write_text("x: int = 1\n", encoding="utf-8")
    (pkg / "bad.py").write_text("x = 1  # type: ignore\n", encoding="utf-8")
    _assert_bad_file_violations(check_no_type_ignore(pkg))


def test_nonexistent_file_handling() -> None:
    """Verify check_no_type_ignore handles missing file gracefully."""
    violations = check_no_type_ignore("nonexistent_no_ignore_file_555.py")
    assert len(violations) == 1
    assert "File not found" in violations[0]


def test_syntax_error_fallback() -> None:
    """Verify line-based scanning works even when tokenizer fails on syntax error."""
    code = "def bad_syntax( # type: ignore\n"
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    assert findings[0].rule_id == "NO_TYPE_IGNORE"
