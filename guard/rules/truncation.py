"""AST & Token Scanner: Detect arbitrary list/array truncation and placeholder comments."""

from __future__ import annotations

import argparse
import ast
import io
import re
import sys
import tokenize
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, model_validator

from guard.rules.base import DiagnosticFinding

RULE_ID_TRUNCATION: Final[str] = "TRUNCATION_RISK"
RULE_ID_INCOMPLETE: Final[str] = "INCOMPLETE_CODE"

WHY_TRUNCATION: Final[str] = (
    "Arbitrary list truncation or integer slicing silently discards data in calculation pathways, "
    "causing inaccurate results and downstream data corruption."
)

HOW_TRUNCATION: Final[str] = (
    "1. Avoid hardcoded slice limits (e.g. [:5]) in calculation pipelines\n"
    "2. Filter or aggregate data using explicit domain rules\n"
    "3. Use strictly validated Pydantic models to manage collection sizes."
)

WHAT_PLACEHOLDER: Final[str] = (
    "Code truncation artifact or placeholder comment detected (e.g. '# ... existing code ...', '[truncated]')."
)

WHY_PLACEHOLDER: Final[str] = (
    "Truncation artifacts corrupt code structure, introduce syntax errors, and indicate incomplete edits."
)

HOW_PLACEHOLDER: Final[str] = (
    "1. Write the complete function or block in full\n"
    "2. Do not leave placeholder comments like '# ... existing code ...'\n"
    "3. Use surgical AST tools (replace_function, patch_file) for partial edits."
)

PLACEHOLDER_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(r"#\s*\.\.\.\s*existing code", re.IGNORECASE),
    re.compile(r"#\s*\.\.\.\s*rest of code", re.IGNORECASE),
    re.compile(r"#\s*\.\.\.\s*remaining code", re.IGNORECASE),
    re.compile(r"#\s*\.\.\.\s*previous code", re.IGNORECASE),
    re.compile(r"#\s*\[\s*truncated\s*\]", re.IGNORECASE),
    re.compile(r"\[\s*truncated\s*\]", re.IGNORECASE),
    re.compile(r"#\s*\.\.\.\s*snip", re.IGNORECASE),
    re.compile(r"^\s*#\s*\.\.\.\s*$", re.IGNORECASE),
    re.compile(r"^\s*#\s*\.\.\.\s*(code|logic|functions|classes|lines|imports)\s*", re.IGNORECASE),
)


class TruncateFinding(DiagnosticFinding):
    """Diagnostic finding for truncation risk or incomplete placeholder code."""

    model_config = ConfigDict(extra="forbid")

    function_name: str = ""
    slice_expr: str = ""
    limit: int | None = None

    @property
    def line_number(self) -> int:
        return self.line

    @model_validator(mode="before")
    @classmethod
    def _coerce_line_number(cls, data: object) -> object:
        if isinstance(data, dict) and "line_number" in data and "line" not in data:
            data = {**data, "line": data["line_number"]}
            del data["line_number"]
        return data


class TruncateReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_path: str
    scanned_files: int = 0
    total_findings: int = 0
    findings: list[TruncateFinding] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


def _is_placeholder_comment(text: str) -> bool:
    for pat in PLACEHOLDER_PATTERNS:
        if pat.search(text):
            return True
    return False


def _scan_comment_token(token: tokenize.TokenInfo, file_path: str) -> TruncateFinding | None:
    if token.type != tokenize.COMMENT:
        return None
    text = token.string
    if not _is_placeholder_comment(text):
        return None
    return TruncateFinding(
        file_path=file_path,
        line=token.start[0],
        rule_id=RULE_ID_INCOMPLETE,
        symbol=text.strip(),
        what=WHAT_PLACEHOLDER,
        why=WHY_PLACEHOLDER,
        how=HOW_PLACEHOLDER,
        code_snippet=token.line.strip() or text.strip(),
    )


def _scan_line_comment(idx: int, line: str, file_path: str) -> TruncateFinding | None:
    if not _is_placeholder_comment(line):
        return None
    return TruncateFinding(
        file_path=file_path,
        line=idx,
        rule_id=RULE_ID_INCOMPLETE,
        symbol=line.strip(),
        what=WHAT_PLACEHOLDER,
        why=WHY_PLACEHOLDER,
        how=HOW_PLACEHOLDER,
        code_snippet=line.strip(),
    )


def _scan_placeholder_tokens(source_text: str, file_path: str) -> list[TruncateFinding]:
    findings: list[TruncateFinding] = []
    reader = io.StringIO(source_text).readline
    for token in tokenize.generate_tokens(reader):
        finding = _scan_comment_token(token, file_path)
        if finding is not None:
            findings.append(finding)
    return findings


def _scan_placeholder_lines(source_text: str, file_path: str) -> list[TruncateFinding]:
    findings: list[TruncateFinding] = []
    for idx, line in enumerate(source_text.splitlines(), start=1):
        finding = _scan_line_comment(idx, line, file_path)
        if finding is not None:
            findings.append(finding)
    return findings


def scan_placeholders(source_text: str, file_path: str) -> list[TruncateFinding]:
    try:
        tokens = _scan_placeholder_tokens(source_text, file_path)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        tokens = None
    if tokens is not None:
        return tokens
    return _scan_placeholder_lines(source_text, file_path)


def _extract_constant_int(node: ast.expr | None) -> int | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return node.value
    return None


def _extract_unary_int(node: ast.expr | None) -> int | None:
    if not isinstance(node, ast.UnaryOp):
        return None
    val = _extract_constant_int(node.operand)
    if val is None:
        return None
    if isinstance(node.op, ast.USub):
        return -val
    if isinstance(node.op, ast.UAdd):
        return val
    return None


def _extract_int_value(node: ast.expr | None) -> int | None:
    if node is None:
        return None
    const_val = _extract_constant_int(node)
    if const_val is not None:
        return const_val
    return _extract_unary_int(node)


def _is_integer_slice(slice_node: ast.Slice) -> bool:
    upper_val = _extract_int_value(slice_node.upper)
    lower_val = _extract_int_value(slice_node.lower)
    return upper_val is not None or lower_val is not None


def _format_scope(scope_stack: list[str]) -> str:
    active_scopes = scope_stack[1:]
    return "::".join(active_scopes) if active_scopes else "<module>"


def _create_slice_finding(
    file_path: str,
    node: ast.Subscript,
    scope: str,
    limit: int | None,
) -> TruncateFinding:
    expr = ast.unparse(node)
    limit_info = f" (limit={limit})" if limit is not None else ""
    return TruncateFinding(
        file_path=file_path,
        line=node.lineno,
        rule_id=RULE_ID_TRUNCATION,
        symbol=expr,
        what=f"Arbitrary integer slice or truncation detected in '{scope}': `{expr}`{limit_info}",
        why=WHY_TRUNCATION,
        how=HOW_TRUNCATION,
        code_snippet=expr,
        function_name=scope,
        slice_expr=expr,
        limit=limit,
    )


class TruncateVisitor(ast.NodeVisitor):
    def __init__(self, file_path: str) -> None:
        self.file_path = file_path
        self.scope_stack: list[str] = ["<module>"]
        self.findings: list[TruncateFinding] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.scope_stack.append(node.name)
        self.generic_visit(node)
        self.scope_stack.pop()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.scope_stack.append(node.name)
        self.generic_visit(node)
        self.scope_stack.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scope_stack.append(node.name)
        self.generic_visit(node)
        self.scope_stack.pop()

    def visit_Subscript(self, node: ast.Subscript) -> None:
        if isinstance(node.slice, ast.Slice) and _is_integer_slice(node.slice):
            scope = _format_scope(self.scope_stack)
            limit = _extract_int_value(node.slice.upper)
            self.findings.append(_create_slice_finding(self.file_path, node, scope, limit))
        self.generic_visit(node)


def _scan_ast(source_text: str, file_path: str) -> list[TruncateFinding]:
    try:
        tree = ast.parse(source_text, filename=file_path)
    except SyntaxError:
        tree = None
    if tree is None:
        return []
    visitor = TruncateVisitor(file_path)
    visitor.visit(tree)
    return visitor.findings


def scan_source(source_text: str, file_path: str) -> list[TruncateFinding]:
    """Scan source code for both integer slicing and placeholder comments."""
    findings: list[TruncateFinding] = []
    findings.extend(_scan_ast(source_text, file_path))
    findings.extend(scan_placeholders(source_text, file_path))
    findings.sort(key=lambda f: f.line)
    return findings


def _read_source_safe(filepath: str | Path) -> tuple[str | None, str | None]:
    p = Path(filepath)
    if not p.is_file():
        return None, f"File not found: {filepath}"
    try:
        return p.read_text(encoding="utf-8"), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"Read error: {exc}"


def scan_file(file_path: Path) -> list[TruncateFinding]:
    src, err = _read_source_safe(file_path)
    if err is not None or src is None:
        return []
    return scan_source(src, str(file_path))


def _is_valid_py_file(p: Path) -> bool:
    if p.suffix != ".py":
        return False
    if "__pycache__" in p.parts or ".venv" in p.parts:
        return False
    return True


def _collect_file_target(target: Path) -> list[Path]:
    if target.suffix == ".py":
        return [target]
    return []


def _collect_py_files(target: Path) -> list[Path]:
    if not target.exists():
        return []
    if target.is_file():
        return _collect_file_target(target)
    return [p for p in sorted(target.rglob("*.py")) if _is_valid_py_file(p)]


def run_truncation_scan(target_path: Path | str) -> TruncateReport:
    target = Path(target_path)
    if not target.exists():
        return TruncateReport(
            target_path=str(target),
            scanned_files=0,
            total_findings=0,
            findings=[],
            errors=[f"Target path does not exist: {target}"],
        )

    py_files = _collect_py_files(target)
    findings: list[TruncateFinding] = []

    for f in py_files:
        findings.extend(scan_file(f))

    return TruncateReport(
        target_path=str(target),
        scanned_files=len(py_files),
        total_findings=len(findings),
        findings=findings,
        errors=[],
    )


def _scan_directory(dir_path: Path) -> list[str]:
    violations: list[str] = []
    for py_file in sorted(dir_path.rglob("*.py")):
        if _is_valid_py_file(py_file):
            violations.extend(check_truncation(py_file))
    return violations


def _format_read_error(path_str: str, err: str) -> list[str]:
    return [
        f"{path_str}:1: [{RULE_ID_TRUNCATION}]\n"
        f"  • WHAT: {err}\n"
        "  • WHY:  File could not be read.\n"
        "  • HOW:  Verify file path and permissions."
    ]


def _check_file_source(path_str: str, source: str) -> list[str]:
    findings = scan_source(source, path_str)
    return [f.format_diagnostic() for f in findings]


def _check_path_on_disk(filepath: Path) -> list[str]:
    if filepath.is_dir():
        return _scan_directory(filepath)
    src, err = _read_source_safe(filepath)
    if err is not None:
        return _format_read_error(str(filepath), err)
    return _check_file_source(str(filepath), src or "")


def check_truncation(filepath: str | Path, source: str | None = None) -> list[str]:
    """Scan a file or directory for truncation risks and placeholder comments."""
    if source is not None:
        return _check_file_source(str(filepath), source)
    return _check_path_on_disk(Path(filepath))


def _print_finding_item(item: TruncateFinding) -> None:
    print(item.format_diagnostic())


def _print_truncation_findings(findings: list[TruncateFinding]) -> None:
    if not findings:
        print("✓ Zero truncation artifacts or hardcoded integer slicing found.")
        return
    for item in findings:
        _print_finding_item(item)


def print_report(report: TruncateReport) -> None:
    print("=" * 80)
    print(f"TRUNCATION & ARBITRARY SLICING REPORT: {report.target_path}")
    print("=" * 80)

    _print_truncation_findings(report.findings)

    print("\n" + "-" * 80)
    print(f"Total Files Scanned    : {report.scanned_files}")
    print(f"Total Slicing Findings : {report.total_findings}")
    if report.errors:
        print("\nErrors:")
        for err in report.errors:
            print(f"  ⚠️ {err}")
    print("=" * 80)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Scan Python AST and source for arbitrary list truncation and placeholder comments"
    )
    parser.add_argument(
        "target", nargs="?", default="src2/engine", help="Target file or directory (default: src2/engine)"
    )
    parser.add_argument("--strict", action="store_true", help="Exit 1 if any findings exist")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    report = run_truncation_scan(args.target)
    print_report(report)
    if args.strict and report.total_findings > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
