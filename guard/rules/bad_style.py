"""bad_style rule module: AST scanner for Google style guide and anti-slop violations.

Checks:
1. MUTABLE_DEFAULT: Mutable default arguments (list, dict, set).
2. MISSING_TYPE_HINTS: Missing parameter or return type annotations.
3. UNSAFE_OPEN: open() calls outside 'with' / 'async with' context managers.
4. BARE_EXCEPT: Bare 'except:' clauses.
5. SWALLOWED_EXCEPTION: Broad exceptions caught and swallowed with 'pass' or '...'.
6. LEGACY_TYPE_ALIAS: Legacy typing.TypeAlias import or annotation.
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Final, Literal

from guard.rules.base import DiagnosticFinding

type BadStyleFindingType = Literal[
    "MUTABLE_DEFAULT",
    "MISSING_TYPE_HINTS",
    "UNSAFE_OPEN",
    "BARE_EXCEPT",
    "SWALLOWED_EXCEPTION",
    "LEGACY_TYPE_ALIAS",
]

type BadStyleFinding = DiagnosticFinding

RULE_ID: Final[str] = "BAD_STYLE"

WHY_MUTABLE_DEFAULT: Final[str] = (
    "Mutable default arguments (list, dict, set) retain mutated state across function calls, "
    "causing shared state bugs and data leaks."
)
HOW_MUTABLE_DEFAULT: Final[str] = (
    "Use `None` as the default argument value and initialize the mutable object inside the function body:\n"
    "  def func(items: list[int] | None = None) -> list[int]:\n"
    "      if items is None:\n"
    "          items = []"
)

WHY_TYPE_HINTS: Final[str] = (
    "Strict typing is mandatory. Missing type annotations bypass static type checking "
    "and weaken Pydantic and Pyright safety guarantees."
)
HOW_TYPE_HINTS: Final[str] = (
    "Add explicit type annotations for all parameters and return types:\n"
    "  def func(x: int, name: str) -> bool:\n"
    "      ..."
)

WHY_UNSAFE_OPEN: Final[str] = (
    "Calling open() without a context manager risks leaking file descriptors on exceptions or unclosed handles."
)
HOW_UNSAFE_OPEN: Final[str] = (
    "Wrap file operations in a context manager:\n  with open(path, 'r', encoding='utf-8') as f:\n      data = f.read()"
)

WHY_BARE_EXCEPT: Final[str] = (
    "Anti-slop AST standards require explicit exception handling. Bare 'except:' catches all exceptions "
    "including KeyboardInterrupt and SystemExit, hiding fatal signals."
)
HOW_BARE_EXCEPT: Final[str] = (
    "Catch specific exceptions explicitly:\n"
    "  try:\n"
    "      ...\n"
    "  except SpecificError as err:\n"
    "      logger.error('Error: %s', err)"
)

WHY_SWALLOWED_EXCEPTION: Final[str] = (
    "Silently swallowing broad exceptions with 'pass' or '...' masks underlying bugs and causes calculations "
    "to fail silently."
)
HOW_SWALLOWED_EXCEPTION: Final[str] = (
    "1. Catch specific exceptions instead of broad 'Exception'.\n"
    "2. Log the exception or re-raise:\n"
    "  except SpecificError as err:\n"
    "      logger.warning('Failed operation: %s', err)"
)

WHY_LEGACY_TYPE_ALIAS: Final[str] = (
    "Python 3.14 and Ruff UP040 require PEP 695 `type Foo = Bar` syntax instead of typing.TypeAlias."
)
HOW_LEGACY_TYPE_ALIAS: Final[str] = "Replace with PEP 695 type alias syntax:\n  type MyType = str | int"


def _is_broad_tuple(handler_type: ast.Tuple) -> bool:
    for elt in handler_type.elts:
        if isinstance(elt, ast.Name) and elt.id in ("Exception", "BaseException"):
            return True
    return False


def _is_broad_exception(handler_type: ast.expr) -> bool:
    if isinstance(handler_type, ast.Name):
        return handler_type.id in ("Exception", "BaseException")
    if isinstance(handler_type, ast.Tuple):
        return _is_broad_tuple(handler_type)
    return False


def _is_ellipsis_stmt(stmt: ast.stmt) -> bool:
    return isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis


def _is_swallowed_body(body: list[ast.stmt]) -> bool:
    if not body:
        return True
    if len(body) != 1:
        return False
    stmt = body[0]
    if isinstance(stmt, ast.Pass):
        return True
    return _is_ellipsis_stmt(stmt)


def _args_missing_annotations(args: list[ast.arg]) -> bool:
    for arg in args:
        if arg.arg not in ("self", "cls") and not arg.annotation:
            return True
    return False


def _is_type_alias_ann(ann: ast.expr) -> bool:
    if isinstance(ann, ast.Name) and ann.id == "TypeAlias":
        return True
    return isinstance(ann, ast.Attribute) and ann.attr == "TypeAlias"


class StyleAndSlopVisitor(ast.NodeVisitor):
    def __init__(self, file_path: str) -> None:
        self.file_path = file_path
        self.findings: list[DiagnosticFinding] = []
        self.safe_opens: set[int] = set()

    def visit_With(self, node: ast.With) -> None:
        self._record_with_items(node.items)
        self.generic_visit(node)

    def visit_AsyncWith(self, node: ast.AsyncWith) -> None:
        self._record_with_items(node.items)
        self.generic_visit(node)

    def _record_with_items(self, items: list[ast.withitem]) -> None:
        for item in items:
            self._check_withitem(item)

    def _check_withitem(self, item: ast.withitem) -> None:
        if not isinstance(item.context_expr, ast.Call):
            return
        call = item.context_expr
        if isinstance(call.func, ast.Name) and call.func.id == "open":
            self.safe_opens.add(call.lineno)

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Name) and node.func.id == "open" and node.lineno not in self.safe_opens:
            self.findings.append(
                DiagnosticFinding(
                    file_path=self.file_path,
                    line=node.lineno,
                    rule_id=RULE_ID,
                    symbol="<open>",
                    what="open() called outside 'with' / 'async with' context manager.",
                    why=WHY_UNSAFE_OPEN,
                    how=HOW_UNSAFE_OPEN,
                    code_snippet=ast.unparse(node),
                )
            )
        self.generic_visit(node)

    def visit_Try(self, node: ast.Try) -> None:
        for handler in node.handlers:
            self._check_handler(handler)
        self.generic_visit(node)

    def _check_handler(self, handler: ast.ExceptHandler) -> None:
        if handler.type is None:
            self.findings.append(
                DiagnosticFinding(
                    file_path=self.file_path,
                    line=handler.lineno,
                    rule_id=RULE_ID,
                    symbol="<except>",
                    what="Bare 'except:' catches all exceptions including KeyboardInterrupt.",
                    why=WHY_BARE_EXCEPT,
                    how=HOW_BARE_EXCEPT,
                    code_snippet=ast.unparse(handler),
                )
            )
            return
        if _is_broad_exception(handler.type) and _is_swallowed_body(handler.body):
            self.findings.append(
                DiagnosticFinding(
                    file_path=self.file_path,
                    line=handler.lineno,
                    rule_id=RULE_ID,
                    symbol="<except>",
                    what="Broad exception caught and swallowed with 'pass' or '...' in except block.",
                    why=WHY_SWALLOWED_EXCEPTION,
                    how=HOW_SWALLOWED_EXCEPTION,
                    code_snippet=ast.unparse(handler),
                )
            )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module in ("typing", "typing_extensions"):
            self._check_type_alias_imports(node)
        self.generic_visit(node)

    def _check_type_alias_imports(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name == "TypeAlias":
                self.findings.append(
                    DiagnosticFinding(
                        file_path=self.file_path,
                        line=node.lineno,
                        rule_id=RULE_ID,
                        symbol="TypeAlias",
                        what="Legacy 'TypeAlias' import from typing. Python 3.14 PEP 695 type aliases are required.",
                        why=WHY_LEGACY_TYPE_ALIAS,
                        how=HOW_LEGACY_TYPE_ALIAS,
                        code_snippet=ast.unparse(node),
                    )
                )

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if _is_type_alias_ann(node.annotation):
            target_name = ast.unparse(node.target)
            self.findings.append(
                DiagnosticFinding(
                    file_path=self.file_path,
                    line=node.lineno,
                    rule_id=RULE_ID,
                    symbol=target_name,
                    what=f"Legacy 'TypeAlias' annotation on '{target_name}'. Python 3.14 PEP 695 type aliases are required.",
                    why=WHY_LEGACY_TYPE_ALIAS,
                    how=HOW_LEGACY_TYPE_ALIAS,
                    code_snippet=ast.unparse(node),
                )
            )
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._check_function(node)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._check_function(node)
        self.generic_visit(node)

    def _check_mutable_defaults(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        all_defaults = list(node.args.defaults)
        all_defaults.extend([d for d in node.args.kw_defaults if d is not None])
        for default in all_defaults:
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                self.findings.append(
                    DiagnosticFinding(
                        file_path=self.file_path,
                        line=node.lineno,
                        rule_id=RULE_ID,
                        symbol=node.name,
                        what=f"Mutable default argument in function '{node.name}'.",
                        why=WHY_MUTABLE_DEFAULT,
                        how=HOW_MUTABLE_DEFAULT,
                        code_snippet=ast.unparse(node.args),
                    )
                )

    def _has_missing_annotations(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
        if not node.returns and node.name not in ("__init__", "__new__"):
            return True
        all_args = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
        return _args_missing_annotations(all_args)

    def _check_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self._check_mutable_defaults(node)
        if self._has_missing_annotations(node):
            self.findings.append(
                DiagnosticFinding(
                    file_path=self.file_path,
                    line=node.lineno,
                    rule_id=RULE_ID,
                    symbol=node.name,
                    what=f"Function '{node.name}' is missing parameter or return type annotations.",
                    why=WHY_TYPE_HINTS,
                    how=HOW_TYPE_HINTS,
                    code_snippet=f"def {node.name}(...)",
                )
            )


def scan_source(source_text: str, rel_path: str) -> list[DiagnosticFinding]:
    try:
        tree = ast.parse(source_text, filename=rel_path)
    except SyntaxError:
        tree = None
    if tree is None:
        return []
    visitor = StyleAndSlopVisitor(rel_path)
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
            violations.extend(check_bad_style(py_file))
    return violations


def _format_read_error(path_str: str, err: str) -> list[str]:
    msg = f"{path_str}:1: [{RULE_ID}]\n  • WHAT: {err}\n  • WHY:  File could not be read.\n  • HOW:  Verify file path and permissions."
    return [msg]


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


def check_bad_style(filepath: str | Path, source: str | None = None) -> list[str]:
    """Scan a file or directory for style and slop violations, returning formatted diagnostic strings."""
    if source is not None:
        return _check_file_source(str(filepath), source)
    return _check_path_on_disk(Path(filepath))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan Python files for Google style guide and anti-slop violations")
    parser.add_argument("paths", nargs="+", help="Files or directories to analyze")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    all_violations: list[str] = []
    for p in args.paths:
        all_violations.extend(check_bad_style(p))

    for v in all_violations:
        print(v)
    return 1 if all_violations else 0


if __name__ == "__main__":
    sys.exit(main())
