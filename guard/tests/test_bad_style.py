"""Unit tests for guard.rules.bad_style (mutable defaults, type hints, unsafe open, slop exceptions)."""

from __future__ import annotations

from pathlib import Path

from guard.rules.bad_style import (
    check_bad_style,
    scan_source,
)
from guard.rules.base import DiagnosticFinding


def _verify_finding_identity(finding: DiagnosticFinding) -> None:
    assert finding.rule_id == "BAD_STYLE"
    assert finding.symbol == "append_item"


def _verify_finding_messages(finding: DiagnosticFinding) -> None:
    assert "Mutable default argument in function 'append_item'" in finding.what
    assert "Mutable default arguments" in finding.why
    assert "Use `None` as the default" in finding.how


def _verify_diagnostic_format(diag: str) -> None:
    assert "• WHAT:" in diag
    assert "• WHY:" in diag
    assert "• HOW:" in diag


def test_mutable_default_list() -> None:
    """Verify mutable list default parameter is detected."""
    code = """
def append_item(val: int, items: list[int] = []) -> list[int]:
    items.append(val)
    return items
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _verify_finding_identity(findings[0])
    _verify_finding_messages(findings[0])
    _verify_diagnostic_format(findings[0].format_diagnostic())


def test_mutable_default_dict() -> None:
    """Verify mutable dict default parameter is detected."""
    code = """
def record_entry(key: str, cache: dict[str, str] = {}) -> str:
    return cache.get(key, "")
"""
    findings = scan_source(code, "test.py")
    assert any("Mutable default argument" in f.what for f in findings)


def test_mutable_default_set() -> None:
    """Verify mutable set default parameter is detected."""
    code = """
def track_tags(tag: str, tags: set[str] = {"default"}) -> set[str]:
    tags.add(tag)
    return tags
"""
    findings = scan_source(code, "test.py")
    assert any("Mutable default argument" in f.what for f in findings)


def test_missing_return_type_hint() -> None:
    """Verify missing return type annotation triggers type hints finding."""
    code = """
def format_title(title: str):
    return title.title()
"""
    findings = scan_source(code, "test.py")
    assert any("missing parameter or return type annotations" in f.what for f in findings)


def test_missing_param_type_hint() -> None:
    """Verify missing parameter type annotation triggers type hints finding."""
    code = """
def add_numbers(a, b: int) -> int:
    return a + b
"""
    findings = scan_source(code, "test.py")
    assert any("missing parameter or return type annotations" in f.what for f in findings)


def test_init_and_new_exempt_from_return_hint() -> None:
    """Verify __init__ and __new__ do not require return type annotations."""
    code = """
class Worker:
    def __init__(self, name: str):
        self.name = name
"""
    findings = scan_source(code, "test.py")
    assert not any("missing parameter or return type annotations" in f.what for f in findings)


def test_unsafe_open_detected() -> None:
    """Verify open() called outside context managers triggers unsafe open finding."""
    code = """
def read_payload() -> str:
    handle = open("payload.json")
    return handle.read()
"""
    findings = scan_source(code, "test.py")
    assert any("open() called outside" in f.what for f in findings)


def test_safe_open_in_with_block() -> None:
    """Verify open() inside 'with' or 'async with' is permitted."""
    code = """
def read_payload() -> str:
    with open("payload.json", encoding="utf-8") as handle:
        return handle.read()
"""
    findings = scan_source(code, "test.py")
    assert not any("open() called outside" in f.what for f in findings)


def test_bare_except_detected() -> None:
    """Verify bare except clause triggers bare except finding."""
    code = """
def safe_execute() -> None:
    try:
        do_something()
    except:
        pass
"""
    findings = scan_source(code, "test.py")
    assert any("Bare 'except:'" in f.what for f in findings)


def test_swallowed_broad_exception_pass() -> None:
    """Verify broad Exception swallowed with pass triggers swallowed exception finding."""
    code = """
def safe_execute() -> None:
    try:
        do_something()
    except Exception:
        pass
"""
    findings = scan_source(code, "test.py")
    assert any("Broad exception caught and swallowed" in f.what for f in findings)


def test_swallowed_broad_exception_ellipsis() -> None:
    """Verify broad Exception swallowed with ellipsis triggers swallowed exception finding."""
    code = """
def safe_execute() -> None:
    try:
        do_something()
    except (Exception,):
        ...
"""
    findings = scan_source(code, "test.py")
    assert any("Broad exception caught and swallowed" in f.what for f in findings)


def test_legacy_type_alias_import() -> None:
    """Verify legacy TypeAlias import from typing is detected."""
    code = """
from typing import TypeAlias

type MyOther = str
"""
    findings = scan_source(code, "test.py")
    assert any("Legacy 'TypeAlias' import" in f.what for f in findings)


def test_legacy_type_alias_annotation() -> None:
    """Verify legacy TypeAlias annotation is detected."""
    code = """
import typing

UserId: typing.TypeAlias = int
"""
    findings = scan_source(code, "test.py")
    assert any("Legacy 'TypeAlias' annotation" in f.what for f in findings)


def test_handled_specific_exception_clean() -> None:
    """Verify handled specific exceptions with meaningful bodies pass cleanly."""
    code = """
import logging

logger = logging.getLogger(__name__)

def parse_val(raw: str) -> int | None:
    try:
        return int(raw)
    except ValueError as exc:
        logger.warning(f"Parse error: {exc}")
        return None
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 0


def _assert_dirty_findings(dirty_findings: list[str]) -> None:
    assert len(dirty_findings) >= 1
    assert isinstance(dirty_findings[0], str)
    _verify_diagnostic_format(dirty_findings[0])


def test_check_bad_style_file_and_dir(tmp_path: Path) -> None:
    """Verify check_bad_style scans both individual files and directory trees."""
    sub_dir = tmp_path / "style_test"
    sub_dir.mkdir(parents=True, exist_ok=True)

    clean_file = sub_dir / "clean.py"
    clean_file.write_text("def f(x: int) -> int:\n    return x\n", encoding="utf-8")
    assert len(check_bad_style(clean_file)) == 0

    dirty_file = sub_dir / "dirty.py"
    dirty_file.write_text("def f(items: list[int] = []) -> int:\n    return len(items)\n", encoding="utf-8")
    _assert_dirty_findings(check_bad_style(dirty_file))

    dir_findings = check_bad_style(sub_dir)
    assert len(dir_findings) >= 1
    assert "• WHAT:" in dir_findings[0]
