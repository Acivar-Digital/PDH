"""any_types rule module: AST scanner for `Any` type annotations, untyped parameters, and raw `dict` returns."""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Final

from guard.rules.base import DiagnosticFinding

type AnyFinding = DiagnosticFinding

RULE_ID: Final[str] = "ANY_TYPE"

WHY_GUIDANCE: Final[str] = (
    "Zero-Any policy: 'Any' blinds static type checkers and disables "
    "runtime Pydantic validation, creating unverified calculation pathways."
)

HOW_GUIDANCE: Final[str] = (
    "1. Replace `Any` with a concrete Pydantic BaseModel\n"
    "2. Use a Union of explicit types: `ModelA | ModelB`\n"
    "3. Use PEP 695 type aliases (`type Output = ...`) or generic TypeVar with explicit bounds."
)


def is_any_node(node: ast.AST | None) -> bool:
    """Check if AST node represents `Any`."""
    if isinstance(node, ast.Name):
        return node.id == "Any"
    if isinstance(node, ast.Attribute):
        return node.attr == "Any"
    return False


def _is_bare_dict(node: ast.AST) -> bool:
    if isinstance(node, ast.Name):
        return node.id in ("dict", "Dict")
    if isinstance(node, ast.Attribute):
        return node.attr in ("dict", "Dict")
    return False


def _subscript_is_dict(node: ast.Subscript) -> bool:
    val = node.value
    if isinstance(val, ast.Name):
        return val.id in ("dict", "Dict")
    if isinstance(val, ast.Attribute):
        return val.attr in ("dict", "Dict")
    return False


def _is_engine_path(file_path: str | Path | None) -> bool:
    if file_path is None:
        return True
    return "engine" in Path(file_path).parts


def is_dict_node(node: ast.AST | None, file_path: str | Path | None = None) -> bool:
    """Check if AST node represents raw `dict`."""
    if node is None:
        return False
    if _is_bare_dict(node):
        return True
    if isinstance(node, ast.Subscript) and _subscript_is_dict(node):
        return _is_engine_path(file_path)
    return False


def _create_return_any_finding(
    file_path: str,
    line: int,
    func_name: str,
    returns_node: ast.AST,
) -> DiagnosticFinding:
    ret_str = ast.unparse(returns_node)
    return DiagnosticFinding(
        file_path=file_path,
        line=line,
        rule_id=RULE_ID,
        symbol=f"{func_name} -> {ret_str}",
        what=f"Function '{func_name}' returns 'Any' (blindfolds static type checkers).",
        why=WHY_GUIDANCE,
        how=HOW_GUIDANCE,
        code_snippet=f"def {func_name}(...) -> {ret_str}:",
    )


def _create_return_dict_finding(
    file_path: str,
    line: int,
    func_name: str,
    returns_node: ast.AST,
) -> DiagnosticFinding:
    ret_str = ast.unparse(returns_node)
    return DiagnosticFinding(
        file_path=file_path,
        line=line,
        rule_id=RULE_ID,
        symbol=f"{func_name} -> {ret_str}",
        what=f"Function '{func_name}' returns raw 'dict' instead of strict Pydantic model.",
        why=WHY_GUIDANCE,
        how=HOW_GUIDANCE,
        code_snippet=f"def {func_name}(...) -> {ret_str}:",
    )


def _create_unannotated_param_finding(
    file_path: str,
    line: int,
    func_name: str,
    arg_name: str,
) -> DiagnosticFinding:
    return DiagnosticFinding(
        file_path=file_path,
        line=line,
        rule_id=RULE_ID,
        symbol=f"{func_name}({arg_name})",
        what=f"Parameter '{arg_name}' in function '{func_name}' has no type annotation.",
        why=WHY_GUIDANCE,
        how=HOW_GUIDANCE,
        code_snippet=f"def {func_name}(..., {arg_name}, ...):",
    )


def _create_param_any_finding(
    file_path: str,
    line: int,
    func_name: str,
    arg: ast.arg,
) -> DiagnosticFinding:
    ann_str = ast.unparse(arg.annotation) if arg.annotation is not None else "Any"
    return DiagnosticFinding(
        file_path=file_path,
        line=line,
        rule_id=RULE_ID,
        symbol=f"{func_name}({arg.arg}: {ann_str})",
        what=f"Parameter '{arg.arg}' in function '{func_name}' is typed as 'Any'.",
        why=WHY_GUIDANCE,
        how=HOW_GUIDANCE,
        code_snippet=f"{arg.arg}: {ann_str}",
    )


class ContractVisitor(ast.NodeVisitor):
    """Scan function definitions for Any, missing annotations, and dict returns."""

    def __init__(self, file_path: str) -> None:
        self.file_path = file_path
        self.findings: list[DiagnosticFinding] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._check_function(node)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._check_function(node)
        self.generic_visit(node)

    def _check_returns(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if node.returns is None:
            return
        if is_any_node(node.returns):
            self.findings.append(_create_return_any_finding(self.file_path, node.lineno, node.name, node.returns))
        elif is_dict_node(node.returns, self.file_path):
            self.findings.append(_create_return_dict_finding(self.file_path, node.lineno, node.name, node.returns))

    def _check_arg(self, arg: ast.arg, func_name: str) -> None:
        if arg.arg in ("self", "cls"):
            return
        if arg.annotation is None:
            self.findings.append(_create_unannotated_param_finding(self.file_path, arg.lineno, func_name, arg.arg))
        elif is_any_node(arg.annotation):
            self.findings.append(_create_param_any_finding(self.file_path, arg.lineno, func_name, arg))

    def _check_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self._check_returns(node)
        all_args = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
        for arg in all_args:
            self._check_arg(arg, node.name)


def scan_source(source_text: str, rel_path: str) -> list[DiagnosticFinding]:
    try:
        tree = ast.parse(source_text, filename=rel_path)
    except SyntaxError:
        tree = None
    if tree is None:
        return []
    visitor = ContractVisitor(rel_path)
    visitor.visit(tree)
    visitor.findings.sort(key=lambda f: f.line)
    return visitor.findings


def _is_valid_py_file(path: Path) -> bool:
    return "__pycache__" not in path.parts and ".venv" not in path.parts and path.suffix == ".py"


def _scan_directory(dir_path: Path) -> list[str]:
    violations: list[str] = []
    for py_file in sorted(dir_path.rglob("*.py")):
        if _is_valid_py_file(py_file):
            violations.extend(check_any_types(py_file))
    return violations


def _scan_file_path(p: Path) -> list[str]:
    if not p.is_file():
        return [f"File not found: {p}"]
    try:
        source = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [f"Read error: {exc}"]
    findings = scan_source(source, str(p))
    return [f.format_diagnostic() for f in findings]


def check_any_types(filepath: str | Path, source: str | None = None) -> list[str]:
    """Scan a file or directory for `Any` types, unannotated params, or raw dict returns."""
    if source is not None:
        findings = scan_source(source, str(filepath))
        return [f.format_diagnostic() for f in findings]
    p = Path(filepath)
    if p.is_dir():
        return _scan_directory(p)
    return _scan_file_path(p)


def _process_cli_path(p: str, all_violations: list[str]) -> None:
    target = Path(p)
    if not target.exists():
        print(f"Target path does not exist: {target}", file=sys.stderr)
        return
    all_violations.extend(check_any_types(target))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Scan Python files for Any types, unannotated parameters, and raw dict returns"
    )
    parser.add_argument("paths", nargs="*", default=["src2"], help="Files or directories to scan")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    all_violations: list[str] = []
    for p in args.paths:
        _process_cli_path(p, all_violations)

    for v in all_violations:
        print(v)
    return 1 if all_violations else 0


if __name__ == "__main__":
    sys.exit(main())
