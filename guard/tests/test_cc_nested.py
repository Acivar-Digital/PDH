"""Unit tests for guard.rules.cc_nested (Radon cyclomatic complexity & Kill-Tries nesting depth)."""

from __future__ import annotations

from pathlib import Path

from guard.rules.base import DiagnosticFinding
from guard.rules.cc_nested import (
    CCNestedFinding,
    check_cc_nested,
    scan_source,
)


def _assert_nesting_finding(findings: list[DiagnosticFinding]) -> None:
    f = findings[0]
    assert f.rule_id == "NESTED_DEPTH"
    assert f.symbol == "deep_nested"


def _assert_nesting_diagnostic(f: DiagnosticFinding) -> None:
    diag = f.format_diagnostic()
    assert "test.py" in diag
    assert "[NESTED_DEPTH]" in diag


def test_excessive_nesting_depth_detected() -> None:
    """Verify nesting depth > 3 triggers NESTED_DEPTH DiagnosticFinding."""
    code = (
        "def deep_nested(a: int, b: int, c: int, d: int) -> int:\n"
        "    if a > 0:\n"
        "        for _ in range(b):\n"
        "            while c > 0:\n"
        "                if d > 0:\n"
        "                    return 42\n"
        "    return 0\n"
    )
    findings = scan_source(code, "test.py", max_cc=10, max_depth=3)
    _assert_nesting_finding(findings)
    _assert_nesting_diagnostic(findings[0])


def test_acceptable_nesting_depth_passes() -> None:
    """Verify nesting depth <= 3 passes with zero nesting violations."""
    code = (
        "def flat_func(a: int, b: int) -> int:\n"
        "    if a > 0:\n"
        "        for x in range(b):\n"
        "            if x == 2:\n"
        "                return x\n"
        "    return 0\n"
    )
    findings = scan_source(code, "test.py", max_cc=10, max_depth=3)
    assert len(findings) == 0


def _assert_cc_finding(findings: list[DiagnosticFinding]) -> None:
    f = findings[0]
    assert f.rule_id == "CYCLOMATIC_COMPLEXITY"
    assert f.symbol == "complex_calc"


def _assert_cc_diagnostic(f: DiagnosticFinding) -> None:
    diag = f.format_diagnostic()
    assert "test.py" in diag
    assert "[CYCLOMATIC_COMPLEXITY]" in diag


def test_high_cyclomatic_complexity_detected() -> None:
    """Verify cyclomatic complexity > 5 triggers CYCLOMATIC_COMPLEXITY DiagnosticFinding."""
    code = (
        "def complex_calc(a: int) -> int:\n"
        "    if a == 1: return 1\n"
        "    elif a == 2: return 2\n"
        "    elif a == 3: return 3\n"
        "    elif a == 4: return 4\n"
        "    elif a == 5: return 5\n"
        "    elif a == 6: return 6\n"
        "    return 0\n"
    )
    findings = scan_source(code, "test.py", max_cc=5, max_depth=10)
    _assert_cc_finding(findings)
    _assert_cc_diagnostic(findings[0])


def test_low_cyclomatic_complexity_passes() -> None:
    """Verify cyclomatic complexity <= 5 passes cleanly."""
    code = "def simple_add(a: int, b: int) -> int:\n    if a > 0: return a + b\n    return b\n"
    findings = scan_source(code, "test.py", max_cc=5, max_depth=3)
    assert len(findings) == 0


def test_custom_thresholds() -> None:
    """Verify custom max_cc and max_depth thresholds are respected."""
    code = "def func(a: int, b: int) -> int:\n    if a > 0:\n        if b > 0: return 1\n    return 0\n"
    assert len(scan_source(code, "test.py", max_cc=5, max_depth=3)) == 0
    findings = scan_source(code, "test.py", max_cc=5, max_depth=1)
    assert findings[0].rule_id == "NESTED_DEPTH"


def _assert_check_dir(test_dir: Path) -> None:
    dir_res = check_cc_nested(test_dir)
    assert len(dir_res) >= 1
    assert "NESTED_DEPTH" in dir_res[0]


def _assert_check_file(clean_file: Path, dirty_file: Path) -> None:
    assert len(check_cc_nested(clean_file)) == 0
    dirty_res = check_cc_nested(dirty_file)
    assert len(dirty_res) >= 1
    assert "NESTED_DEPTH" in dirty_res[0]


def test_check_cc_nested_file_and_dir(tmp_path: Path) -> None:
    """Verify check_cc_nested returns formatted diagnostic strings for file and dir."""
    test_dir = tmp_path / "complexity"
    test_dir.mkdir(parents=True, exist_ok=True)
    clean_file = test_dir / "clean.py"
    clean_file.write_text("def f(x: int) -> int:\n    return x + 1\n", encoding="utf-8")
    dirty_file = test_dir / "dirty.py"
    dirty_file.write_text(
        "def deep(a: int, b: int, c: int, d: int) -> int:\n"
        "    if a:\n"
        "        if b:\n"
        "            if c:\n"
        "                if d:\n"
        "                    return 1\n"
        "    return 0\n",
        encoding="utf-8",
    )
    _assert_check_file(clean_file, dirty_file)
    _assert_check_dir(test_dir)


def test_check_cc_nested_with_source_arg() -> None:
    """Verify check_cc_nested accepts optional source string."""
    code = (
        "def deep(a: int, b: int, c: int, d: int) -> int:\n if a:\n  if b:\n   if c:\n    if d: return 1\n return 0\n"
    )
    res = check_cc_nested("virtual.py", source=code)
    assert len(res) >= 1
    assert "virtual.py" in res[0]


def test_type_alias_compatibility() -> None:
    """Verify CCNestedFinding is DiagnosticFinding alias."""
    assert CCNestedFinding.__value__ is DiagnosticFinding
