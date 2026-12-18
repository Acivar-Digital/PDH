"""async_blocking rule module: AST scanner for synchronous blocking calls inside async functions."""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Final

from guard.rules.base import DiagnosticFinding

type AsyncBlockingFinding = DiagnosticFinding

RULE_ID: Final[str] = "ASYNC_BLOCKING"

WHY_EXPLANATION: Final[str] = (
    "Synchronous blocking calls (time.sleep, requests, subprocess) freeze the asyncio "
    "event loop and block all concurrent Telegram bot users and queue workers."
)

HOW_EXPLANATION: Final[str] = (
    "1. Replace time.sleep(n) with await asyncio.sleep(n)\n"
    "2. Replace requests with httpx.AsyncClient\n"
    "3. Wrap blocking disk/CPU calls in await asyncio.to_thread(...)"
)

BLOCKING_CALLS: Final[frozenset[str]] = frozenset(
    {
        "time.sleep",
        "requests.get",
        "requests.post",
        "requests.put",
        "requests.delete",
        "requests.patch",
        "requests.request",
        "requests.head",
        "requests.options",
        "urllib.request.urlopen",
        "subprocess.run",
        "subprocess.Popen",
        "subprocess.call",
        "subprocess.check_output",
        "subprocess.check_call",
        "os.system",
        "os.popen",
    }
)


def _get_call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        value_name = _get_call_name(node.value)
        return f"{value_name}.{node.attr}" if value_name else node.attr
    return ""


def _record_import(node: ast.Import, aliases: dict[str, str]) -> None:
    for alias in node.names:
        name = alias.asname or alias.name
        aliases[name] = alias.name


def _record_import_from(node: ast.ImportFrom, aliases: dict[str, str]) -> None:
    module = node.module or ""
    for alias in node.names:
        name = alias.asname or alias.name
        aliases[name] = f"{module}.{alias.name}" if module else alias.name


def _collect_import_aliases(tree: ast.AST) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            _record_import(node, aliases)
        elif isinstance(node, ast.ImportFrom):
            _record_import_from(node, aliases)
    return aliases


def _resolve_to_target(call_name: str, aliases: dict[str, str]) -> str:
    if not call_name:
        return ""
    if call_name in aliases:
        return aliases[call_name]
    parts = call_name.split(".", 1)
    if len(parts) == 2 and parts[0] in aliases:
        return f"{aliases[parts[0]]}.{parts[1]}"
    return call_name


def _is_blocking_call(call_name: str, aliases: dict[str, str]) -> bool:
    resolved = _resolve_to_target(call_name, aliases)
    return resolved in BLOCKING_CALLS or call_name in BLOCKING_CALLS


def _make_finding(
    file_path: str,
    line: int,
    call_name: str,
    fn_name: str,
    snippet: str,
) -> DiagnosticFinding:
    return DiagnosticFinding(
        file_path=file_path,
        line=line,
        rule_id=RULE_ID,
        symbol=call_name,
        what=f"Synchronous blocking call '{call_name}' detected inside async function '{fn_name}'",
        why=WHY_EXPLANATION,
        how=HOW_EXPLANATION,
        code_snippet=snippet,
    )


class AsyncBlockingVisitor(ast.NodeVisitor):
    def __init__(self, file_path: str, aliases: dict[str, str] | None = None) -> None:
        self.file_path = file_path
        self.aliases = aliases or {}
        self.findings: list[DiagnosticFinding] = []
        self._async_func_stack: list[str] = []

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._async_func_stack.append(node.name)
        self.generic_visit(node)
        self._async_func_stack.pop()

    def visit_Call(self, node: ast.Call) -> None:
        self._inspect_call(node)
        self.generic_visit(node)

    def _inspect_call(self, node: ast.Call) -> None:
        if not self._async_func_stack:
            return
        call_name = _get_call_name(node.func)
        if not call_name or not _is_blocking_call(call_name, self.aliases):
            return
        current_func = self._async_func_stack[-1]
        snippet = ast.unparse(node)
        self.findings.append(
            _make_finding(
                file_path=self.file_path,
                line=node.lineno,
                call_name=call_name,
                fn_name=current_func,
                snippet=snippet,
            )
        )


def scan_source(source_text: str, rel_path: str) -> list[DiagnosticFinding]:
    try:
        tree = ast.parse(source_text, filename=rel_path)
    except SyntaxError:
        tree = None
    if tree is None:
        return []
    aliases = _collect_import_aliases(tree)
    visitor = AsyncBlockingVisitor(rel_path, aliases=aliases)
    visitor.visit(tree)
    visitor.findings.sort(key=lambda f: f.line)
    return visitor.findings


def _is_valid_py_file(path: Path) -> bool:
    return "__pycache__" not in path.parts and ".venv" not in path.parts and path.suffix == ".py"


def _scan_file_path(p: Path) -> list[str]:
    if not p.is_file():
        return [f"File not found: {p}"]
    try:
        source = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [f"Read error: {exc}"]
    findings = scan_source(source, str(p))
    return [f.format_diagnostic() for f in findings]


def _scan_directory(dir_path: Path) -> list[str]:
    violations: list[str] = []
    for py_file in sorted(dir_path.rglob("*.py")):
        if _is_valid_py_file(py_file):
            violations.extend(check_async_blocking(py_file))
    return violations


def check_async_blocking(filepath: str | Path, source: str | None = None) -> list[str]:
    """Scan a file or directory for synchronous blocking calls inside async functions."""
    if source is not None:
        findings = scan_source(source, str(filepath))
        return [f.format_diagnostic() for f in findings]
    p = Path(filepath)
    if p.is_dir():
        return _scan_directory(p)
    return _scan_file_path(p)


def _process_path(path_str: str, all_violations: list[str]) -> None:
    target = Path(path_str)
    if not target.exists():
        print(f"Target path does not exist: {target}", file=sys.stderr)
        return
    all_violations.extend(check_async_blocking(target))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Scan Python files for synchronous blocking calls inside async functions"
    )
    parser.add_argument("paths", nargs="+", help="Files or directories to analyze")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    all_violations: list[str] = []
    for p in args.paths:
        _process_path(p, all_violations)

    for v in all_violations:
        print(v)
    return 1 if all_violations else 0


if __name__ == "__main__":
    sys.exit(main())
