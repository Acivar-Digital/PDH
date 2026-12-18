"""Unit tests for guard.rules.hallucinations (AST hallucination & drift scanner)."""

from __future__ import annotations

from pathlib import Path

from guard.rules.hallucinations import (
    HallucinationFinding,
    check_hallucinations,
    check_try_count,
    compare_call_signatures,
    compare_pydantic_fields,
    extract_calls,
    extract_imports,
    extract_model_field_usage,
    print_report,
    run_hallucination_check,
    validate_api_usage,
    validate_import_paths,
)


def _assert_diagnostic_sections(diag: str) -> None:
    assert "[HALLUCINATION_TRAP]" in diag
    assert "• WHAT:" in diag
    assert "• WHY:" in diag
    assert "• HOW:" in diag


def _assert_guidance_text(f: HallucinationFinding) -> None:
    expected_what_prefix = "Hallucinated token, fake mock, or non-existent engine module reference detected:"
    expected_why_prefix = "Hallucinated imports or fabricated engine APIs break runtime execution"
    expected_how_prefix = "1. Verify the module exists in src2/"
    assert expected_what_prefix in f.what and expected_why_prefix in f.why and expected_how_prefix in f.how


def _assert_finding_meta(f: HallucinationFinding, expected_type: str, expected_sym: str) -> None:
    assert (f.finding_type, f.symbol, f.rule_id) == (expected_type, expected_sym, "HALLUCINATION_TRAP")
    _assert_guidance_text(f)


def test_extract_model_field_usage(tmp_path: Path) -> None:
    """Verify extract_model_field_usage maps object names to their accessed attributes."""
    file_path = tmp_path / "model_usage.py"
    file_path.write_text(
        """def read_profile(chart_profile) -> None:
    dm = chart_profile.day_master
    elem = chart_profile.element
""",
        encoding="utf-8",
    )
    usage = extract_model_field_usage(str(file_path))
    assert "chart_profile" in usage
    assert usage["chart_profile"] == {"day_master", "element"}


def test_extract_imports(tmp_path: Path) -> None:
    """Verify extract_imports extracts imported symbol names and module paths."""
    file_path = tmp_path / "imports.py"
    file_path.write_text(
        """from src2.engine.calc import score_day, run_pydantic_engine
from pydantic import BaseModel
""",
        encoding="utf-8",
    )
    imports = extract_imports(str(file_path))
    assert imports.get("score_day") == "src2.engine.calc"
    assert imports.get("BaseModel") == "pydantic"


def test_extract_calls(tmp_path: Path) -> None:
    """Verify extract_calls captures function names, line numbers, and argument counts."""
    file_path = tmp_path / "calls.py"
    file_path.write_text(
        """def run() -> None:
    calculate(1, 2, 3)
""",
        encoding="utf-8",
    )
    calls = extract_calls(str(file_path))
    assert len(calls) == 1
    assert calls[0][0] == "calculate"
    assert calls[0][2] == 3


def test_compare_pydantic_fields_hallucinated_and_missing(tmp_path: Path) -> None:
    """Verify compare_pydantic_fields identifies hallucinated and missing fields on known models."""
    orig_file = tmp_path / "orig.py"
    orig_file.write_text(
        "def f(chart_profile):\n    a = chart_profile.day_master\n    b = chart_profile.element\n",
        encoding="utf-8",
    )

    ref_file = tmp_path / "ref.py"
    ref_file.write_text(
        "def f(chart_profile):\n    a = chart_profile.day_master\n    c = chart_profile.invented_field\n",
        encoding="utf-8",
    )

    findings = compare_pydantic_fields(orig_file, ref_file)
    assert len(findings) == 2
    _assert_finding_meta(findings[0], "HALLUCINATED_FIELD", "chart_profile")
    _assert_finding_meta(findings[1], "MISSING_FIELD", "chart_profile")


def test_compare_pydantic_fields_new_object(tmp_path: Path) -> None:
    """Verify new known pydantic object introduced in refactored code triggers NEW_OBJECT."""
    orig_file = tmp_path / "orig.py"
    orig_file.write_text("def f(): pass\n", encoding="utf-8")

    ref_file = tmp_path / "ref.py"
    ref_file.write_text(
        "def f(interaction_results):\n    x = interaction_results.clashes\n",
        encoding="utf-8",
    )

    findings = compare_pydantic_fields(orig_file, ref_file)
    assert len(findings) == 1
    _assert_finding_meta(findings[0], "NEW_OBJECT", "interaction_results")
    assert "unknown object reference 'interaction_results'" in findings[0].what


def test_validate_import_paths_invalid_symbol(tmp_path: Path) -> None:
    """Verify importing a non-existent symbol from council triggers INVALID_IMPORT."""
    ref_file = tmp_path / "bad_import.py"
    ref_file.write_text(
        "from council import NonExistentSymbol\n",
        encoding="utf-8",
    )
    findings = validate_import_paths(ref_file)
    assert len(findings) == 1
    _assert_finding_meta(findings[0], "INVALID_IMPORT", "NonExistentSymbol")
    assert "invalid import: Symbol 'NonExistentSymbol' does not exist in module 'council'" in findings[0].what


def test_validate_api_usage_suspicious_get(tmp_path: Path) -> None:
    """Verify .get() on imported non-dict object triggers SUSPICIOUS_API_USAGE."""
    ref_file = tmp_path / "suspicious_get.py"
    ref_file.write_text(
        "from src2.engine.rules import RuleEngine\n\ndef run():\n    RuleEngine.get('key')\n",
        encoding="utf-8",
    )
    findings = validate_api_usage(ref_file)
    assert len(findings) == 1
    _assert_finding_meta(findings[0], "SUSPICIOUS_API_USAGE", "RuleEngine")
    assert "suspicious API usage: '.RuleEngine.get()'" in findings[0].what


def test_compare_call_signatures_drift(tmp_path: Path) -> None:
    """Verify argument count changes trigger CALL_SIGNATURE_DRIFT."""
    orig_file = tmp_path / "orig_sig.py"
    orig_file.write_text("calc_score(a, b)\n", encoding="utf-8")

    ref_file = tmp_path / "ref_sig.py"
    ref_file.write_text("calc_score(a, b, c, d)\n", encoding="utf-8")

    findings = compare_call_signatures(orig_file, ref_file)
    assert len(findings) == 1
    _assert_finding_meta(findings[0], "CALL_SIGNATURE_DRIFT", "calc_score")
    assert "call to 'calc_score' has 4 args, original used 2" in findings[0].what


def test_check_try_count_excessive(tmp_path: Path) -> None:
    """Verify excessive try blocks (>= 3) trigger EXCESSIVE_TRY_BLOCKS."""
    bad_file = tmp_path / "excessive_try.py"
    bad_file.write_text(
        "def test_fn():\n"
        "    try:\n"
        "        a = 1\n"
        "    except Exception:\n"
        "        pass\n"
        "    try:\n"
        "        b = 2\n"
        "    except Exception:\n"
        "        pass\n"
        "    try:\n"
        "        c = 3\n"
        "    except Exception:\n"
        "        pass\n",
        encoding="utf-8",
    )
    findings = check_try_count(bad_file)
    assert len(findings) == 1
    _assert_finding_meta(findings[0], "EXCESSIVE_TRY_BLOCKS", "try_blocks")
    assert "excessive try blocks detected: TRY COUNT = 3 (>= 3)" in findings[0].what


def test_run_hallucination_check_clean(tmp_path: Path) -> None:
    """Verify run_hallucination_check orchestrates all hallucination scanners on clean file."""
    ref_file = tmp_path / "clean_ref.py"
    ref_file.write_text(
        "def compute_square(x: int) -> int:\n    return x * x\n",
        encoding="utf-8",
    )
    report = run_hallucination_check(ref_file)
    assert report.total_findings == 0
    assert len(report.errors) == 0


def test_run_hallucination_check_missing_file(tmp_path: Path) -> None:
    """Verify run_hallucination_check handles non-existent file cleanly."""
    missing_file = tmp_path / "does_not_exist.py"
    report = run_hallucination_check(missing_file)
    assert report.total_findings == 0
    assert len(report.errors) == 1
    assert "Target file does not exist" in report.errors[0]


def test_check_hallucinations_diagnostics(tmp_path: Path) -> None:
    """Verify check_hallucinations returns formatted diagnostic strings."""
    bad_file = tmp_path / "bad_code.py"
    bad_file.write_text(
        "from src2.engine import FakeModuleSymbol\n",
        encoding="utf-8",
    )
    diagnostics = check_hallucinations(bad_file)
    assert len(diagnostics) == 1
    _assert_diagnostic_sections(diagnostics[0])


def test_print_report(capsys: object, tmp_path: Path) -> None:
    """Verify print_report outputs clean diagnostic summaries."""
    clean_file = tmp_path / "clean.py"
    clean_file.write_text("x = 1\n", encoding="utf-8")
    report = run_hallucination_check(clean_file)
    print_report(report)
