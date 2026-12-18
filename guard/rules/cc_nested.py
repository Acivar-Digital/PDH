"""cc_nested rule module: Cyclomatic Complexity (radon CC <= 5) and Kill-Tries AST Nesting Depth (depth <= 3) gatekeeper."""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Final

from guard.rules.base import DiagnosticFinding

type CCNestedFinding = DiagnosticFinding

DEFAULT_MAX_CC: Final[int] = 5
DEFAULT_MAX_DEPTH: Final[int] = 3

WHY_GUIDANCE: Final[str] = (
    "High cyclomatic complexity and deep nesting create exponentially more edge cases, "
    "increase bug rates, and cause LLMs to hallucinate or miscalculate logic."
)

HOW_GUIDANCE: Final[str] = (
    "1. Apply guard clauses / early returns to exit early\n"
    "2. Extract nested loops or complex branch logic into standalone helper functions\n"
    "3. Use table dispatch or match/case instead of nested if/elif ladders."
)

NESTING_NODE_TYPES: Final[tuple[type[ast.AST], ...]] = (
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.If,
    ast.IfExp,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.TryStar,
    ast.Match,
    ast.ListComp,
    ast.DictComp,
    ast.SetComp,
    ast.GeneratorExp,
)


def _get_line_snippet(source_lines: list[str] | None, line: int, func_name: str) -> str:
    if source_lines and 1 <= line <= len(source_lines):
        line_str = source_lines[line - 1].strip()
        if line_str:
            return line_str
    return f"def {func_name}(...):"


def _make_cc_finding(
    file_path: str,
    line: int,
    func_name: str,
    cc: int,
    max_cc: int,
    snippet: str | None = None,
) -> DiagnosticFinding:
    return DiagnosticFinding(
        file_path=file_path,
        line=line,
        rule_id="CYCLOMATIC_COMPLEXITY",
        symbol=func_name,
        what=f"Function '{func_name}' has cyclomatic complexity {cc} (limit <= {max_cc})",
        why=WHY_GUIDANCE,
        how=HOW_GUIDANCE,
        code_snippet=snippet,
    )


def _make_nesting_finding(
    file_path: str,
    line: int,
    func_name: str,
    depth: int,
    max_depth: int,
    snippet: str | None = None,
) -> DiagnosticFinding:
    return DiagnosticFinding(
        file_path=file_path,
        line=line,
        rule_id="NESTED_DEPTH",
        symbol=func_name,
        what=f"Function '{func_name}' has nesting depth {depth} (limit <= {max_depth})",
        why=WHY_GUIDANCE,
        how=HOW_GUIDANCE,
        code_snippet=snippet,
    )


def _should_skip_nesting(node: ast.AST, is_root: bool) -> bool:
    return not is_root and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))


def _walk_nesting(node: ast.AST, depth: int, is_root: bool, max_depth_ref: list[int]) -> None:
    if _should_skip_nesting(node, is_root):
        return
    current = depth + 1 if isinstance(node, NESTING_NODE_TYPES) else depth
    if current > max_depth_ref[0]:
        max_depth_ref[0] = current
    for child in ast.iter_child_nodes(node):
        _walk_nesting(child, current, False, max_depth_ref)


def _max_nesting_depth(tree: ast.AST) -> int:
    ref = [0]
    _walk_nesting(tree, 0, True, ref)
    return ref[0]


def _scan_nesting_depth(
    tree: ast.AST,
    rel_path: str,
    max_depth: int,
    source_lines: list[str] | None = None,
) -> list[DiagnosticFinding]:
    findings: list[DiagnosticFinding] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        depth = _max_nesting_depth(node)
        if depth > max_depth:
            snippet = _get_line_snippet(source_lines, node.lineno, node.name)
            findings.append(_make_nesting_finding(rel_path, node.lineno, node.name, depth, max_depth, snippet))
    return findings


def _safe_cc_visit(source_text: str) -> list[object]:
    from radon.complexity import cc_visit

    blocks: list[object] | None = None
    try:
        blocks = cc_visit(source_text)
    except (ImportError, Exception):
        blocks = None
    if blocks is None:
        return []
    return blocks


def _scan_radon_cc(
    source_text: str,
    rel_path: str,
    max_cc: int,
    source_lines: list[str] | None = None,
) -> list[DiagnosticFinding]:
    blocks = _safe_cc_visit(source_text)
    findings: list[DiagnosticFinding] = []
    for b in blocks:
        complexity = int(getattr(b, "complexity", 0))
        if complexity > max_cc:
            raw_name = str(getattr(b, "name", "<anonymous>"))
            func_name = raw_name.split(".")[-1]
            line = int(getattr(b, "lineno", 1))
            snippet = _get_line_snippet(source_lines, line, func_name)
            findings.append(_make_cc_finding(rel_path, line, func_name, complexity, max_cc, snippet))
    return findings


def scan_source(
    source_text: str,
    rel_path: str,
    max_cc: int = DEFAULT_MAX_CC,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> list[DiagnosticFinding]:
    findings: list[DiagnosticFinding] = []
    source_lines = source_text.splitlines()
    tree: ast.AST | None = None
    try:
        tree = ast.parse(source_text, filename=rel_path)
    except SyntaxError:
        tree = None

    if tree is not None:
        findings.extend(_scan_nesting_depth(tree, rel_path, max_depth, source_lines))

    findings.extend(_scan_radon_cc(source_text, rel_path, max_cc, source_lines))
    findings.sort(key=lambda f: f.line)
    return findings


def _is_valid_py_file(path: Path) -> bool:
    return "__pycache__" not in path.parts and ".venv" not in path.parts and path.suffix == ".py"


def _scan_file_diagnostics(
    file_path: Path,
    max_cc: int,
    max_depth: int,
) -> list[str]:
    source: str | None = None
    try:
        source = file_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [f"Read error: {exc}"]
    findings = scan_source(source, str(file_path), max_cc=max_cc, max_depth=max_depth)
    return [f.format_diagnostic() for f in findings]


def _scan_dir_diagnostics(
    dir_path: Path,
    max_cc: int,
    max_depth: int,
) -> list[str]:
    results: list[str] = []
    for file_path in sorted(dir_path.rglob("*.py")):
        if _is_valid_py_file(file_path):
            results.extend(_scan_file_diagnostics(file_path, max_cc, max_depth))
    return results


def _scan_target_path(target: Path, max_cc: int, max_depth: int) -> list[str]:
    if target.is_file():
        return _scan_file_diagnostics(target, max_cc, max_depth)
    if target.is_dir():
        return _scan_dir_diagnostics(target, max_cc, max_depth)
    return [f"File not found: {target}"]


def check_cc_nested(
    path: Path | str,
    max_cc: int = DEFAULT_MAX_CC,
    max_depth: int = DEFAULT_MAX_DEPTH,
    source: str | None = None,
) -> list[str]:
    """Scan a file or directory for CC and AST nesting depth violations returning diagnostic strings."""
    if source is not None:
        findings = scan_source(source, str(path), max_cc=max_cc, max_depth=max_depth)
        return [f.format_diagnostic() for f in findings]
    return _scan_target_path(Path(path), max_cc, max_depth)


def _collect_violations(paths: list[str], max_cc: int, max_depth: int) -> list[str]:
    violations: list[str] = []
    for p in paths:
        target = Path(p)
        if not target.exists():
            print(f"Target path does not exist: {target}", file=sys.stderr)
            continue
        violations.extend(check_cc_nested(target, max_cc=max_cc, max_depth=max_depth))
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Scan Python files for Cyclomatic Complexity and AST Nesting Depth violations"
    )
    parser.add_argument(
        "--max-cc", type=int, default=DEFAULT_MAX_CC, help=f"Max allowed CC (default: {DEFAULT_MAX_CC})"
    )
    parser.add_argument(
        "--max-depth",
        type=int,
        default=DEFAULT_MAX_DEPTH,
        help=f"Max allowed nesting depth (default: {DEFAULT_MAX_DEPTH})",
    )
    parser.add_argument("paths", nargs="+", help="Files or directories to analyze")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    all_violations = _collect_violations(args.paths, args.max_cc, args.max_depth)
    for v in all_violations:
        print(v)
    return 1 if all_violations else 0


if __name__ == "__main__":
    sys.exit(main())
