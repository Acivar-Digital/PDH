"""no_type_ignore rule module: AST and token scanner for type-checking suppression comments.

Detects '# type: ignore' and '# pyright: ignore' comments that suppress static typing
errors instead of fixing the underlying types.
"""

from __future__ import annotations

import argparse
import io
import re
import sys
import tokenize
from pathlib import Path
from typing import Final

from guard.rules.base import DiagnosticFinding

type NoTypeIgnoreFinding = DiagnosticFinding

RULE_ID: Final[str] = "NO_TYPE_IGNORE"

WHY_EXPLANATION: Final[str] = (
    "Suppressing type checking with '# type: ignore' or '# pyright: ignore' masks "
    "underlying type mismatches and defeats our 100% Pydantic data integrity guarantees. "
    "Type errors must be fixed at the root."
)

HOW_EXPLANATION: Final[str] = (
    "1. Remove the suppression comment.\n"
    "2. Fix the underlying type signature using concrete Pydantic models, "
    "Union types (`A | B`), or PEP 695 type aliases (`type Foo = Bar`).\n"
    "3. Do NOT use `typing.Any` to bypass type checks."
)

TYPE_IGNORE_RE: Final[re.Pattern[str]] = re.compile(r"#\s*type\s*:\s*ignore\b", re.IGNORECASE)
PYRIGHT_IGNORE_RE: Final[re.Pattern[str]] = re.compile(r"#\s*pyright\s*:\s*ignore\b", re.IGNORECASE)


def _make_finding(
    file_path: str,
    line_num: int,
    comment_text: str,
    code_snippet: str | None = None,
) -> DiagnosticFinding:
    stripped_comment = comment_text.strip()
    snippet = code_snippet.strip() if code_snippet else stripped_comment
    return DiagnosticFinding(
        file_path=file_path,
        line=line_num,
        rule_id=RULE_ID,
        symbol=stripped_comment,
        what=f"Found type suppression comment '{stripped_comment}' on line {line_num}.",
        why=WHY_EXPLANATION,
        how=HOW_EXPLANATION,
        code_snippet=snippet,
    )


def _scan_token(token: tokenize.TokenInfo, file_path: str) -> DiagnosticFinding | None:
    if token.type != tokenize.COMMENT:
        return None
    text = token.string
    if PYRIGHT_IGNORE_RE.search(text) or TYPE_IGNORE_RE.search(text):
        return _make_finding(file_path, token.start[0], text, token.line)
    return None


def _scan_line(idx: int, line: str, file_path: str) -> DiagnosticFinding | None:
    match = PYRIGHT_IGNORE_RE.search(line) or TYPE_IGNORE_RE.search(line)
    if match:
        comment_part = line[match.start() :].strip()
        return _make_finding(file_path, idx, comment_part, line)
    return None


def _scan_via_tokens(source_text: str, file_path: str) -> list[DiagnosticFinding]:
    findings: list[DiagnosticFinding] = []
    reader = io.StringIO(source_text).readline
    for token in tokenize.generate_tokens(reader):
        finding = _scan_token(token, file_path)
        if finding is not None:
            findings.append(finding)
    return findings


def _scan_via_lines(source_text: str, file_path: str) -> list[DiagnosticFinding]:
    findings: list[DiagnosticFinding] = []
    for idx, line in enumerate(source_text.splitlines(), start=1):
        finding = _scan_line(idx, line, file_path)
        if finding is not None:
            findings.append(finding)
    return findings


def scan_source(source_text: str, file_path: str) -> list[DiagnosticFinding]:
    try:
        findings = _scan_via_tokens(source_text, file_path)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        findings = _scan_via_lines(source_text, file_path)
    findings.sort(key=lambda f: f.line)
    return findings


def _is_valid_py_file(p: Path) -> bool:
    return "__pycache__" not in p.parts and ".venv" not in p.parts and p.suffix == ".py"


def _scan_directory(dir_path: Path) -> list[str]:
    violations: list[str] = []
    for py_file in sorted(dir_path.rglob("*.py")):
        if _is_valid_py_file(py_file):
            violations.extend(check_no_type_ignore(py_file))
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


def check_no_type_ignore(filepath: str | Path, source: str | None = None) -> list[str]:
    if source is not None:
        findings = scan_source(source, str(filepath))
        return [f.format_diagnostic() for f in findings]
    p = Path(filepath)
    if p.is_dir():
        return _scan_directory(p)
    return _scan_file_path(p)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan Python files for type suppression comments")
    parser.add_argument("paths", nargs="+", help="Files to analyze")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    all_violations: list[str] = []
    for p in args.paths:
        all_violations.extend(check_no_type_ignore(p))

    for v in all_violations:
        print(v)
    return 1 if all_violations else 0


if __name__ == "__main__":
    sys.exit(main())
