"""frozen_boundaries rule module: AST scanner for cross-boundary immutability violations.

Enforces:
1. All cross-boundary models (Output, Result, Profile, Bundle, Payload, Message, Adapter, Capabilities)
   must declare ConfigDict(frozen=True).
2. Prevents shallow mutation regressions across engine and interface layers.
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Final

from guard.rules.base import DiagnosticFinding

type FrozenBoundariesFinding = DiagnosticFinding

FROZEN_BOUNDARIES_WHY: Final[str] = (
    "Cross-boundary data transfer objects and calculation results "
    "must be strictly immutable (frozen=True). Mutable models allow shallow reference "
    "leaks across the pipeline, corrupting state and caching layers."
)

CROSS_BOUNDARY_SUFFIXES: Final[frozenset[str]] = frozenset(
    {
        "Output",
        "Result",
        "Profile",
        "Bundle",
        "Payload",
        "Message",
        "Adapter",
        "Capabilities",
    }
)

EXEMPT_MODELS: Final[frozenset[str]] = frozenset()

EXEMPT_BASES: Final[frozenset[str]] = frozenset(
    {
        "Exception",
        "BaseException",
        "ValueError",
        "TypeError",
        "KeyError",
        "RuntimeError",
        "ABC",
        "Protocol",
        "Enum",
        "IntEnum",
        "StrEnum",
        "NodeVisitor",
        "NodeTransformer",
    }
)

KNOWN_PYDANTIC_BASES: Final[frozenset[str]] = frozenset(
    {
        "BaseModel",
        "RootModel",
        "GenericModel",
        "IERResult",
        "ChannelAdapter",
    }
)

MODEL_SUFFIXES: Final[tuple[str, ...]] = (
    "Model",
    "Schema",
    "Result",
    "Payload",
    "Message",
)


def _get_base_name(base: ast.AST) -> str:
    if isinstance(base, ast.Name):
        return base.id
    if isinstance(base, ast.Attribute):
        return base.attr
    if isinstance(base, ast.Subscript):
        return _get_base_name(base.value)
    return ""


def _is_exempt_class(node: ast.ClassDef) -> bool:
    for base in node.bases:
        if _get_base_name(base) in EXEMPT_BASES:
            return True
    return False


def _is_model_config_target(target: ast.AST) -> bool:
    return isinstance(target, ast.Name) and target.id == "model_config"


def _is_config_stmt(stmt: ast.stmt) -> bool:
    if isinstance(stmt, ast.Assign):
        return any(_is_model_config_target(t) for t in stmt.targets)
    if isinstance(stmt, ast.AnnAssign):
        return _is_model_config_target(stmt.target)
    return False


def _has_model_config(node: ast.ClassDef) -> bool:
    return any(_is_config_stmt(stmt) for stmt in node.body)


def _has_pydantic_base(node: ast.ClassDef) -> bool:
    for base in node.bases:
        name = _get_base_name(base)
        if name in KNOWN_PYDANTIC_BASES or name.endswith(MODEL_SUFFIXES):
            return True
    return False


def _is_pydantic_model(node: ast.ClassDef) -> bool:
    if _is_exempt_class(node):
        return False
    if _has_pydantic_base(node):
        return True
    return _has_model_config(node)


def _is_frozen_kw(kw: ast.keyword) -> bool:
    return kw.arg == "frozen" and isinstance(kw.value, ast.Constant) and kw.value.value is True


def _is_call_frozen_true(call: ast.Call) -> bool:
    return any(_is_frozen_kw(kw) for kw in call.keywords)


def _is_frozen_pair(k: ast.expr | None, v: ast.expr) -> bool:
    return isinstance(k, ast.Constant) and k.value == "frozen" and isinstance(v, ast.Constant) and v.value is True


def _is_dict_frozen_true(d: ast.Dict) -> bool:
    return any(_is_frozen_pair(k, v) for k, v in zip(d.keys, d.values, strict=False))


def _is_assign_frozen_true(stmt: ast.Assign | ast.AnnAssign) -> bool:
    val = stmt.value
    if isinstance(val, ast.Call):
        return _is_call_frozen_true(val)
    if isinstance(val, ast.Dict):
        return _is_dict_frozen_true(val)
    return False


def _is_frozen_target(target: ast.AST) -> bool:
    return isinstance(target, ast.Name) and target.id == "frozen"


def _is_frozen_assign(stmt: ast.stmt) -> bool:
    if not isinstance(stmt, ast.Assign):
        return False
    if not any(_is_frozen_target(t) for t in stmt.targets):
        return False
    return isinstance(stmt.value, ast.Constant) and stmt.value.value is True


def _is_config_class_frozen_true(cls_node: ast.ClassDef) -> bool:
    return any(_is_frozen_assign(stmt) for stmt in cls_node.body)


def _check_stmt_frozen(stmt: ast.stmt) -> bool:
    if isinstance(stmt, (ast.Assign, ast.AnnAssign)) and _is_config_stmt(stmt):
        return _is_assign_frozen_true(stmt)
    if isinstance(stmt, ast.ClassDef) and stmt.name == "Config":
        return _is_config_class_frozen_true(stmt)
    return False


def _has_class_kwarg_frozen(node: ast.ClassDef) -> bool:
    return any(
        kw.arg == "frozen" and isinstance(kw.value, ast.Constant) and kw.value.value is True for kw in node.keywords
    )


def _has_frozen_true(node: ast.ClassDef) -> bool:
    if _has_class_kwarg_frozen(node):
        return True
    return any(_check_stmt_frozen(stmt) for stmt in node.body)


def _format_how(cls_name: str) -> str:
    return (
        "Add frozen=True to the model_config at the top of the class body:\n"
        "  from pydantic import BaseModel, ConfigDict\n\n"
        f"  class {cls_name}(BaseModel):\n"
        '      model_config = ConfigDict(extra="forbid", frozen=True)\n'
        "      ..."
    )


def _get_code_snippet(node: ast.ClassDef, source_lines: list[str] | None) -> str | None:
    if not source_lines:
        return f"class {node.name}(BaseModel):"
    idx = node.lineno - 1
    if 0 <= idx < len(source_lines):
        return source_lines[idx].strip()
    return f"class {node.name}(BaseModel):"


def _is_cross_boundary_name(cls_name: str) -> bool:
    return any(cls_name.endswith(suffix) for suffix in CROSS_BOUNDARY_SUFFIXES)


def _create_finding(
    node: ast.ClassDef,
    file_path: str,
    source_lines: list[str] | None = None,
) -> DiagnosticFinding:
    cls_name = node.name
    snippet = _get_code_snippet(node, source_lines)
    return DiagnosticFinding(
        file_path=file_path,
        line=node.lineno,
        rule_id="FROZEN_BOUNDARIES",
        symbol=cls_name,
        what=f"Cross-boundary model '{cls_name}' must declare ConfigDict(frozen=True).",
        why=FROZEN_BOUNDARIES_WHY,
        how=_format_how(cls_name),
        code_snippet=snippet,
    )


def _validate_class(
    node: ast.ClassDef,
    file_path: str,
    source_lines: list[str] | None = None,
) -> DiagnosticFinding | None:
    if node.name in EXEMPT_MODELS:
        return None
    if not _is_cross_boundary_name(node.name):
        return None
    if not _is_pydantic_model(node):
        return None
    if _has_frozen_true(node):
        return None
    return _create_finding(node, file_path, source_lines)


def _collect_findings_from_tree(
    tree: ast.AST,
    file_path: str,
    source_lines: list[str],
) -> list[DiagnosticFinding]:
    findings: list[DiagnosticFinding] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            finding = _validate_class(node, file_path, source_lines)
            if finding is not None:
                findings.append(finding)
    findings.sort(key=lambda f: f.line)
    return findings


def scan_source(source_text: str, file_path: str = "") -> list[DiagnosticFinding]:
    tree = ast.parse(source_text, filename=file_path)
    return _collect_findings_from_tree(tree, file_path, source_text.splitlines())


def check_frozen_boundaries(
    filepath: str | Path,
    source: str | None = None,
) -> list[FrozenBoundariesFinding]:
    """Flag cross-boundary BaseModel classes missing frozen=True."""
    path = Path(filepath)
    if source is None:
        if not path.is_file():
            return []
        source = path.read_text(encoding="utf-8")
    return scan_source(source, str(path))


def _scan_cli_path(p: str) -> list[DiagnosticFinding]:
    path = Path(p)
    if not path.is_file():
        return []
    source = path.read_text(encoding="utf-8")
    return scan_source(source, str(path))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan Python files for cross-boundary frozen=True compliance")
    parser.add_argument("paths", nargs="+", help="Files to analyze")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    all_violations: list[DiagnosticFinding] = []
    for p in args.paths:
        all_violations.extend(_scan_cli_path(p))

    for v in all_violations:
        print(v.format_diagnostic())
    return 1 if all_violations else 0


if __name__ == "__main__":
    sys.exit(main())
