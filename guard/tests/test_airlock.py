"""Unit tests for guard.rules.airlock (Ingress Airlock and Split-Brain Ingress violations)."""

from __future__ import annotations

from pathlib import Path

from guard.rules.airlock import (
    AirlockFinding,
    check_airlock,
    check_sandbox_boundary,
    is_engine_path,
    is_interface_path,
    is_outside_workspace,
    is_readonly_src,
    is_transformer_path,
    scan_airlock_paths,
    scan_source,
)
from guard.rules.base import DiagnosticFinding


def test_engine_path_posix() -> None:
    """Verify engine path classifier detects posix engine paths."""
    assert is_engine_path("council/calc.py")
    assert not is_engine_path("api/bot.py")


def test_engine_path_windows() -> None:
    """Verify engine path classifier detects windows engine paths."""
    assert is_engine_path("council\\calc.py")
    assert not is_engine_path("api\\bot.py")


def test_interface_and_transformer_classifiers() -> None:
    """Verify interface and transformer path classifiers."""
    assert is_interface_path("api/bot.py")
    assert is_interface_path("api\\webhooks.py")
    assert is_transformer_path("council/transformer.py")


def test_readonly_src_classifier(tmp_path: Path) -> None:
    """Verify read-only src classifier identifies src vs council."""
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    assert is_readonly_src(ws / "src" / "legacy.py", workspace_root=ws)
    assert not is_readonly_src(ws / "council" / "calc.py", workspace_root=ws)


def test_outside_workspace_classifier(tmp_path: Path) -> None:
    """Verify outside workspace classifier identifies boundaries."""
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    assert is_outside_workspace(tmp_path / "outside.py", workspace_root=ws)
    assert not is_outside_workspace(ws / "council" / "calc.py", workspace_root=ws)


def _assert_diag_headers(diag: str) -> None:
    assert "• WHAT:" in diag
    assert "• WHY:" in diag
    assert "• HOW:" in diag


def _assert_sandbox_finding(
    finding: AirlockFinding,
    rule_id: str,
    symbol: str,
    what_substr: str,
) -> None:
    assert isinstance(finding, DiagnosticFinding)
    assert finding.rule_id == rule_id
    assert finding.symbol == symbol
    assert what_substr in finding.what


def test_sandbox_boundary_outside(tmp_path: Path) -> None:
    """Verify check_sandbox_boundary detects files outside workspace."""
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    outside_target = tmp_path / "outside.py"
    outside_findings = check_sandbox_boundary(outside_target, workspace_root=ws)
    assert len(outside_findings) == 1
    _assert_sandbox_finding(outside_findings[0], "SANDBOX_VIOLATION", str(outside_target), "outside workspace")
    _assert_diag_headers(outside_findings[0].format_diagnostic())


def test_sandbox_boundary_src_and_clean(tmp_path: Path) -> None:
    """Verify check_sandbox_boundary flags src/ and allows council/."""
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    src_target = ws / "src" / "test.py"
    src_findings = check_sandbox_boundary(src_target, workspace_root=ws)
    assert len(src_findings) == 1
    _assert_sandbox_finding(src_findings[0], "READONLY_SRC_VIOLATION", str(src_target), "read-only directory 'src/'")
    _assert_diag_headers(src_findings[0].format_diagnostic())
    assert len(check_sandbox_boundary(ws / "council" / "calc.py", workspace_root=ws)) == 0


def test_raw_dict_literal_passed_to_calculator() -> None:
    """Verify raw dict literal passed to an engine calculator triggers RAW_DICT_INGRESS."""
    code = """
def run_flow() -> None:
    score_day({"dm": "Jia"})
"""
    findings = scan_source(code, "api/handlers.py")
    assert len(findings) == 1
    assert findings[0].finding_type == "RAW_DICT_INGRESS"
    assert isinstance(findings[0], DiagnosticFinding)


def test_raw_dict_finding_diagnostic_format() -> None:
    """Verify RAW_DICT_INGRESS formats diagnostic with What/Why/How."""
    code = """
def run_flow() -> None:
    score_day({"dm": "Jia"})
"""
    findings = scan_source(code, "api/handlers.py")
    diag = findings[0].format_diagnostic()
    assert "• WHAT:" in diag
    assert "• WHY:" in diag
    assert "• HOW:" in diag


def test_untransformed_ingress_variable() -> None:
    """Verify suspicious variable passed to calculator in interface triggers UNTRANSFORMED_INGRESS."""
    code = """
def handle_request(user_dict: dict) -> None:
    run_full_engine(user_dict)
"""
    findings = scan_source(code, "api/handlers.py")
    assert len(findings) == 1
    assert findings[0].finding_type == "UNTRANSFORMED_INGRESS"
    assert "user_dict" in findings[0].what


def test_safe_transformer_call_is_allowed() -> None:
    """Verify safe transformer wrappers do not trigger UNTRANSFORMED_INGRESS."""
    code = """
def handle_request(user_dict: dict) -> None:
    run_full_engine(to_chart_profile(user_dict))
"""
    findings = scan_source(code, "api/handlers.py")
    assert len(findings) == 0


def test_safe_pydantic_model_init_call_is_allowed() -> None:
    """Verify ChartProfile model instantiation call is allowed when passed to calculator."""
    code = """
def handle_request(raw_data: str) -> None:
    run_full_engine(ChartProfile(raw_data))
"""
    findings = scan_source(code, "api/handlers.py")
    assert len(findings) == 0


def test_raw_dict_ingress_parameter_in_engine() -> None:
    """Verify engine function parameter accepting raw dict triggers RAW_DICT_INGRESS."""
    code = """
def calculate_matrix(raw_dict: dict[str, int]) -> int:
    return len(raw_dict)
"""
    findings = scan_source(code, "council/calc.py")
    assert len(findings) == 1
    assert findings[0].finding_type == "RAW_DICT_INGRESS"
    assert "raw_dict" in findings[0].what


def test_transformer_path_is_exempt_from_param_inspection() -> None:
    """Verify transformer.py inside engine is allowed to take raw dict inputs for transformation."""
    code = """
def transform_to_chart_profile(raw_dict: dict[str, int]) -> None:
    pass
"""
    findings = scan_source(code, "council/transformer.py")
    assert len(findings) == 0


def test_telegram_import_leak_in_engine() -> None:
    """Verify importing telegram packages in engine triggers TELEGRAM_LEAK_IN_ENGINE."""
    code_import = "import telegram\n"
    findings_import = scan_source(code_import, "council/models.py")
    assert len(findings_import) == 1
    assert findings_import[0].finding_type == "TELEGRAM_LEAK_IN_ENGINE"
    assert findings_import[0].rule_id == "TELEGRAM_LEAK_IN_ENGINE"


def test_telegram_from_import_leak_in_engine() -> None:
    """Verify from telegram import in engine triggers TELEGRAM_LEAK_IN_ENGINE."""
    code_from = "from telegram.ext import ContextTypes\n"
    findings_from = scan_source(code_from, "council/calc.py")
    assert len(findings_from) == 1
    assert findings_from[0].finding_type == "TELEGRAM_LEAK_IN_ENGINE"


def test_interface_import_leak_in_engine() -> None:
    """Verify importing api in engine triggers TELEGRAM_LEAK_IN_ENGINE."""
    code = "import api.webhooks\n"
    findings = scan_source(code, "council/rules.py")
    assert len(findings) == 1
    assert findings[0].finding_type == "TELEGRAM_LEAK_IN_ENGINE"


def test_telegram_type_param_leak_in_engine() -> None:
    """Verify accepting Telegram types as engine parameters triggers TELEGRAM_LEAK_IN_ENGINE."""
    code = """
def process_message(update: Update) -> None:
    pass
"""
    findings = scan_source(code, "council/calc.py")
    assert len(findings) == 1
    assert findings[0].finding_type == "TELEGRAM_LEAK_IN_ENGINE"
    assert "Update" in findings[0].what


def test_clean_engine_and_interface_files(tmp_path: Path) -> None:
    """Verify clean engine and interface files produce 0 findings."""
    clean_engine = tmp_path / "council" / "clean_calc.py"
    clean_engine.parent.mkdir(parents=True, exist_ok=True)
    clean_engine.write_text(
        """from pydantic import BaseModel\nclass CalculationInput(BaseModel):\n    value: int\n"""
        """def run_calc(inp: CalculationInput) -> int:\n    return inp.value * 2\n""",
        encoding="utf-8",
    )
    clean_iface = tmp_path / "api" / "clean_bot.py"
    clean_iface.parent.mkdir(parents=True, exist_ok=True)
    clean_iface.write_text("def execute_call() -> None:\n    pass\n", encoding="utf-8")

    assert check_airlock(clean_engine) == []
    assert check_airlock(clean_iface) == []


def test_check_airlock_directory_violation(tmp_path: Path) -> None:
    """Verify check_airlock directory scanning catches leaked imports."""
    eng_dir = tmp_path / "council"
    eng_dir.mkdir(parents=True, exist_ok=True)
    (eng_dir / "bad.py").write_text("import telegram\n", encoding="utf-8")

    findings = check_airlock(eng_dir)
    assert len(findings) == 1
    assert "TELEGRAM_LEAK_IN_ENGINE" in findings[0]


def test_check_airlock_directory_formatting(tmp_path: Path) -> None:
    """Verify check_airlock directory scanning formats What/Why/How."""
    eng_dir = tmp_path / "council"
    eng_dir.mkdir(parents=True, exist_ok=True)
    (eng_dir / "bad.py").write_text("import telegram\n", encoding="utf-8")

    findings = check_airlock(eng_dir)
    assert "• WHAT:" in findings[0]
    assert "• WHY:" in findings[0]
    assert "• HOW:" in findings[0]


def test_scan_airlock_paths_summary(tmp_path: Path) -> None:
    """Verify scan_airlock_paths generates correct summary statistics."""
    eng_dir = tmp_path / "council"
    eng_dir.mkdir(parents=True, exist_ok=True)
    (eng_dir / "bad.py").write_text("import telegram\n", encoding="utf-8")

    summary = scan_airlock_paths([str(eng_dir)])
    assert summary.scanned_files == 1
    assert summary.total_violations == 1
    assert summary.violations_by_type.get("TELEGRAM_LEAK_IN_ENGINE") == 1
    assert isinstance(summary.violations[0], AirlockFinding)
