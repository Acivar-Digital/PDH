"""banned_fallbacks rule module: AST scanner for calculation fallback swallows.

Detects try...except blocks where except handlers return empty values or instances
(such as return Model(), return None, return {}, return [], return "", return 0)
to silently sweep calculation failures under the rug.
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Final, Literal

from pydantic import ConfigDict

from guard.rules.base import DiagnosticFinding

type BannedFallbackFindingType = Literal[
    "EMPTY_CONTAINER_RETURN",
    "NONE_RETURN",
    "EMPTY_STRING_RETURN",
    "ZERO_OR_FALSE_RETURN",
    "EMPTY_MODEL_RETURN",
]

RULE_ID: Final[str] = "BANNED_FALLBACK"

WHY_GUIDANCE: Final[str] = (
    "In Bazi calculation modules (src2/engine/), catching exceptions and returning "
    "empty defaults (None, '', 0, [], {}, Model()) fabricates false destiny "
    "calculations and silences critical bugs. The engine MUST fail loudly."
)

HOW_GUIDANCE: Final[str] = (
    "1. Remove the try...except block to let the calculation error bubble up, or\n"
    "2. Re-raise a domain exception: `raise BaziCalculationError(...) from err`\n"
    "3. If handling an external service error in an interface adapter, "
    "log the traceback to Sentry and propagate an explicit user-facing error message."
)

EXEMPT_EXCEPTIONS: Final[frozenset[str]] = frozenset(
    {
        "Exception",
        "ValueError",
        "TypeError",
        "RuntimeError",
        "KeyError",
        "BaseException",
    }
)


class BannedFallbackFinding(DiagnosticFinding):
    model_config = ConfigDict(extra="forbid")

    finding_type: BannedFallbackFindingType


def _is_none_return(val: ast.expr | None) -> bool:
    if val is None:
        return True
    return isinstance(val, ast.Constant) and val.value is None


def _is_empty_string(val: ast.expr | None) -> bool:
    return isinstance(val, ast.Constant) and val.value == ""


def _is_zero_or_false(val: ast.expr | None) -> bool:
    if not isinstance(val, ast.Constant):
        return False
    if val.value is False:
        return True
    return val.value == 0 and not isinstance(val.value, bool)


def _is_empty_container_literal(val: ast.expr | None) -> bool:
    if isinstance(val, ast.Dict):
        return len(val.keys) == 0
    if isinstance(val, (ast.List, ast.Tuple, ast.Set)):
        return len(val.elts) == 0
    return False


def _is_empty_container_call(val: ast.expr | None) -> bool:
    if not isinstance(val, ast.Call):
        return False
    if isinstance(val.func, ast.Name) and val.func.id in {"dict", "list", "set", "tuple"}:
        return len(val.args) == 0 and len(val.keywords) == 0
    return False


def _is_empty_collection(val: ast.expr | None) -> bool:
    return _is_empty_container_literal(val) or _is_empty_container_call(val)


def _get_call_identifier(func: ast.AST) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _has_call_arguments(val: ast.Call) -> bool:
    return bool(val.args or val.keywords)


def _is_empty_model_call(val: ast.expr | None) -> bool:
    if not isinstance(val, ast.Call) or _has_call_arguments(val):
        return False
    name = _get_call_identifier(val.func)
    if not name or not name[0].isupper():
        return False
    return name not in EXEMPT_EXCEPTIONS


def _classify_primitive_return(val: ast.expr | None) -> BannedFallbackFindingType | None:
    if _is_none_return(val):
        return "NONE_RETURN"
    if _is_empty_string(val):
        return "EMPTY_STRING_RETURN"
    if _is_zero_or_false(val):
        return "ZERO_OR_FALSE_RETURN"
    return None


def _classify_return_val(val: ast.expr | None) -> BannedFallbackFindingType | None:
    prim = _classify_primitive_return(val)
    if prim is not None:
        return prim
    if _is_empty_collection(val):
        return "EMPTY_CONTAINER_RETURN"
    if _is_empty_model_call(val):
        return "EMPTY_MODEL_RETURN"
    return None


def _process_stack_item(current: ast.AST, stack: list[ast.AST], returns: list[ast.Return]) -> None:
    if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return
    if isinstance(current, ast.Return):
        returns.append(current)
        return
    for child in ast.iter_child_nodes(current):
        if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            stack.append(child)


def _collect_handler_returns(handler: ast.ExceptHandler) -> list[ast.Return]:
    returns: list[ast.Return] = []
    stack: list[ast.AST] = list(handler.body)
    while stack:
        _process_stack_item(stack.pop(), stack, returns)
    return returns


def _format_what(fn_name: str, code_repr: str) -> str:
    if fn_name:
        return f"Exception handler in function '{fn_name}' returns an empty shell/primitive fallback: `{code_repr}`"
    return f"Exception handler returns an empty shell/primitive fallback: `{code_repr}`"


class BannedFallbackVisitor(ast.NodeVisitor):
    def __init__(self, file_path: str) -> None:
        self.file_path = file_path
        self.scope_stack: list[str] = []
        self.findings: list[BannedFallbackFinding] = []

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

    def visit_Try(self, node: ast.Try) -> None:
        for handler in node.handlers:
            self._inspect_handler(handler)
        self.generic_visit(node)

    def _current_scope_name(self) -> str:
        return "::".join(self.scope_stack) if self.scope_stack else ""

    def _inspect_handler(self, handler: ast.ExceptHandler) -> None:
        returns = _collect_handler_returns(handler)
        scope = self._current_scope_name()
        for ret in returns:
            finding_type = _classify_return_val(ret.value)
            if finding_type is not None:
                snippet = ast.unparse(ret)
                self.findings.append(
                    BannedFallbackFinding(
                        file_path=self.file_path,
                        line=ret.lineno,
                        rule_id=RULE_ID,
                        symbol=scope,
                        what=_format_what(scope, snippet),
                        why=WHY_GUIDANCE,
                        how=HOW_GUIDANCE,
                        code_snippet=snippet,
                        finding_type=finding_type,
                    )
                )


def scan_source(source_text: str, file_path: str) -> list[BannedFallbackFinding]:
    try:
        tree = ast.parse(source_text, filename=file_path)
    except SyntaxError:
        tree = None
    if tree is None:
        return []
    visitor = BannedFallbackVisitor(file_path)
    visitor.visit(tree)
    visitor.findings.sort(key=lambda f: f.line)
    return visitor.findings


def _read_source_safe(filepath: str | Path) -> tuple[str | None, str | None]:
    p = Path(filepath)
    if not p.is_file():
        return None, f"File not found: {filepath}"
    try:
        return p.read_text(encoding="utf-8"), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"Read error: {exc}"


def _is_valid_py_file(p: Path) -> bool:
    return "__pycache__" not in p.parts and ".venv" not in p.parts and p.suffix == ".py"


def _scan_directory(dir_path: Path) -> list[str]:
    violations: list[str] = []
    for py_file in sorted(dir_path.rglob("*.py")):
        if _is_valid_py_file(py_file):
            violations.extend(check_banned_fallbacks(py_file))
    return violations


def _format_read_error(path_str: str, err: str) -> list[str]:
    return [
        f"{path_str}:1: [{RULE_ID}]\n"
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


def check_banned_fallbacks(filepath: str | Path, source: str | None = None) -> list[str]:
    if source is not None:
        return _check_file_source(str(filepath), source)
    return _check_path_on_disk(Path(filepath))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan Python files for banned fallback returns in except handlers")
    parser.add_argument("paths", nargs="+", help="Files to analyze")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    all_violations: list[str] = []
    for p in args.paths:
        all_violations.extend(check_banned_fallbacks(p))

    for v in all_violations:
        print(v)
    return 1 if all_violations else 0


if __name__ == "__main__":
    sys.exit(main())
