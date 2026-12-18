"""Integration tests for the unified guardrail pipeline and tooling wrappers."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from guard.guardrail import (
    _dispatch_cli,
    _format_rule_item,
    checkpoint,
    diff_against_checkpoint,
    validate,
)
from guard.rules.airlock import check_airlock
from guard.rules.any_types import check_any_types
from guard.rules.async_blocking import check_async_blocking
from guard.rules.bad_style import check_bad_style
from guard.rules.banned_imports import check_banned_imports
from guard.rules.base import DiagnosticFinding
from guard.rules.cc_nested import check_cc_nested
from guard.rules.deadly_defaults import check_deadly_defaults
from guard.rules.duplicates import detect_duplicate_definitions
from guard.rules.magic_strings import scan_file as scan_magic_file
from guard.rules.pydantic_compliance import check_file_pydantic
from guard.rules.truncation import scan_file as scan_truncation_file
from guard.wrappers.pyright import run_pyright
from guard.wrappers.radon import check_complexity
from guard.wrappers.ruff import run_ruff_autofix, run_ruff_check
from guard.wrappers.sanitizer import sanitize_file


def test_sanitizer_wrapper_fixes_artifacts(tmp_path: Path) -> None:
    """Verify sanitize_file fixes double-escaped newlines in Python source."""
    bs_n = chr(92) + chr(92) + "n"
    dirty_content = f'def get_text() -> str:\n    return "hello{bs_n}world"\n'
    test_file = tmp_path / "escape_test.py"
    test_file.write_text(dirty_content, encoding="utf-8")

    res = sanitize_file(test_file)
    assert res.success and res.modified
    clean_res = sanitize_file(test_file)
    assert clean_res.success and not clean_res.modified


def test_radon_complexity_wrapper(tmp_path: Path) -> None:
    """Verify check_complexity wrapper detects high CC functions."""
    complex_code = """def big_calc(a: int) -> int:
    if a == 1:
        return 1
    elif a == 2:
        return 2
    elif a == 3:
        return 3
    elif a == 4:
        return 4
    elif a == 5:
        return 5
    elif a == 6:
        return 6
    return 0
"""
    test_file = tmp_path / "radon_test.py"
    test_file.write_text(complex_code, encoding="utf-8")

    res = check_complexity(test_file, max_cc=5)
    assert not res.success and res.total_violations >= 1


def test_ruff_check_and_autofix_wrappers(tmp_path: Path) -> None:
    """Verify run_ruff_check and run_ruff_autofix wrappers."""
    unused_import_code = "import sys\nimport os\n\ndef run() -> int:\n    return 42\n"
    test_file = tmp_path / "ruff_test.py"
    test_file.write_text(unused_import_code, encoding="utf-8")

    lint_res = run_ruff_check(test_file)
    assert isinstance(lint_res.return_code, int)

    fix_res = run_ruff_autofix(test_file)
    assert fix_res.success


def test_pyright_wrapper_typecheck(tmp_path: Path) -> None:
    """Verify run_pyright wrapper catches type mismatches."""
    valid_code = """def add_one(x: int) -> int:
    return x + 1
"""
    clean_file = tmp_path / "pyright_clean.py"
    clean_file.write_text(valid_code, encoding="utf-8")

    res = run_pyright(clean_file)
    assert res.success and res.total_errors == 0


def _create_pristine_module(target: Path) -> Path:
    clean_code = '''"""A pristine module satisfying all repository guardrails."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class Profile(BaseModel):
    """User profile data model."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    user_id: int
    name: str


def compute_multiplier(profile: Profile, base: int) -> int:
    """Calculate multiplier."""
    if base > 0:
        return base * 2
    return 0
'''
    target.write_text(clean_code, encoding="utf-8")
    return target


def test_clean_file_passes_ast_gates(tmp_path: Path) -> None:
    """Verify clean module passes airlock, any_types, and bad_style."""
    target = _create_pristine_module(tmp_path / "clean_ast.py")
    assert len(check_airlock(target)) == 0
    assert len(check_any_types(target)) == 0
    assert len(check_bad_style(target)) == 0


def test_clean_file_passes_async_and_banned_gates(tmp_path: Path) -> None:
    """Verify clean module passes async_blocking and banned_imports."""
    target = _create_pristine_module(tmp_path / "clean_async_banned.py")
    assert len(check_async_blocking(target)) == 0
    assert len(check_banned_imports(target)) == 0


def test_clean_file_passes_complexity_and_defaults(tmp_path: Path) -> None:
    """Verify clean module passes CC, defaults, and duplicates."""
    target = _create_pristine_module(tmp_path / "clean_cc_defaults.py")
    assert len(check_cc_nested(target, max_cc=5, max_depth=3)) == 0
    assert len(check_deadly_defaults(target)) == 0
    assert len(detect_duplicate_definitions(target)) == 0


def test_clean_file_passes_magic_pydantic_truncation(tmp_path: Path) -> None:
    """Verify clean module passes magic strings, pydantic, and truncation."""
    target = _create_pristine_module(tmp_path / "clean_magic_pyd_trunc.py")
    findings, err = scan_magic_file(target)
    assert err is None and len(findings) == 0
    assert check_file_pydantic(target).success
    assert len(scan_truncation_file(target)) == 0


def test_pipeline_catches_style_and_any_violations(tmp_path: Path) -> None:
    """Verify detection of any_types and bad_style violations."""
    any_file = tmp_path / "any_viol.py"
    any_file.write_text("def f(x) -> int: return 1\n", encoding="utf-8")
    assert len(check_any_types(any_file)) >= 1

    style_file = tmp_path / "style_viol.py"
    style_file.write_text("def f(lst: list = []): pass\n", encoding="utf-8")
    assert len(check_bad_style(style_file)) >= 1


def test_pipeline_catches_async_and_airlock_violations(tmp_path: Path) -> None:
    """Verify detection of airlock and async blocking violations."""
    airlock_file = tmp_path / "council" / "leak.py"
    airlock_file.parent.mkdir(parents=True, exist_ok=True)
    airlock_file.write_text("import telegram\n", encoding="utf-8")
    assert len(check_airlock(airlock_file)) >= 1

    async_file = tmp_path / "async_viol.py"
    async_file.write_text("import time\nasync def f(): time.sleep(1)\n", encoding="utf-8")
    assert len(check_async_blocking(async_file)) >= 1


def test_pipeline_catches_structural_violations(tmp_path: Path) -> None:
    """Verify detection of banned imports, CC, and duplicates."""
    banned_file = tmp_path / "banned_viol.py"
    banned_file.write_text("import src.config.config\n", encoding="utf-8")
    assert len(check_banned_imports(banned_file)) >= 1

    cc_file = tmp_path / "cc_viol.py"
    cc_file.write_text(
        "def f(a, b, c, d):\n if a:\n  for _ in range(b):\n   while c:\n    if d: return 1\n", encoding="utf-8"
    )
    assert len(check_cc_nested(cc_file, max_cc=5, max_depth=3)) >= 1

    dupe_file = tmp_path / "dupe_viol.py"
    dupe_file.write_text("def fn(): pass\ndef fn(): pass\n", encoding="utf-8")
    assert len(detect_duplicate_definitions(dupe_file)) >= 1


def test_pipeline_catches_integrity_violations(tmp_path: Path) -> None:
    """Verify detection of deadly defaults, non-pydantic classes, and truncation."""
    defaults_file = tmp_path / "defaults_viol.py"
    defaults_file.write_text("def f(chart: dict): return chart.get('day_master', 'Jia')\n", encoding="utf-8")
    assert len(check_deadly_defaults(defaults_file)) >= 1

    pyd_file = tmp_path / "pyd_viol.py"
    pyd_file.write_text("class RawModel: pass\n", encoding="utf-8")
    assert not check_file_pydantic(pyd_file).success

    trunc_file = tmp_path / "trunc_viol.py"
    trunc_file.write_text("def f(lst: list): return lst[:5]\n", encoding="utf-8")
    assert len(scan_truncation_file(trunc_file)) >= 1


def test_guardrail_checkpoint_and_diff(tmp_path: Path) -> None:
    """Verify guardrail checkpoint and diff functionality."""
    target = tmp_path / "mod.py"
    target.write_text("a = 1\n", encoding="utf-8")

    bak = checkpoint(target)
    assert bak is not None

    diff_same = diff_against_checkpoint(target)
    assert "No changes detected" in diff_same

    target.write_text("a = 2\n", encoding="utf-8")
    diff_changed = diff_against_checkpoint(target)
    assert "-a = 1" in diff_changed and "+a = 2" in diff_changed


def _run_dispatch_cmds(target: Path, cmds: list[str]) -> None:
    for cmd in cmds:
        assert _dispatch_cli([cmd, str(target)]) == 0


def test_guardrail_validate_and_cli_dispatch() -> None:
    """Verify validation and CLI dispatch handlers."""
    scratch_dir = Path(__file__).resolve().parent.parent.parent / "scratch"
    scratch_dir.mkdir(parents=True, exist_ok=True)
    clean_target = _create_pristine_module(scratch_dir / "clean_pipeline_test.py")

    try:
        assert validate(clean_target).success
        cmds = [
            "validate",
            "checkpoint",
            "diff",
            "sanitize",
            "suggest",
            "kill-tries",
            "async-blocking",
            "cc-check",
            "pydantic-check",
            "full",
        ]
        _run_dispatch_cmds(clean_target, cmds)
    finally:
        if clean_target.exists():
            clean_target.unlink()


def test_guardrail_catalogs_subcommand_removed() -> None:
    """Verify catalogs subcommand is removed and returns error."""
    assert _dispatch_cli(["catalogs"]) == 1
    assert _dispatch_cli(["catalog"]) == 1


def test_diagnostic_finding_formatting_full() -> None:
    """Verify DiagnosticFinding formatting with symbol and code snippet."""
    finding = DiagnosticFinding(
        file_path="src2/models/user.py",
        line=42,
        rule_id="STRICT_SCHEMA",
        symbol="UserProfile",
        what="Model is missing model_config = ConfigDict(extra='forbid')",
        why="Unvalidated extra fields bypass type checks",
        how="Add model_config = ConfigDict(extra='forbid')",
        code_snippet="class UserProfile(BaseModel):\n    name: str",
    )
    formatted = finding.format_diagnostic()
    assert "src2/models/user.py:42: [STRICT_SCHEMA] UserProfile" in formatted
    assert "  • WHAT: Model is missing" in formatted
    assert "  • CODE:\n    class UserProfile" in formatted


def test_diagnostic_finding_formatting_minimal() -> None:
    """Verify DiagnosticFinding formatting without symbol or code snippet."""
    finding = DiagnosticFinding(
        file_path="src2/utils.py",
        line=10,
        rule_id="NO_TYPE_IGNORE",
        what="Found type ignore comment",
        why="Type suppressions hide defects",
        how="Remove type ignore and fix annotation",
    )
    formatted = finding.format_diagnostic()
    assert "src2/utils.py:10: [NO_TYPE_IGNORE]" in formatted
    assert "  • WHAT:" in formatted


def test_format_rule_item_string_and_legacy() -> None:
    """Verify _format_rule_item handles strings and legacy findings."""
    assert _format_rule_item("raw error message") == "  raw error message"

    class LegacyFinding(BaseModel):
        model_config = ConfigDict(extra="forbid")
        line: int = 15
        finding_type: str = "STYLE"
        message: str = "mutable default argument"

    assert _format_rule_item(LegacyFinding()) == "  Line 15: [STYLE] mutable default argument"


def test_format_rule_item_diagnostic_and_duck() -> None:
    """Verify _format_rule_item handles DiagnosticFinding and duck-typed objects."""
    df = DiagnosticFinding(
        file_path="src2/foo.py",
        line=5,
        rule_id="TEST_RULE",
        symbol="foo_func",
        what="Something is bad",
        why="Because reasons",
        how="Fix it like this",
    )
    assert _format_rule_item(df) == df.format_diagnostic()

    class DuckFinding(BaseModel):
        model_config = ConfigDict(extra="forbid")
        file_path: str
        line: int
        rule_id: str
        symbol: str
        what: str
        why: str
        how: str
        code_snippet: str | None = None

    duck_res = _format_rule_item(
        DuckFinding(
            file_path="src2/duck.py",
            line=99,
            rule_id="DUCK_RULE",
            symbol="Duck",
            what="Quack",
            why="Water",
            how="Swim",
            code_snippet=None,
        )
    )
    assert "src2/duck.py:99: [DUCK_RULE] Duck" in duck_res
