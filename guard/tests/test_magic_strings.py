"""Unit tests for guard.rules.magic_strings (AST scanner for hardcoded domain magic strings)."""

from __future__ import annotations

from pathlib import Path

from guard.rules.base import DiagnosticFinding
from guard.rules.magic_strings import (
    MagicCategory,
    MagicFinding,
    check_magic_strings,
    run_scanner,
    scan_file,
    scan_source,
    scan_source_ast,
)


def _assert_base_contract(finding: MagicFinding) -> None:
    assert isinstance(finding, DiagnosticFinding)
    assert finding.rule_id == "MAGIC_STRING"
    assert bool(finding.symbol)


def _assert_explanations(finding: MagicFinding) -> None:
    expected_what = f"Raw domain magic string literal '{finding.symbol}' used instead of canonical Enum."
    expected_why = (
        "Domain strings (Ten Gods, Stems, Branches, Shen Sha stars) must use canonical "
        "Enums (TenGod, Stems, Branches, ShenShaEnum) to eliminate typos and guarantee "
        "runtime schema validation."
    )
    expected_how = (
        "1. Import the corresponding Enum from src2.core.models or src2.engine.models\n"
        f"2. Replace '{finding.symbol}' with `EnumName.{{enum_member}}` or `EnumName.{{enum_member}}.value`\n"
        "3. Type function arguments with the Enum type."
    )
    assert finding.what == expected_what
    assert finding.why == expected_why
    assert finding.how == expected_how


def _assert_diagnostic_fields(finding: MagicFinding) -> None:
    _assert_base_contract(finding)
    _assert_explanations(finding)


def test_valence_magic_string_detected() -> None:
    """Verify raw valence / polarity magic string literals are detected."""
    code = """
def check_luck(tier: int) -> str:
    if tier > 5:
        return "auspicious"
    return "凶"
"""
    findings = scan_source_ast(code, "calc.py")
    assert len(findings) == 2
    _assert_diagnostic_fields(findings[0])
    _assert_diagnostic_fields(findings[1])


def test_valence_categories() -> None:
    """Verify valence categories and symbols."""
    code = """
def check_luck(tier: int) -> str:
    return "auspicious"
"""
    findings = scan_source_ast(code, "calc.py")
    assert findings[0].category == MagicCategory.VALENCE
    assert findings[0].symbol == "auspicious"


def test_ten_god_magic_string_detected() -> None:
    """Verify Ten God magic string variants are detected."""
    code = """
def analyze_structure() -> list[str]:
    return ["比肩", "7 Killings", "Direct Wealth"]
"""
    findings = scan_source_ast(code, "calc.py")
    assert len(findings) == 3
    _assert_diagnostic_fields(findings[0])


def test_ten_god_categories() -> None:
    """Verify all findings for Ten God code have TEN_GOD category."""
    code = 'vals = ["比肩", "7 Killings"]\n'
    findings = scan_source_ast(code, "calc.py")
    assert findings[0].category == MagicCategory.TEN_GOD
    assert findings[1].category == MagicCategory.TEN_GOD


def test_shen_sha_magic_string_detected() -> None:
    """Verify Shen Sha star name literals are detected."""
    code = """
def find_stars() -> set[str]:
    return {"天乙贵人", "Peach Blossom"}
"""
    findings = scan_source(code, "calc.py")
    assert len(findings) == 2
    _assert_diagnostic_fields(findings[0])


def test_module10_unaliased_star_detected() -> None:
    """Verify un-aliased star check in module 10 triggers MODULE10_UNALIASED."""
    code = """
def check_rules(star: str) -> bool:
    return star == "Yang Ren"
"""
    findings = scan_source_ast(code, "src2/engine/module10_star.py")
    assert len(findings) == 1
    assert findings[0].category == MagicCategory.MODULE10_UNALIASED
    assert findings[0].symbol == "Yang Ren"


def test_docstring_and_logger_calls_ignored() -> None:
    """Verify docstrings and logger calls containing domain strings are ignored."""
    code = """
import logging

logger = logging.getLogger(__name__)

def evaluate() -> None:
    \"\"\"This docstring mentions auspicious and 比肩 without penalty.\"\"\"
    logger.info("auspicious star found")
    print("Direct Wealth detected")
"""
    findings = scan_source_ast(code, "calc.py")
    assert len(findings) == 0


def _assert_formatted_header(diag: str) -> None:
    assert "engine/calc.py:3: [MAGIC_STRING] auspicious" in diag
    assert "• WHAT: Raw domain magic string literal 'auspicious'" in diag


def _assert_formatted_body(diag: str) -> None:
    assert "• WHY:  Domain strings" in diag
    assert "• HOW:  1. Import the corresponding Enum" in diag
    assert "• CODE:" in diag


def test_format_diagnostic_output() -> None:
    """Verify format_diagnostic() produces tri-partite diagnostic string."""
    code = """
def run() -> str:
    return "auspicious"
"""
    findings = scan_source_ast(code, "engine/calc.py")
    diag = findings[0].format_diagnostic()
    _assert_formatted_header(diag)
    _assert_formatted_body(diag)


def test_check_magic_strings_source() -> None:
    """Verify check_magic_strings works with direct source."""
    code = 'val = "7 Killings"\n'
    violations = check_magic_strings("test.py", source=code)
    assert len(violations) == 1
    assert "[MAGIC_STRING]" in violations[0]


def test_check_magic_strings_missing_path() -> None:
    """Verify check_magic_strings handles missing path gracefully."""
    missing_violations = check_magic_strings("nonexistent_path_xyz.py")
    assert len(missing_violations) == 1
    assert "Path not found" in missing_violations[0]


def test_scan_file_and_violations(tmp_path: Path) -> None:
    """Verify file scanning and direct violations."""
    dirty_file = tmp_path / "dirty.py"
    dirty_file.write_text('def f() -> str: return "auspicious"\n', encoding="utf-8")
    findings, err = scan_file(dirty_file)
    assert err is None
    assert len(findings) == 1
    violations = check_magic_strings(dirty_file)
    assert len(violations) == 1


def test_run_scanner_report(tmp_path: Path) -> None:
    """Verify run_scanner with category filtering."""
    dirty_file = tmp_path / "dirty2.py"
    dirty_file.write_text('def f() -> str: return "auspicious"\n', encoding="utf-8")
    report = run_scanner(tmp_path, category_filter="valence_polarity")
    assert report.total_findings >= 1
    assert report.category_breakdown["valence_polarity"] >= 1
