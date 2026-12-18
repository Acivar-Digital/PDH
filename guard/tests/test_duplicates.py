"""Unit tests for guard.rules.duplicates (duplicate definitions and function extraction)."""

from __future__ import annotations

from pathlib import Path

from guard.rules.base import DiagnosticFinding
from guard.rules.duplicates import (
    HOW_GUIDANCE,
    RULE_ID_DEFINITION,
    RULE_ID_FUNCTION,
    WHY_GUIDANCE,
    check_directory_duplicates,
    check_duplicates,
    detect_duplicate_definitions,
    extract_functions_from_file,
    scan_duplicates,
    scan_source,
)


def test_duplicate_function_within_file(tmp_path: Path) -> None:
    """Verify duplicate top-level function definition in the same file is detected with DiagnosticFinding."""
    file_path = tmp_path / "dupes.py"
    source = """def calculate_total() -> int:
    return 10

def calculate_total() -> int:
    return 20
"""
    file_path.write_text(source, encoding="utf-8")
    findings = detect_duplicate_definitions(file_path)
    assert len(findings) == 1
    finding = findings[0]
    assert isinstance(finding, DiagnosticFinding)
    assert finding.rule_id == RULE_ID_FUNCTION
    assert finding.symbol == "calculate_total"
    assert finding.line == 4
    assert "Duplicate function definition 'calculate_total' found at lines 1, 4" in finding.what
    assert finding.why == WHY_GUIDANCE
    assert finding.how == HOW_GUIDANCE
    assert finding.code_snippet is not None
    assert "def calculate_total" in finding.code_snippet

    diagnostic_text = finding.format_diagnostic()
    assert f":4: [{RULE_ID_FUNCTION}] calculate_total" in diagnostic_text
    assert "• WHAT: Duplicate function definition 'calculate_total'" in diagnostic_text
    assert "• WHY:  Duplicate function declarations" in diagnostic_text
    assert "• HOW:  1. Rename or consolidate" in diagnostic_text
    assert "• CODE:" in diagnostic_text


def test_duplicate_class_within_file(tmp_path: Path) -> None:
    """Verify duplicate top-level class definition in the same file is detected."""
    file_path = tmp_path / "dupe_class.py"
    source = """class ConfigModel:
    pass

class ConfigModel:
    pass
"""
    file_path.write_text(source, encoding="utf-8")
    findings = detect_duplicate_definitions(file_path)
    assert len(findings) == 1
    finding = findings[0]
    assert isinstance(finding, DiagnosticFinding)
    assert finding.rule_id == RULE_ID_DEFINITION
    assert finding.symbol == "ConfigModel"
    assert finding.line == 4
    assert "Duplicate class definition 'ConfigModel' found at lines 1, 4" in finding.what
    assert finding.why == WHY_GUIDANCE
    assert finding.how == HOW_GUIDANCE


def test_clean_file_without_duplicates(tmp_path: Path) -> None:
    """Verify file with unique symbol names produces zero duplicate findings."""
    file_path = tmp_path / "clean_symbols.py"
    file_path.write_text(
        """def first_func() -> int:
    return 1

def second_func() -> int:
    return 2

class UserAccount:
    pass
""",
        encoding="utf-8",
    )
    findings = detect_duplicate_definitions(file_path)
    assert len(findings) == 0
    formatted = check_duplicates(file_path)
    assert len(formatted) == 0


def test_check_duplicates_formatted_output(tmp_path: Path) -> None:
    """Verify check_duplicates returns formatted diagnostic strings."""
    file_path = tmp_path / "dupes.py"
    source = """def helper() -> int:
    return 1

def helper() -> int:
    return 2
"""
    file_path.write_text(source, encoding="utf-8")
    formatted = check_duplicates(file_path)
    assert len(formatted) == 1
    assert f":4: [{RULE_ID_FUNCTION}] helper" in formatted[0]
    assert "• WHAT:" in formatted[0]
    assert "• WHY:" in formatted[0]
    assert "• HOW:" in formatted[0]

    # Test direct source string check
    from_source = check_duplicates(file_path, source=source)
    assert len(from_source) == 1
    assert f":4: [{RULE_ID_FUNCTION}] helper" in from_source[0]


def test_scan_source_syntax_error() -> None:
    """Verify scan_source handles unparseable code gracefully."""
    findings = scan_source("def broken_func(:", "broken.py")
    assert len(findings) == 0


def test_extract_functions_from_file(tmp_path: Path) -> None:
    """Verify extract_functions_from_file parses functions and strips docstrings."""
    file_path = tmp_path / "extract_sample.py"
    file_path.write_text(
        '''def compute_large(x: int, y: int) -> int:
    """A long docstring that will be stripped."""
    a = x * 2
    b = y * 3
    c = a + b
    return c
''',
        encoding="utf-8",
    )
    funcs, errors = extract_functions_from_file(file_path, min_lines=4)
    assert not errors
    assert len(funcs) == 1
    fn = funcs[0]
    assert fn.function_name == "compute_large" and '"""A long docstring' not in fn.source_code


def test_check_directory_duplicates_and_scan(tmp_path: Path) -> None:
    """Verify check_directory_duplicates and scan_duplicates across a folder structure."""
    target_dir = tmp_path / "dupe_dir"
    target_dir.mkdir(parents=True, exist_ok=True)

    dirty_file = target_dir / "module_a.py"
    dirty_file.write_text("def fn(): pass\ndef fn(): pass\n", encoding="utf-8")

    findings = check_directory_duplicates(target_dir)
    assert len(findings) == 1
    assert isinstance(findings[0], DiagnosticFinding)

    report = scan_duplicates(target_dir)
    assert report.total_files_scanned == 1
    assert report.duplicate_definitions_count == 1
