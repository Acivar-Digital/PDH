"""Unit tests for guard.rules.banned_fallbacks (detection of swallowed calculation failures in except blocks)."""

from __future__ import annotations

from pathlib import Path

from guard.rules.banned_fallbacks import (
    RULE_ID,
    BannedFallbackFinding,
    check_banned_fallbacks,
    scan_source,
)

SAMPLE_CODE = """
def calculate_strength(score: int) -> int | None:
    try:
        return 100 // score
    except ZeroDivisionError:
        return None
"""


def _check_core_fields(finding: BannedFallbackFinding) -> None:
    assert finding.rule_id == RULE_ID
    assert finding.symbol == "calculate_strength"
    assert finding.finding_type == "NONE_RETURN"


def _check_guidance_text(finding: BannedFallbackFinding) -> None:
    assert "calculate_strength" in finding.what
    assert "return None" in finding.what
    assert "fabricates false destiny calculations" in finding.why
    assert "raise BaziCalculationError" in finding.how


def test_except_return_none_fields() -> None:
    """Verify except returning None produces expected finding fields."""
    findings = scan_source(SAMPLE_CODE, "test.py")
    assert len(findings) == 1
    _check_core_fields(findings[0])


def test_except_return_none_guidance() -> None:
    """Verify except returning None produces what/why/how guidance."""
    findings = scan_source(SAMPLE_CODE, "test.py")
    assert len(findings) == 1
    _check_guidance_text(findings[0])


def test_except_return_none_diagnostic() -> None:
    """Verify formatted diagnostic output."""
    findings = scan_source(SAMPLE_CODE, "test.py")
    diag = findings[0].format_diagnostic()
    assert "test.py:6: [BANNED_FALLBACK] calculate_strength" in diag
    assert "• WHAT:" in diag
    assert "• WHY:" in diag
    assert "• HOW:" in diag


def test_except_bare_return_flagged() -> None:
    """Verify except with bare return is flagged."""
    code = """
def calculate_strength(score: int) -> None:
    try:
        process(score)
    except Exception:
        return
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    assert findings[0].symbol == "calculate_strength"
    assert findings[0].finding_type == "NONE_RETURN"


def test_except_return_empty_string_flagged() -> None:
    """Verify except returning empty string is flagged."""
    code = """
def get_tag(val: str) -> str:
    try:
        return val.upper()
    except AttributeError:
        return ""
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    assert findings[0].symbol == "get_tag"
    assert findings[0].finding_type == "EMPTY_STRING_RETURN"


def test_except_return_zero_flagged() -> None:
    """Verify except returning 0 or False is flagged."""
    code = """
def parse_count(val: str) -> int:
    try:
        return int(val)
    except ValueError:
        return 0
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    assert findings[0].symbol == "parse_count"
    assert findings[0].finding_type == "ZERO_OR_FALSE_RETURN"


def test_except_return_empty_dict_and_list_flagged() -> None:
    """Verify except returning empty collections is flagged."""
    code = """
def parse_items(raw: str) -> list[str]:
    try:
        return raw.split(",")
    except Exception:
        return []
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    assert findings[0].symbol == "parse_items"
    assert findings[0].finding_type == "EMPTY_CONTAINER_RETURN"


def test_except_return_container_call_flagged() -> None:
    """Verify except returning dict() or list() constructor is flagged."""
    code = """
def get_map(raw: str) -> dict[str, str]:
    try:
        return parse_map(raw)
    except Exception:
        return dict()
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    assert findings[0].symbol == "get_map"
    assert findings[0].finding_type == "EMPTY_CONTAINER_RETURN"


def test_except_return_empty_model_flagged() -> None:
    """Verify except returning Model() instance is flagged."""
    code = """
def compute_chart(data: str) -> ChartResult:
    try:
        return run_engine(data)
    except Exception:
        return ChartResult()
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    assert findings[0].symbol == "compute_chart"
    assert findings[0].finding_type == "EMPTY_MODEL_RETURN"


def test_class_method_scope_tracked() -> None:
    """Verify class method symbols are tracked as Class::method."""
    code = """
class ChartService:
    def compute(self, data: str) -> None:
        try:
            run(data)
        except Exception:
            return None
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    assert findings[0].symbol == "ChartService::compute"


def test_except_re_raise_passes() -> None:
    """Verify except blocks that re-raise or raise new errors pass cleanly."""
    code = """
def compute_chart(data: str) -> ChartResult:
    try:
        return run_engine(data)
    except ValueError as exc:
        raise RuntimeError("Calculation failed") from exc
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 0


def test_clean_file_scan_with_tmp_path(tmp_path: Path) -> None:
    """Verify clean file produces zero violations."""
    clean_file = tmp_path / "clean_calc.py"
    clean_file.write_text(
        "def run_math(x: int) -> int:\n"
        "    try:\n"
        "        return 10 // x\n"
        "    except ZeroDivisionError:\n"
        "        raise ValueError('Invalid denominator')\n",
        encoding="utf-8",
    )
    violations = check_banned_fallbacks(clean_file)
    assert len(violations) == 0


def test_bad_file_scan_with_tmp_path(tmp_path: Path) -> None:
    """Verify bad file produces formatted diagnostic violation."""
    bad_file = tmp_path / "bad_calc.py"
    bad_file.write_text(
        "def run_math(x: int) -> int:\n"
        "    try:\n"
        "        return 10 // x\n"
        "    except ZeroDivisionError:\n"
        "        return 0\n",
        encoding="utf-8",
    )
    violations = check_banned_fallbacks(bad_file)
    assert len(violations) == 1
    assert "[BANNED_FALLBACK]" in violations[0]
    assert "• WHAT:" in violations[0]


def test_nonexistent_file_handling() -> None:
    """Verify check_banned_fallbacks handles missing file gracefully."""
    violations = check_banned_fallbacks("nonexistent_calc_file_987.py")
    assert len(violations) == 1
    assert "File not found" in violations[0]
