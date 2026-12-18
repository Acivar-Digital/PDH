"""Unit tests for guard.rules.banned_imports (banned legacy src/ imports)."""

from __future__ import annotations

from pathlib import Path

from guard.rules.banned_imports import (
    check_banned_imports,
    scan_source,
)
from guard.rules.base import DiagnosticFinding


def _verify_src_finding(finding: DiagnosticFinding) -> None:
    assert isinstance(finding, DiagnosticFinding)
    assert finding.rule_id == "BANNED_IMPORT"
    assert finding.symbol == "src"


def _verify_src_explanations(finding: DiagnosticFinding) -> None:
    assert "Banned module/symbol 'src'" in finding.what
    assert "Pydantic AI v2" in finding.why
    assert "1. Remove the banned import" in finding.how


def test_import_src_banned() -> None:
    """Verify 'import src' is detected as a banned import."""
    findings = scan_source("import src\n", "test.py")
    assert len(findings) == 1
    _verify_src_finding(findings[0])
    _verify_src_explanations(findings[0])


def test_import_src_diagnostic_format() -> None:
    """Verify diagnostic format contains all required tripartite sections."""
    findings = scan_source("import src\n", "test.py")
    assert len(findings) == 1
    diag = findings[0].format_diagnostic()
    assert "test.py:1: [BANNED_IMPORT] src" in diag
    assert "• WHAT:" in diag
    assert "• WHY:" in diag


def test_import_src_submodule_banned() -> None:
    """Verify 'import src.config' and 'import src.config.config' are detected."""
    code = "import src.config.config\n"
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    assert findings[0].rule_id == "BANNED_IMPORT"
    assert findings[0].symbol == "src.config.config"
    assert findings[0].code_snippet == "import src.config.config"


def test_from_src_import_banned() -> None:
    """Verify 'from src.config import Config' is detected."""
    code = "from src.config.config import Config\n"
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    assert findings[0].rule_id == "BANNED_IMPORT"
    assert findings[0].symbol == "src.config.config"
    assert "from src.config.config import Config" in (findings[0].code_snippet or "")


def test_allowed_council_and_standard_imports() -> None:
    """Verify imports from council stack, pydantic, standard library are allowed."""
    code = """
import sys
from pathlib import Path
from pydantic import BaseModel
import pydantic_ai
import fastapi
import logfire
import council
import core
import api
import memory
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 0


def test_baziforecaster_and_langchain_banned() -> None:
    """Verify baziforecaster and langchain imports are banned."""
    code = """
import baziforecaster
from baziforecaster.engine import calc
import langchain
from langchain.chains import LLMChain
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 4
    for f in findings:
        assert f.rule_id == "BANNED_IMPORT"
    symbols = [f.symbol for f in findings]
    assert "baziforecaster" in symbols
    assert "baziforecaster.engine" in symbols
    assert "langchain" in symbols
    assert "langchain.chains" in symbols


def _setup_test_files(base_dir: Path) -> tuple[Path, Path]:
    clean_file = base_dir / "clean.py"
    clean_file.write_text("import council\n", encoding="utf-8")
    dirty_file = base_dir / "dirty.py"
    dirty_file.write_text("import src.config\n", encoding="utf-8")
    return clean_file, dirty_file


def _verify_dirty_diagnostic(result: list[str]) -> None:
    assert len(result) == 1
    assert isinstance(result[0], str)
    assert "[BANNED_IMPORT] src.config" in result[0]
    assert "• WHAT: Banned module/symbol 'src.config'" in result[0]


def test_check_banned_imports_files(tmp_path: Path) -> None:
    """Verify check_banned_imports works for clean and dirty files."""
    scan_dir = tmp_path / "imports_test"
    scan_dir.mkdir(parents=True, exist_ok=True)
    clean_file, dirty_file = _setup_test_files(scan_dir)

    assert len(check_banned_imports(clean_file)) == 0
    _verify_dirty_diagnostic(check_banned_imports(dirty_file))


def test_check_banned_imports_directory_and_source(tmp_path: Path) -> None:
    """Verify check_banned_imports works for directories and raw source strings."""
    scan_dir = tmp_path / "imports_test_dir"
    scan_dir.mkdir(parents=True, exist_ok=True)
    _setup_test_files(scan_dir)

    dir_res = check_banned_imports(scan_dir)
    assert len(dir_res) == 1
    source_res = check_banned_imports("custom.py", source="import src\n")
    assert len(source_res) == 1
    assert "custom.py:1: [BANNED_IMPORT] src" in source_res[0]
