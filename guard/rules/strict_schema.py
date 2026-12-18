"""strict_schema rule module: AST scanner for Pydantic schema strictness violations.

Enforces:
1. All Pydantic BaseModel classes in src2 must set model_config = ConfigDict(extra="forbid").
2. Flags extra="ignore" or extra="allow" as schema cheating.
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Final

from guard.rules.base import DiagnosticFinding

type StrictSchemaFinding = DiagnosticFinding

STRICT_SCHEMA_WHY: Final[str] = (
    "In BaziForecaster, extra='ignore' or extra='allow' silently sweeps missing "
    "calculation fields and schema desynchronizations under the rug. All domain and "
    "calculation schemas must reject unmapped fields to ensure calculation data integrity."
)

EXEMPT_BASES: Final[frozenset[str]] = frozenset(
    {
        "Exception",
        "BaseException",
        "ValueError",
        "TypeError",
        "KeyError",
        "RuntimeError",
        "Enum",
        "IntEnum",
        "StrEnum",
        "NodeVisitor",
        "NodeTransformer",
        "ABC",
        "Protocol",
        "TestCase",
        "IsolatedAsyncioTestCase",
        "SpanProcessor",
        "BaseSettings",
    }
)

KNOWN_PYDANTIC_BASES: Final[frozenset[str]] = frozenset(
    {
        "BaseModel",
        "RootModel",
        "GenericModel",
    }
)


def _format_how(cls_name: str) -> str:
    return (
        "Add or update the model configuration at the top of the class body:\n"
        "  from pydantic import BaseModel, ConfigDict\n\n"
        f"  class {cls_name}(BaseModel):\n"
        '      model_config = ConfigDict(extra="forbid")\n'
        "      ..."
    )


def _get_base_name(base: ast.AST) -> str:
    if isinstance(base, ast.Name):
        return base.id
    if isinstance(base, ast.Attribute):
        return base.attr
    return ""


def _is_exempt_class(node: ast.ClassDef) -> bool:
    for base in node.bases:
        base_name = _get_base_name(base)
        if base_name in EXEMPT_BASES:
            return True
    return False


def _is_model_config_target(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id == "model_config"


def _is_config_stmt(stmt: ast.stmt) -> bool:
    if isinstance(stmt, ast.Assign):
        return any(_is_model_config_target(t) for t in stmt.targets)
    if isinstance(stmt, ast.AnnAssign):
        return _is_model_config_target(stmt.target)
    return isinstance(stmt, ast.ClassDef) and stmt.name == "Config"


def _has_model_config_attr(node: ast.ClassDef) -> bool:
    return any(_is_config_stmt(stmt) for stmt in node.body)


def _has_known_base(node: ast.ClassDef) -> bool:
    for base in node.bases:
        base_name = _get_base_name(base)
        if base_name in KNOWN_PYDANTIC_BASES:
            return True
        if base_name.endswith(("Model", "Schema", "Result", "State", "Params", "Payload", "Request", "Response")):
            return True
    return False


def _is_pydantic_model_class(node: ast.ClassDef) -> bool:
    if _is_exempt_class(node):
        return False
    if _has_known_base(node):
        return True
    return _has_model_config_attr(node)


def _extract_val_extra(val_node: ast.AST) -> str | None:
    if isinstance(val_node, ast.Constant) and isinstance(val_node.value, str):
        return val_node.value
    if isinstance(val_node, ast.Attribute):
        return val_node.attr.lower()
    return None


def _extract_kw_extra(kw: ast.keyword) -> str | None:
    if kw.arg == "extra":
        return _extract_val_extra(kw.value)
    return None


def _extract_extra_from_call(call: ast.Call) -> str | None:
    for kw in call.keywords:
        extra = _extract_kw_extra(kw)
        if extra is not None:
            return extra
    return None


def _extract_dict_pair_extra(k: ast.expr | None, v: ast.expr) -> str | None:
    if isinstance(k, ast.Constant) and k.value == "extra":
        return _extract_val_extra(v)
    return None


def _extract_extra_from_dict(d: ast.Dict) -> str | None:
    for k, v in zip(d.keys, d.values, strict=False):
        extra = _extract_dict_pair_extra(k, v)
        if extra is not None:
            return extra
    return None


def _extract_extra_from_config_assign(stmt: ast.Assign) -> str | None:
    is_extra_target = any(isinstance(t, ast.Name) and t.id == "extra" for t in stmt.targets)
    if is_extra_target:
        return _extract_val_extra(stmt.value)
    return None


def _extract_extra_from_config_class(cls_node: ast.ClassDef) -> str | None:
    for stmt in cls_node.body:
        if isinstance(stmt, ast.Assign):
            extra = _extract_extra_from_config_assign(stmt)
            if extra is not None:
                return extra
    return None


def _parse_assign_extra(stmt: ast.Assign | ast.AnnAssign) -> tuple[bool, str | None]:
    if isinstance(stmt.value, ast.Call):
        return True, _extract_extra_from_call(stmt.value)
    if isinstance(stmt.value, ast.Dict):
        return True, _extract_extra_from_dict(stmt.value)
    return True, None


def _inspect_stmt_extra(stmt: ast.stmt) -> tuple[bool, str | None]:
    if isinstance(stmt, (ast.Assign, ast.AnnAssign)) and _is_config_stmt(stmt):
        return _parse_assign_extra(stmt)
    if isinstance(stmt, ast.ClassDef) and stmt.name == "Config":
        return True, _extract_extra_from_config_class(stmt)
    return False, None


def _find_class_extra_setting(node: ast.ClassDef) -> tuple[bool, str | None]:
    for stmt in node.body:
        found, extra = _inspect_stmt_extra(stmt)
        if found:
            return True, extra
    return False, None


def _get_code_snippet(node: ast.ClassDef, source_lines: list[str] | None) -> str | None:
    if not source_lines:
        return f"class {node.name}(BaseModel):"
    idx = node.lineno - 1
    if 0 <= idx < len(source_lines):
        return source_lines[idx].strip()
    return f"class {node.name}(BaseModel):"


def _create_finding(
    node: ast.ClassDef,
    file_path: str,
    what: str,
    snippet: str | None,
) -> DiagnosticFinding:
    return DiagnosticFinding(
        file_path=file_path,
        line=node.lineno,
        rule_id="STRICT_SCHEMA",
        symbol=node.name,
        what=what,
        why=STRICT_SCHEMA_WHY,
        how=_format_how(node.name),
        code_snippet=snippet,
    )


def _format_extra_violation(
    node: ast.ClassDef,
    file_path: str,
    extra_val: str | None,
    snippet: str | None,
) -> DiagnosticFinding:
    if extra_val == "ignore":
        return _create_finding(
            node,
            file_path,
            f"Pydantic model '{node.name}' specifies extra='ignore'.",
            snippet,
        )
    if extra_val == "allow":
        return _create_finding(
            node,
            file_path,
            f"Pydantic model '{node.name}' specifies extra='allow'.",
            snippet,
        )
    return _create_finding(
        node,
        file_path,
        f"Pydantic model '{node.name}' is missing explicit model_config = ConfigDict(extra='forbid').",
        snippet,
    )


def _validate_class_schema(
    node: ast.ClassDef,
    file_path: str,
    source_lines: list[str] | None = None,
) -> DiagnosticFinding | None:
    if not _is_pydantic_model_class(node):
        return None
    found_config, extra_val = _find_class_extra_setting(node)
    snippet = _get_code_snippet(node, source_lines)
    if not found_config:
        return _create_finding(
            node,
            file_path,
            f"Pydantic model '{node.name}' is missing explicit model_config = ConfigDict(extra='forbid').",
            snippet,
        )
    if extra_val == "forbid":
        return None
    return _format_extra_violation(node, file_path, extra_val, snippet)


def _collect_class_findings(
    tree: ast.AST,
    file_path: str,
    source_lines: list[str] | None = None,
) -> list[DiagnosticFinding]:
    findings: list[DiagnosticFinding] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            finding = _validate_class_schema(node, file_path, source_lines)
            if finding is not None:
                findings.append(finding)
    return findings


def scan_source(source_text: str, file_path: str) -> list[DiagnosticFinding]:
    try:
        tree = ast.parse(source_text, filename=file_path)
    except SyntaxError:
        tree = None
    if tree is None:
        return []
    source_lines = source_text.splitlines()
    findings = _collect_class_findings(tree, file_path, source_lines)
    findings.sort(key=lambda f: f.line)
    return findings


def _is_valid_py_file(p: Path) -> bool:
    return "__pycache__" not in p.parts and ".venv" not in p.parts and p.suffix == ".py"


def _scan_directory(dir_path: Path) -> list[str]:
    violations: list[str] = []
    for py_file in sorted(dir_path.rglob("*.py")):
        if _is_valid_py_file(py_file):
            violations.extend(check_strict_schema(py_file))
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


def check_strict_schema(filepath: str | Path, source: str | None = None) -> list[str]:
    if source is not None:
        findings = scan_source(source, str(filepath))
        return [f.format_diagnostic() for f in findings]
    p = Path(filepath)
    if p.is_dir():
        return _scan_directory(p)
    return _scan_file_path(p)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan Python files for strict Pydantic schema compliance")
    parser.add_argument("paths", nargs="+", help="Files to analyze")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    all_violations: list[str] = []
    for p in args.paths:
        all_violations.extend(check_strict_schema(p))

    for v in all_violations:
        print(v)
    return 1 if all_violations else 0


if __name__ == "__main__":
    sys.exit(main())
