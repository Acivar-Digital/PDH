"""Unit tests for guard.rules.deadly_defaults (synthetic chart defaults and fallbacks)."""

from __future__ import annotations

from pathlib import Path

from guard.rules.deadly_defaults import (
    RULE_ID,
    DeadlyDefaultFinding,
    check_deadly_defaults,
    scan_deadly_defaults,
    scan_source,
)


def _check_guidance(finding: DeadlyDefaultFinding) -> None:
    assert "In calculation engines, mandatory mathematical fields" in finding.why
    assert "Make the field strictly required without defaults" in finding.how


def _check_diagnostic_text(diag: str) -> None:
    assert f"[{RULE_ID}]" in diag
    assert "• WHAT:" in diag
    assert "• WHY:" in diag
    assert "• HOW:" in diag


def _check_diagnostic_fields(finding: DeadlyDefaultFinding, expected_type: str) -> None:
    assert finding.rule_id == RULE_ID
    assert finding.finding_type == expected_type
    _check_guidance(finding)
    _check_diagnostic_text(finding.format_diagnostic())


def test_dict_get_chart_keyword_fallback() -> None:
    """Verify dict.get with chart keyword triggers DICT_GET_FALLBACK."""
    code = """
def get_dm(chart: dict) -> str:
    return chart.get("day_master", "Jia")
"""
    findings = scan_source(code, "calc.py")
    assert len(findings) == 1
    assert findings[0].symbol == "day_master"
    _check_diagnostic_fields(findings[0], "DICT_GET_FALLBACK")


def test_dict_get_suspicious_literal_fallback() -> None:
    """Verify dict.get with suspicious fallback literal triggers DICT_GET_FALLBACK."""
    code = """
def lookup(data: dict) -> str:
    return data.get("field", "Unknown")
"""
    findings = scan_source(code, "calc.py")
    assert len(findings) == 1
    _check_diagnostic_fields(findings[0], "DICT_GET_FALLBACK")


def test_getattr_fallback_violation() -> None:
    """Verify getattr with suspicious fallback triggers GETATTR_FALLBACK."""
    code = """
def get_stem(profile: object) -> str:
    return getattr(profile, "stem", "甲")
"""
    findings = scan_source(code, "calc.py")
    assert len(findings) == 1
    assert findings[0].symbol == "stem"
    _check_diagnostic_fields(findings[0], "GETATTR_FALLBACK")


def test_pillar_parser_call_violation() -> None:
    """Verify calling defensive pillar parser triggers PILLAR_PARSER_CALL."""
    code = """
def process(raw: str) -> None:
    p = parse_pillar(raw)
"""
    findings = scan_source(code, "calc.py")
    assert len(findings) == 1
    assert findings[0].symbol == "parse_pillar"
    _check_diagnostic_fields(findings[0], "PILLAR_PARSER_CALL")


def test_pillar_parser_definition_violation() -> None:
    """Verify defining defensive pillar parser triggers PILLAR_PARSER_DEF."""
    code = """
def _parse_pillar(raw: str) -> str:
    return raw
"""
    findings = scan_source(code, "calc.py")
    assert len(findings) == 1
    assert findings[0].symbol == "_parse_pillar"
    _check_diagnostic_fields(findings[0], "PILLAR_PARSER_DEF")


def test_function_default_suspicious_literal() -> None:
    """Verify function default argument containing suspicious literal triggers FUNCTION_DEFAULT."""
    code = """
def evaluate(gender: str = "Male") -> None:
    pass
"""
    findings = scan_source(code, "calc.py")
    assert len(findings) == 1
    assert findings[0].symbol == "evaluate"
    _check_diagnostic_fields(findings[0], "FUNCTION_DEFAULT")


def test_bool_or_fallback_violation() -> None:
    """Verify boolean OR fallback with suspicious literal triggers BOOL_OR_FALLBACK."""
    code = """
def pick_tier(raw_tier: str | None) -> str:
    return raw_tier or "Balanced"
"""
    findings = scan_source(code, "calc.py")
    assert len(findings) == 1
    _check_diagnostic_fields(findings[0], "BOOL_OR_FALLBACK")


def test_model_field_default_violation() -> None:
    """Verify model declaring calculation field with synthetic default triggers MODEL_FIELD_DEFAULT."""
    code = """
from pydantic import BaseModel, Field

class ChartResult(BaseModel):
    day_master: str = "Jia"
"""
    findings = scan_source(code, "calc.py")
    assert len(findings) == 1
    assert findings[0].symbol == "ChartResult.day_master"
    _check_diagnostic_fields(findings[0], "MODEL_FIELD_DEFAULT")


def test_clean_strict_model_access() -> None:
    """Verify strict attribute access without fallbacks produces zero findings."""
    code = """
from pydantic import BaseModel

class ChartData(BaseModel):
    day_master: str
    element: str

def inspect_chart(chart: ChartData) -> str:
    return chart.day_master
"""
    findings = scan_source(code, "calc.py")
    assert len(findings) == 0


def _assert_path_diagnostic(res: list[str]) -> None:
    assert len(res) >= 1
    assert isinstance(res[0], str)
    assert f"[{RULE_ID}]" in res[0]
    assert "• WHAT:" in res[0]


def test_check_deadly_defaults_paths(tmp_path: Path) -> None:
    """Verify file and dir checking for deadly defaults returning formatted diagnostics."""
    d_dir = tmp_path / "defaults_check"
    d_dir.mkdir(parents=True, exist_ok=True)
    clean_file = d_dir / "clean.py"
    clean_file.write_text("def f(x: int) -> int: return x\n", encoding="utf-8")
    dirty_file = d_dir / "dirty.py"
    dirty_file.write_text("def f(chart: dict) -> str: return chart.get('dm', 'Jia')\n", encoding="utf-8")

    assert len(check_deadly_defaults(clean_file)) == 0
    _assert_path_diagnostic(check_deadly_defaults(dirty_file))


def _assert_summary(summary: object) -> None:
    assert getattr(summary, "scanned_files") == 1
    assert getattr(summary, "total_violations") >= 1


def test_scan_deadly_defaults_summary(tmp_path: Path) -> None:
    """Verify scan_deadly_defaults builds aggregated scan summary."""
    d_dir = tmp_path / "defaults_summary"
    d_dir.mkdir(parents=True, exist_ok=True)
    dirty_file = d_dir / "dirty.py"
    dirty_file.write_text("def f(chart: dict) -> str: return chart.get('dm', 'Jia')\n", encoding="utf-8")

    summary = scan_deadly_defaults([str(d_dir)])
    _assert_summary(summary)
    assert isinstance(summary.violations[0], DeadlyDefaultFinding)


def test_nonexistent_path_handling() -> None:
    """Verify check_deadly_defaults handles nonexistent path gracefully."""
    res = check_deadly_defaults("nonexistent_path_12345.py")
    assert len(res) == 1
    assert "Path not found" in res[0]
