"""Unit tests for guard.rules.truncation (arbitrary integer slicing & truncation scanner)."""

from __future__ import annotations

from pathlib import Path

from guard.rules.base import DiagnosticFinding
from guard.rules.truncation import (
    TruncateFinding,
    check_truncation,
    run_truncation_scan,
    scan_file,
    scan_source,
)


def _assert_slicing_identity(finding: TruncateFinding) -> None:
    assert isinstance(finding, DiagnosticFinding)
    assert finding.rule_id == "TRUNCATION_RISK"
    assert "truncate_items" in finding.what
    assert "[:10]" in finding.symbol


def _assert_slicing_guidance(finding: TruncateFinding) -> None:
    assert "discards data" in finding.why.lower()
    assert "Pydantic" in finding.how


def _assert_diagnostic_sections(formatted: str) -> None:
    assert "• WHAT:" in formatted
    assert "• WHY:" in formatted
    assert "• HOW:" in formatted


def test_integer_slice_upper_limit_detected() -> None:
    """Verify slicing with upper limit (e.g. [:10]) is detected with extracted limit."""
    code = """
def truncate_items(items: list[int]) -> list[int]:
    return items[:10]
"""
    findings = scan_source(code, "calc.py")
    assert len(findings) == 1
    assert findings[0].limit == 10
    assert "[:10]" in findings[0].slice_expr
    _assert_slicing_identity(findings[0])
    _assert_slicing_guidance(findings[0])
    _assert_diagnostic_sections(findings[0].format_diagnostic())


def test_integer_slice_lower_bound_detected() -> None:
    """Verify slicing with lower bound (e.g. [2:]) is detected."""
    code = """
def skip_first(items: list[str]) -> list[str]:
    return items[2:]
"""
    findings = scan_source(code, "calc.py")
    assert len(findings) == 1
    assert "[2:]" in findings[0].slice_expr
    assert findings[0].rule_id == "TRUNCATION_RISK"


def test_integer_slice_range_detected() -> None:
    """Verify range slicing (e.g. [1:5]) is detected with upper limit."""
    code = """
def middle_items(items: list[str]) -> list[str]:
    return items[1:5]
"""
    findings = scan_source(code, "calc.py")
    assert len(findings) == 1
    assert findings[0].limit == 5
    assert findings[0].rule_id == "TRUNCATION_RISK"


def test_negative_integer_slice_detected() -> None:
    """Verify negative slicing (e.g. [:-1]) is detected with negative limit."""
    code = """
def strip_last(items: list[str]) -> list[str]:
    return items[:-1]
"""
    findings = scan_source(code, "calc.py")
    assert len(findings) == 1
    assert findings[0].limit == -1
    assert findings[0].rule_id == "TRUNCATION_RISK"


def test_normal_indexing_not_flagged() -> None:
    """Verify direct item indexing (e.g. data[0], data['key']) is not flagged as truncation."""
    code = """
def lookup(data: dict[str, int], items: list[str]) -> tuple[int, str]:
    val = data["key"]
    item = items[0]
    return val, item
"""
    findings = scan_source(code, "calc.py")
    assert len(findings) == 0


def _assert_placeholder_identity(finding: TruncateFinding) -> None:
    assert isinstance(finding, DiagnosticFinding)
    assert finding.rule_id == "INCOMPLETE_CODE"
    assert "truncation artifact" in finding.what.lower()


def _assert_placeholder_guidance(finding: TruncateFinding) -> None:
    assert "corrupt code structure" in finding.why.lower()
    assert "surgical ast tools" in finding.how.lower()


def test_placeholder_existing_code_comment_flagged() -> None:
    """Verify '# ... existing code ...' placeholder comment is flagged as INCOMPLETE_CODE."""
    code = """
def process_data():
    # ... existing code ...
    pass
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_placeholder_identity(findings[0])
    _assert_placeholder_guidance(findings[0])
    _assert_diagnostic_sections(findings[0].format_diagnostic())


def test_placeholder_truncated_tag_flagged() -> None:
    """Verify '[truncated]' placeholder is flagged as INCOMPLETE_CODE."""
    code = """
# [truncated]
def foo() -> None:
    pass
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_placeholder_identity(findings[0])


def test_placeholder_rest_of_code_flagged() -> None:
    """Verify '# ... rest of code ...' is flagged as INCOMPLETE_CODE."""
    code = """
def handler() -> None:
    pass
# ... rest of code ...
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_placeholder_identity(findings[0])


def test_placeholder_bare_ellipsis_comment_flagged() -> None:
    """Verify bare '# ...' comment is flagged as INCOMPLETE_CODE."""
    code = """
def handler() -> None:
    # ...
    pass
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_placeholder_identity(findings[0])


def test_check_truncation_clean_source() -> None:
    """Verify check_truncation returns empty list for clean source."""
    clean_code = "def add(a: int, b: int) -> int:\n    return a + b\n"
    assert len(check_truncation("clean.py", source=clean_code)) == 0


def test_check_truncation_dirty_source() -> None:
    """Verify check_truncation formatting with dirty source."""
    bad_code = "def cut(lst: list[int]) -> list[int]:\n    return lst[:5]\n"
    violations = check_truncation("bad.py", source=bad_code)
    assert len(violations) == 1
    assert "bad.py:2: [TRUNCATION_RISK]" in violations[0]
    _assert_diagnostic_sections(violations[0])


def _create_temp_slicing_file(target_dir: Path) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    dirty_file = target_dir / "slicing.py"
    dirty_file.write_text("def trim(lst: list) -> list:\n    return lst[:3]\n", encoding="utf-8")
    return dirty_file


def test_scan_file_reporting(tmp_path: Path) -> None:
    """Verify scan_file reporting on disk."""
    target_dir = tmp_path / "trunc_scan"
    dirty_file = _create_temp_slicing_file(target_dir)

    findings = scan_file(dirty_file)
    assert len(findings) == 1
    assert isinstance(findings[0], TruncateFinding)
    assert findings[0].line_number == 2


def test_run_truncation_scan_reporting(tmp_path: Path) -> None:
    """Verify run_truncation_scan reporting on disk."""
    target_dir = tmp_path / "trunc_report"
    _create_temp_slicing_file(target_dir)

    report = run_truncation_scan(target_dir)
    assert report.scanned_files == 1
    assert report.total_findings == 1


def test_check_truncation_directory(tmp_path: Path) -> None:
    """Verify check_truncation on directory returns diagnostic violations."""
    target_dir = tmp_path / "trunc_dir"
    _create_temp_slicing_file(target_dir)

    dir_violations = check_truncation(target_dir)
    assert len(dir_violations) == 1
    assert "TRUNCATION_RISK" in dir_violations[0]


def test_check_truncation_nonexistent_file() -> None:
    """Verify check_truncation returns read error for missing file."""
    violations = check_truncation("nonexistent_trunc_file_9999.py")
    assert len(violations) == 1
    assert "File not found" in violations[0]
