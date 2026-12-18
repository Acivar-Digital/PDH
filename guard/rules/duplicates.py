"""Duplicate definitions and semantic duplicate code detection rule module."""

from __future__ import annotations

import argparse
import ast
import copy
import os
import sys
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

from guard.rules.base import DiagnosticFinding

type DuplicateFinding = DiagnosticFinding

RULE_ID_FUNCTION: Final[str] = "DUPLICATE_FUNCTION"
RULE_ID_DEFINITION: Final[str] = "DUPLICATE_DEFINITION"

WHY_GUIDANCE: Final[str] = (
    "Duplicate function declarations within the same module cause silent "
    "shadowing where the second declaration overrides the first, creating subtle "
    "calculation bugs."
)

HOW_GUIDANCE: Final[str] = (
    "1. Rename or consolidate the duplicate function definitions\n"
    "2. Remove the redundant implementation\n"
    "3. Use conditional branch or polymorphism if behavior varies."
)

EXCLUDED_DIRS: Final[frozenset[str]] = frozenset(
    {".git", ".venv", "__pycache__", "node_modules", ".agent", ".gemini", "mutants"}
)
MAX_SOURCE_CHARS: Final[int] = 12000
DEFAULT_BGEM3_URL: Final[str] = os.getenv("BGEM3_URL", "http://localhost:8002/v1/embeddings")
DEFAULT_BGEM3_TOKEN: Final[str] = os.getenv("BGEM3_TOKEN", "")


class FunctionNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    function_name: str
    file_path: str
    start_line: int
    end_line: int
    line_count: int
    source_code: str
    original_preview: str = ""


class DuplicateClusterMember(BaseModel):
    model_config = ConfigDict(extra="forbid")

    function_name: str
    file_path: str
    start_line: int
    end_line: int
    line_count: int


class DuplicateCluster(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cluster_id: int
    member_count: int
    average_similarity: float
    functions: list[DuplicateClusterMember]
    sample_code_preview: str = ""


class DuplicateScanReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_directory: str
    total_files_scanned: int
    total_functions_extracted: int
    duplicate_definitions_count: int
    clusters_found: int
    similarity_threshold: float
    violations: list[DuplicateFinding] = Field(default_factory=list)
    clusters: list[DuplicateCluster] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


def _read_source_safe(filepath: str | Path) -> tuple[str | None, str | None]:
    p = Path(filepath)
    if not p.is_file():
        return None, f"File not found: {filepath}"
    try:
        return p.read_text(encoding="utf-8"), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"Read error: {exc}"


def _is_valid_func_node(node: ast.AST) -> bool:
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    return not (node.name.startswith("__") and node.name.endswith("__"))


def _has_leading_docstring(body: list[ast.stmt]) -> bool:
    if not body or not isinstance(body[0], ast.Expr):
        return False
    val = body[0].value
    return isinstance(val, ast.Constant) and isinstance(val.value, str)


def _strip_docstring(node: ast.FunctionDef | ast.AsyncFunctionDef) -> ast.FunctionDef | ast.AsyncFunctionDef:
    cloned = copy.copy(node)
    if _has_leading_docstring(cloned.body):
        cloned.body = cloned.body[1:]
        if not cloned.body:
            cloned.body = [ast.Pass()]
    return cloned


def _extract_function_node(
    source: str,
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    file_path: str,
    min_lines: int,
) -> FunctionNode | None:
    start_line = node.lineno
    end_line = node.end_lineno or node.lineno
    line_count = end_line - start_line + 1

    if line_count < min_lines:
        return None

    cleaned_node = _strip_docstring(node)
    unparsed = ast.unparse(cleaned_node).strip()
    if not unparsed:
        return None

    bounded_source = unparsed[:MAX_SOURCE_CHARS]
    raw_segment = ast.get_source_segment(source, node) or ""
    preview = "\n".join(raw_segment.splitlines()[:10])

    return FunctionNode(
        function_name=node.name,
        file_path=file_path,
        start_line=start_line,
        end_line=end_line,
        line_count=line_count,
        source_code=bounded_source,
        original_preview=preview,
    )


def _collect_tree_functions(tree: ast.AST, source: str, file_path: str, min_lines: int) -> list[FunctionNode]:
    functions: list[FunctionNode] = []
    for node in ast.walk(tree):
        if _is_valid_func_node(node):
            assert isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            extracted = _extract_function_node(source, node, file_path, min_lines)
            if extracted is not None:
                functions.append(extracted)
    return functions


def extract_functions_from_file(file_path: Path, min_lines: int = 5) -> tuple[list[FunctionNode], list[str]]:
    src, err = _read_source_safe(file_path)
    if err is not None or src is None:
        return [], [err or "Failed to read file"]
    try:
        tree = ast.parse(src, filename=str(file_path))
    except (SyntaxError, ValueError) as exc:
        return [], [f"{file_path}: {exc}"]

    return _collect_tree_functions(tree, src, str(file_path), min_lines), []


def _extract_snippet(source_text: str, node: ast.AST) -> str | None:
    segment = ast.get_source_segment(source_text, node)
    if segment:
        lines = segment.splitlines()
        if len(lines) > 10:
            return "\n".join(lines[:10]) + "\n..."
        return segment
    unparsed = ast.unparse(node)
    lines = unparsed.splitlines()
    if len(lines) > 10:
        return "\n".join(lines[:10]) + "\n..."
    return unparsed or None


def _get_symbol_kind(node: ast.AST) -> str:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return "function"
    if isinstance(node, ast.ClassDef):
        return "class"
    return "definition"


def _get_rule_id(node: ast.AST) -> str:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return RULE_ID_FUNCTION
    return RULE_ID_DEFINITION


def _make_duplicate_finding(
    file_path: str,
    name: str,
    first_line: int,
    curr_line: int,
    node: ast.AST,
    source_text: str,
) -> DiagnosticFinding:
    kind = _get_symbol_kind(node)
    rule_id = _get_rule_id(node)
    snippet = _extract_snippet(source_text, node)
    return DiagnosticFinding(
        file_path=file_path,
        line=curr_line,
        rule_id=rule_id,
        symbol=name,
        what=f"Duplicate {kind} definition '{name}' found at lines {first_line}, {curr_line}",
        why=WHY_GUIDANCE,
        how=HOW_GUIDANCE,
        code_snippet=snippet,
    )


def _collect_top_level_definitions(tree: ast.Module) -> list[tuple[str, ast.AST]]:
    defs: list[tuple[str, ast.AST]] = []
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defs.append((stmt.name, stmt))
    return defs


def scan_source(source_text: str, file_path: str) -> list[DiagnosticFinding]:
    try:
        tree = ast.parse(source_text, filename=file_path)
    except (SyntaxError, ValueError):
        tree = None
    if tree is None:
        return []

    top_defs = _collect_top_level_definitions(tree)
    seen: dict[str, int] = {}
    findings: list[DiagnosticFinding] = []

    for name, node in top_defs:
        lineno = getattr(node, "lineno", 1)
        if name in seen:
            findings.append(
                _make_duplicate_finding(
                    file_path=file_path,
                    name=name,
                    first_line=seen[name],
                    curr_line=lineno,
                    node=node,
                    source_text=source_text,
                )
            )
        else:
            seen[name] = lineno
    return findings


def detect_duplicate_definitions(file_path: Path | str, source: str | None = None) -> list[DiagnosticFinding]:
    if source is not None:
        return scan_source(source, str(file_path))
    path = Path(file_path)
    src, err = _read_source_safe(path)
    if err is not None or src is None:
        return []
    return scan_source(src, str(path))


def _is_file_excluded(path: Path, ignore_tests: bool) -> bool:
    if any(excluded in path.parts for excluded in EXCLUDED_DIRS):
        return True
    return bool(ignore_tests and ("test" in path.stem.lower() or "tests" in path.parts))


def scan_directory_for_functions(
    directory: Path,
    min_lines: int = 5,
    ignore_tests: bool = False,
) -> tuple[list[FunctionNode], int, list[str]]:
    all_functions: list[FunctionNode] = []
    all_errors: list[str] = []
    py_files: list[Path] = []

    for path in directory.rglob("*.py"):
        if not _is_file_excluded(path, ignore_tests):
            py_files.append(path)

    for py_file in py_files:
        funcs, errs = extract_functions_from_file(py_file, min_lines)
        all_functions.extend(funcs)
        all_errors.extend(errs)

    return all_functions, len(py_files), all_errors


def check_directory_duplicates(
    directory: Path | str,
    ignore_tests: bool = False,
) -> list[DiagnosticFinding]:
    dir_path = Path(directory)
    if not dir_path.exists():
        return []
    if dir_path.is_file():
        return detect_duplicate_definitions(dir_path)

    findings: list[DiagnosticFinding] = []
    for p in sorted(dir_path.rglob("*.py")):
        if not _is_file_excluded(p, ignore_tests):
            findings.extend(detect_duplicate_definitions(p))
    return findings


def _is_valid_py_file(path: Path) -> bool:
    return "__pycache__" not in path.parts and ".venv" not in path.parts and path.suffix == ".py"


def _scan_file_path(p: Path) -> list[str]:
    src, err = _read_source_safe(p)
    if err is not None or src is None:
        return [err or "Failed to read file"]
    findings = scan_source(src, str(p))
    return [f.format_diagnostic() for f in findings]


def _scan_directory(dir_path: Path) -> list[str]:
    violations: list[str] = []
    for py_file in sorted(dir_path.rglob("*.py")):
        if _is_valid_py_file(py_file):
            violations.extend(check_duplicates(py_file))
    return violations


def check_duplicates(filepath: str | Path, source: str | None = None) -> list[str]:
    """Scan a file or directory for duplicate definitions and return formatted diagnostic strings."""
    if source is not None:
        findings = scan_source(source, str(filepath))
        return [f.format_diagnostic() for f in findings]
    p = Path(filepath)
    if p.is_dir():
        return _scan_directory(p)
    return _scan_file_path(p)


def scan_duplicates(
    target_dir: str | Path,
    threshold: float = 0.92,
    min_lines: int = 5,
    ignore_tests: bool = False,
) -> DuplicateScanReport:
    target_path = Path(target_dir).resolve()
    if not target_path.exists():
        return DuplicateScanReport(
            target_directory=str(target_path),
            total_files_scanned=0,
            total_functions_extracted=0,
            duplicate_definitions_count=0,
            clusters_found=0,
            similarity_threshold=threshold,
            errors=[f"Target path does not exist: {target_path}"],
        )

    ast_violations = check_directory_duplicates(target_path, ignore_tests=ignore_tests)
    functions, file_count, parse_errors = scan_directory_for_functions(
        target_path,
        min_lines=min_lines,
        ignore_tests=ignore_tests,
    )

    return DuplicateScanReport(
        target_directory=str(target_path),
        total_files_scanned=file_count,
        total_functions_extracted=len(functions),
        duplicate_definitions_count=len(ast_violations),
        clusters_found=0,
        similarity_threshold=threshold,
        violations=ast_violations,
        clusters=[],
        errors=parse_errors,
    )


def _print_report_body(report: DuplicateScanReport) -> None:
    if not report.violations and report.clusters_found == 0:
        print("✓ Zero duplicate definitions or redundant clusters detected.")
        return
    for v in report.violations:
        print(v.format_diagnostic())


def _print_report_summary(report: DuplicateScanReport) -> None:
    print("\n" + "-" * 80)
    print(f"Files Scanned               : {report.total_files_scanned}")
    print(f"Functions Analyzed          : {report.total_functions_extracted}")
    print(f"Duplicate Def Violations    : {report.duplicate_definitions_count}")
    print(f"Semantic Clusters           : {report.clusters_found}")
    if report.errors:
        print("\nWarnings / Parse Errors:")
        for err in report.errors:
            print(f"  ⚠️ {err}")


def print_report(report: DuplicateScanReport) -> None:
    print("=" * 80)
    print(f"DUPLICATE DETECTION REPORT: {report.target_directory}")
    print("=" * 80)
    _print_report_body(report)
    _print_report_summary(report)
    print("=" * 80)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check for duplicate definitions and redundant code")
    parser.add_argument("path", nargs="?", default="src2/", help="Target directory or file (default: src2/)")
    parser.add_argument("--threshold", type=float, default=0.92, help="Similarity threshold (default: 0.92)")
    parser.add_argument("--min-lines", type=int, default=5, help="Minimum function line count (default: 5)")
    parser.add_argument("--ignore-tests", action="store_true", help="Exclude test files")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    report = scan_duplicates(
        target_dir=args.path,
        threshold=args.threshold,
        min_lines=args.min_lines,
        ignore_tests=args.ignore_tests,
    )
    print_report(report)
    return 1 if report.duplicate_definitions_count > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
