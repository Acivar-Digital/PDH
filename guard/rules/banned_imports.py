"""banned_imports rule module: AST scanner for banned legacy modules and forbidden imports."""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Final

from guard.rules.base import DiagnosticFinding

type BannedImportFinding = DiagnosticFinding

RULE_ID: Final[str] = "BANNED_IMPORT"

WHY_EXPLANATION: Final[str] = (
    "Certain libraries (e.g. baziforecaster, langchain, autogen, raw pydantic v1) are strictly banned "
    "in favor of Pydantic AI v2, FastAPI, and council core primitives."
)

HOW_EXPLANATION: Final[str] = (
    "1. Remove the banned import\n"
    "2. Use approved repository alternatives (e.g. council, core, api, memory, fastapi, pydantic, pydantic_ai, logfire)\n"
    "3. Check pyproject.toml for authorized dependencies."
)

BANNED_IMPORTS: Final[frozenset[str]] = frozenset(
    {
        "baziforecaster",
        "langchain",
        "src.config.config",
        "src.config",
        "src",
    }
)


def _is_banned_module(module: str) -> bool:
    if module in BANNED_IMPORTS:
        return True
    return any(module.startswith(f"{b}.") for b in BANNED_IMPORTS)


def _make_finding(
    file_path: str,
    line: int,
    import_name: str,
    code_snippet: str,
) -> DiagnosticFinding:
    return DiagnosticFinding(
        file_path=file_path,
        line=line,
        rule_id=RULE_ID,
        symbol=import_name,
        what=f"Banned module/symbol '{import_name}' imported in active codebase.",
        why=WHY_EXPLANATION,
        how=HOW_EXPLANATION,
        code_snippet=code_snippet,
    )


class BannedImportsVisitor(ast.NodeVisitor):
    def __init__(self, file_path: str) -> None:
        self.file_path = file_path
        self.findings: list[DiagnosticFinding] = []

    def visit_Import(self, node: ast.Import) -> None:
        snippet = ast.unparse(node)
        for alias in node.names:
            if _is_banned_module(alias.name):
                self.findings.append(
                    _make_finding(
                        file_path=self.file_path,
                        line=node.lineno,
                        import_name=alias.name,
                        code_snippet=snippet,
                    )
                )
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        if _is_banned_module(module):
            snippet = ast.unparse(node)
            self.findings.append(
                _make_finding(
                    file_path=self.file_path,
                    line=node.lineno,
                    import_name=module,
                    code_snippet=snippet,
                )
            )
        self.generic_visit(node)


def scan_source(source_text: str, rel_path: str = "<string>") -> list[DiagnosticFinding]:
    try:
        tree = ast.parse(source_text, filename=rel_path)
    except SyntaxError:
        tree = None
    if tree is None:
        return []
    visitor = BannedImportsVisitor(rel_path)
    visitor.visit(tree)
    visitor.findings.sort(key=lambda f: f.line)
    return visitor.findings


def _is_valid_py_file(path: Path) -> bool:
    return "__pycache__" not in path.parts and ".venv" not in path.parts and path.suffix == ".py"


def _read_file_text(file_path: Path) -> str | None:
    try:
        return file_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        content = None
    return content


def _scan_file(file_path: Path) -> list[str]:
    source = _read_file_text(file_path)
    if source is None:
        return []
    findings = scan_source(source, str(file_path))
    return [f.format_diagnostic() for f in findings]


def _scan_dir(dir_path: Path) -> list[str]:
    results: list[str] = []
    for file_path in sorted(dir_path.rglob("*.py")):
        if _is_valid_py_file(file_path):
            results.extend(_scan_file(file_path))
    return results


def check_banned_imports(path: Path | str, source: str | None = None) -> list[str]:
    """Scan a file, directory, or source code for banned module imports."""
    if source is not None:
        findings = scan_source(source, str(path))
        return [f.format_diagnostic() for f in findings]

    target = Path(path)
    if target.is_file():
        return _scan_file(target)
    if target.is_dir():
        return _scan_dir(target)
    return []


def _scan_paths(paths: list[str]) -> list[str]:
    violations: list[str] = []
    for p in paths:
        target = Path(p)
        if not target.exists():
            print(f"Target path does not exist: {target}", file=sys.stderr)
            continue
        violations.extend(check_banned_imports(target))
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan Python files for banned module imports")
    parser.add_argument("paths", nargs="+", help="Files or directories to analyze")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    all_violations = _scan_paths(args.paths)
    for v in all_violations:
        print(v)
    return 1 if all_violations else 0


if __name__ == "__main__":
    sys.exit(main())
