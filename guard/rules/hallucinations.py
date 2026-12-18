"""AST Scanner & Hallucination Detector for refactored code and static boundaries."""

from __future__ import annotations

import argparse
import ast
import importlib
import sys
from collections import defaultdict
from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from guard.rules.base import DiagnosticFinding

type HallucinationFindingType = Literal[
    "HALLUCINATED_FIELD",
    "MISSING_FIELD",
    "NEW_OBJECT",
    "INVALID_IMPORT",
    "SUSPICIOUS_API_USAGE",
    "CALL_SIGNATURE_DRIFT",
    "EXCESSIVE_TRY_BLOCKS",
]

RULE_ID: Final[str] = "HALLUCINATION_TRAP"

WHY_GUIDANCE: Final[str] = (
    "Hallucinated imports or fabricated engine APIs break runtime execution and cause silent metadata distortion."
)

HOW_GUIDANCE: Final[str] = (
    "1. Verify the module exists in src2/\n"
    "2. Use canonical symbols from src2/engine/ or src2/core/models/\n"
    "3. Check pyproject.toml for valid installed dependencies."
)

PYDANTIC_OBJECTS: Final[frozenset[str]] = frozenset(
    {
        "chart_profile",
        "scoring_results",
        "module_6_model",
        "root_results",
        "interaction_results",
        "medicine_results",
        "macro_results",
        "shen_profile",
        "strength_profile",
        "causal_results",
        "oracle_results",
        "trigger_results_model",
        "dm_strength_tier1",
        "clash_activation_results",
        "accumulated_damage",
        "engine_output",
        "engine_outputs_payload",
    }
)

SAFE_GET_OBJECTS: Final[frozenset[str]] = frozenset(
    {
        "dict",
        "kwargs",
        "data",
        "payload",
        "config",
        "environ",
        "options",
        "env",
        "cache",
        "headers",
    }
)


class HallucinationFinding(DiagnosticFinding):
    """Diagnostic finding specialized for hallucinated symbols, fields, or APIs."""

    model_config = ConfigDict(extra="forbid")

    finding_type: HallucinationFindingType


class HallucinationReport(BaseModel):
    """Structured report aggregating all hallucination findings and errors."""

    model_config = ConfigDict(extra="forbid")

    target_file: str
    original_file: str | None = None
    total_findings: int = 0
    findings: list[HallucinationFinding] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


def _format_what(detail: str) -> str:
    return f"Hallucinated token, fake mock, or non-existent engine module reference detected: {detail}"


def _make_new_object_finding(ref_path: str, obj: str) -> HallucinationFinding:
    return HallucinationFinding(
        file_path=ref_path,
        line=1,
        rule_id=RULE_ID,
        symbol=obj,
        what=_format_what(f"unknown object reference '{obj}' (not found in original usage)."),
        why=WHY_GUIDANCE,
        how=HOW_GUIDANCE,
        code_snippet=obj,
        finding_type="NEW_OBJECT",
    )


def _make_hallucinated_field_finding(ref_path: str, obj: str, fields: set[str]) -> HallucinationFinding:
    sorted_fields = sorted(fields)
    first_field = sorted_fields[0] if sorted_fields else "unknown"
    return HallucinationFinding(
        file_path=ref_path,
        line=1,
        rule_id=RULE_ID,
        symbol=obj,
        what=_format_what(f"hallucinated fields on '{obj}': {sorted_fields}"),
        why=WHY_GUIDANCE,
        how=HOW_GUIDANCE,
        code_snippet=f"{obj}.{first_field}",
        finding_type="HALLUCINATED_FIELD",
    )


def _make_missing_field_finding(ref_path: str, obj: str, fields: set[str]) -> HallucinationFinding:
    sorted_fields = sorted(fields)
    first_field = sorted_fields[0] if sorted_fields else "unknown"
    return HallucinationFinding(
        file_path=ref_path,
        line=1,
        rule_id=RULE_ID,
        symbol=obj,
        what=_format_what(f"missing fields on '{obj}' expected from original: {sorted_fields}"),
        why=WHY_GUIDANCE,
        how=HOW_GUIDANCE,
        code_snippet=f"{obj}.{first_field}",
        finding_type="MISSING_FIELD",
    )


def _make_invalid_import_finding(file_path: str, symbol: str, module_path: str, detail: str) -> HallucinationFinding:
    return HallucinationFinding(
        file_path=file_path,
        line=1,
        rule_id=RULE_ID,
        symbol=symbol,
        what=_format_what(f"invalid import: {detail}"),
        why=WHY_GUIDANCE,
        how=HOW_GUIDANCE,
        code_snippet=f"from {module_path} import {symbol}",
        finding_type="INVALID_IMPORT",
    )


def _make_suspicious_api_finding(file_path: str, line: int, obj_name: str) -> HallucinationFinding:
    return HallucinationFinding(
        file_path=file_path,
        line=line,
        rule_id=RULE_ID,
        symbol=obj_name,
        what=_format_what(
            f"suspicious API usage: '.{obj_name}.get()' — verify '{obj_name}' "
            "is dict-like (not registry/enum/Pydantic model)."
        ),
        why=WHY_GUIDANCE,
        how=HOW_GUIDANCE,
        code_snippet=f"{obj_name}.get(...)",
        finding_type="SUSPICIOUS_API_USAGE",
    )


def _make_call_drift_finding(
    file_path: str, line: int, name: str, count: int, expected_count: int
) -> HallucinationFinding:
    return HallucinationFinding(
        file_path=file_path,
        line=line,
        rule_id=RULE_ID,
        symbol=name,
        what=_format_what(f"call to '{name}' has {count} args, original used {expected_count}."),
        why=WHY_GUIDANCE,
        how=HOW_GUIDANCE,
        code_snippet=f"{name}(...)",
        finding_type="CALL_SIGNATURE_DRIFT",
    )


def _make_try_count_finding(file_path: str, line: int, count: int) -> HallucinationFinding:
    return HallucinationFinding(
        file_path=file_path,
        line=line,
        rule_id=RULE_ID,
        symbol="try_blocks",
        what=_format_what(
            f"excessive try blocks detected: TRY COUNT = {count} (>= 3) — anti-pattern exceeding Kill-Tries guidelines."
        ),
        why=WHY_GUIDANCE,
        how=HOW_GUIDANCE,
        code_snippet="try: ...",
        finding_type="EXCESSIVE_TRY_BLOCKS",
    )


def _parse_ast_safe(filepath: str | Path) -> ast.AST | None:
    p = Path(filepath)
    if not p.is_file():
        return None
    source = None
    try:
        source = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        source = None
    if source is None:
        return None
    tree = None
    try:
        tree = ast.parse(source, filename=str(p))
    except SyntaxError:
        tree = None
    return tree


def extract_model_field_usage(filepath: str) -> dict[str, set[str]]:
    tree = _parse_ast_safe(filepath)
    if tree is None:
        return {}

    usage: dict[str, set[str]] = defaultdict(set)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            usage[node.value.id].add(node.attr)
    return dict(usage)


def _collect_tree_imports(tree: ast.AST) -> dict[str, str]:
    imports: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            for alias in node.names:
                imports[alias.name] = mod
    return imports


def extract_imports(filepath: str) -> dict[str, str]:
    tree = _parse_ast_safe(filepath)
    if tree is None:
        return {}
    return _collect_tree_imports(tree)


def _extract_call_node(node: ast.Call) -> tuple[str, int, int] | None:
    if isinstance(node.func, ast.Name):
        return (node.func.id, node.lineno, len(node.args))
    if isinstance(node.func, ast.Attribute):
        return (node.func.attr, node.lineno, len(node.args))
    return None


def extract_calls(filepath: str) -> list[tuple[str, int, int]]:
    tree = _parse_ast_safe(filepath)
    if tree is None:
        return []

    calls: list[tuple[str, int, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            info = _extract_call_node(node)
            if info:
                calls.append(info)
    return calls


def _check_object_fields(
    obj: str,
    orig_usage: dict[str, set[str]],
    ref_usage: dict[str, set[str]],
    ref_path: str,
) -> list[HallucinationFinding]:
    ref_fields = ref_usage.get(obj, set())
    orig_fields = orig_usage.get(obj, set())

    if obj not in orig_usage:
        return [_make_new_object_finding(ref_path, obj)]

    findings: list[HallucinationFinding] = []
    hallucinated = ref_fields - orig_fields
    if hallucinated:
        findings.append(_make_hallucinated_field_finding(ref_path, obj, hallucinated))

    missing = orig_fields - ref_fields
    if missing:
        findings.append(_make_missing_field_finding(ref_path, obj, missing))

    return findings


def compare_pydantic_fields(
    original_path: str | Path,
    refactored_path: str | Path,
) -> list[HallucinationFinding]:
    orig_usage = extract_model_field_usage(str(original_path))
    ref_usage = extract_model_field_usage(str(refactored_path))

    findings: list[HallucinationFinding] = []
    for obj in PYDANTIC_OBJECTS:
        if obj in ref_usage:
            findings.extend(_check_object_fields(obj, orig_usage, ref_usage, str(refactored_path)))

    return findings


def _try_import_module(module_path: str, symbol: str) -> tuple[object | None, str | None]:
    mod = None
    err: str | None = None
    try:
        mod = importlib.import_module(module_path)
    except ImportError as e:
        err = f"Cannot import module '{module_path}': {e}"
    except Exception as e:
        err = f"Import verification error for '{symbol}' from '{module_path}': {e}"
    return mod, err


def _import_module_and_verify(symbol: str, module_path: str, file_path: str) -> HallucinationFinding | None:
    mod, err = _try_import_module(module_path, symbol)
    if err is not None:
        return _make_invalid_import_finding(file_path, symbol, module_path, err)
    if mod is not None and not hasattr(mod, symbol):
        detail = f"Symbol '{symbol}' does not exist in module '{module_path}'"
        return _make_invalid_import_finding(file_path, symbol, module_path, detail)
    return None


def validate_import_paths(refactored_path: str | Path) -> list[HallucinationFinding]:
    findings: list[HallucinationFinding] = []
    ref_imports = extract_imports(str(refactored_path))

    for symbol, module_path in ref_imports.items():
        if module_path and module_path.startswith(("src2", "council", "core")):
            finding = _import_module_and_verify(symbol, module_path, str(refactored_path))
            if finding is not None:
                findings.append(finding)

    return findings


def _get_attribute_name(node: ast.Call) -> tuple[str, str] | None:
    if not isinstance(node.func, ast.Attribute):
        return None
    if not isinstance(node.func.value, ast.Name):
        return None
    return node.func.value.id, node.func.attr


def _check_suspicious_call(
    obj_name: str,
    attr_name: str,
    line: int,
    imported_symbols: set[str],
    file_path: str,
) -> HallucinationFinding | None:
    if attr_name != "get" or not obj_name:
        return None
    if obj_name in SAFE_GET_OBJECTS or obj_name not in imported_symbols:
        return None
    return _make_suspicious_api_finding(file_path, line, obj_name)


def _collect_api_usage_findings(
    tree: ast.AST,
    imported_symbols: set[str],
    file_path: str,
) -> list[HallucinationFinding]:
    findings: list[HallucinationFinding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        target = _get_attribute_name(node)
        if not target:
            continue
        obj_name, attr_name = target
        f = _check_suspicious_call(obj_name, attr_name, node.lineno, imported_symbols, file_path)
        if f:
            findings.append(f)
    return findings


def validate_api_usage(refactored_path: str | Path) -> list[HallucinationFinding]:
    ref_imports = extract_imports(str(refactored_path))
    imported_symbols = set(ref_imports.keys())
    tree = _parse_ast_safe(refactored_path)
    if tree is None:
        return []
    return _collect_api_usage_findings(tree, imported_symbols, str(refactored_path))


def _build_orig_call_counts(orig_calls: list[tuple[str, int, int]]) -> dict[str, int]:
    orig_call_counts: dict[str, int] = {}
    for name, _line, count in orig_calls:
        if name not in orig_call_counts:
            orig_call_counts[name] = count
    return orig_call_counts


def _check_call_signature(
    name: str,
    line: int,
    count: int,
    orig_call_counts: dict[str, int],
    file_path: str,
) -> HallucinationFinding | None:
    if name not in orig_call_counts:
        return None
    expected_count = orig_call_counts[name]
    if expected_count > 0 and count != expected_count:
        return _make_call_drift_finding(file_path, line, name, count, expected_count)
    return None


def compare_call_signatures(
    original_path: str | Path,
    refactored_path: str | Path,
) -> list[HallucinationFinding]:
    orig_calls = extract_calls(str(original_path))
    ref_calls = extract_calls(str(refactored_path))

    orig_call_counts = _build_orig_call_counts(orig_calls)
    findings: list[HallucinationFinding] = []

    for name, line, count in ref_calls:
        f = _check_call_signature(name, line, count, orig_call_counts, str(refactored_path))
        if f:
            findings.append(f)

    return findings


def _find_try_nodes(tree: ast.AST) -> list[ast.Try]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.Try)]


def check_try_count(file_path: str | Path) -> list[HallucinationFinding]:
    tree = _parse_ast_safe(file_path)
    if tree is None:
        return []

    try_nodes = _find_try_nodes(tree)
    if len(try_nodes) < 3:
        return []

    first_line = try_nodes[0].lineno
    return [_make_try_count_finding(str(file_path), first_line, len(try_nodes))]


def run_hallucination_check(
    refactored_path: str | Path,
    original_path: str | Path | None = None,
) -> HallucinationReport:
    ref_path = Path(refactored_path)
    if not ref_path.exists():
        return HallucinationReport(
            target_file=str(ref_path),
            total_findings=0,
            findings=[],
            errors=[f"Target file does not exist: {ref_path}"],
        )

    findings: list[HallucinationFinding] = []
    findings.extend(validate_import_paths(ref_path))
    findings.extend(validate_api_usage(ref_path))
    findings.extend(check_try_count(ref_path))

    if original_path is not None:
        orig_path = Path(original_path)
        if orig_path.exists():
            findings.extend(compare_pydantic_fields(orig_path, ref_path))
            findings.extend(compare_call_signatures(orig_path, ref_path))

    return HallucinationReport(
        target_file=str(ref_path),
        original_file=str(original_path) if original_path else None,
        total_findings=len(findings),
        findings=findings,
        errors=[],
    )


def check_hallucinations(
    refactored_path: str | Path,
    original_path: str | Path | None = None,
) -> list[str]:
    """Audit Python code for hallucinations, import errors, and API drift."""
    report = run_hallucination_check(refactored_path, original_path)
    return [f.format_diagnostic() for f in report.findings]


def _print_report_body(report: HallucinationReport) -> None:
    if not report.findings:
        print("✓ Zero hallucinations or import/API boundary defects detected.")
        return
    for f in report.findings:
        print(f.format_diagnostic())


def _print_report_errors(report: HallucinationReport) -> None:
    print("\n" + "-" * 80)
    print(f"Total Findings Found : {report.total_findings}")
    if report.errors:
        print("\nErrors:")
        for err in report.errors:
            print(f"  ⚠️ {err}")


def print_report(report: HallucinationReport) -> None:
    print("=" * 80)
    print(f"HALLUCINATION & BOUNDARY SCAN: {report.target_file}")
    if report.original_file:
        print(f"Comparing against original: {report.original_file}")
    print("=" * 80)
    _print_report_body(report)
    _print_report_errors(report)
    print("=" * 80)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit Python code for LLM hallucinations and API misuse")
    parser.add_argument("refactored", help="Refactored/target Python file")
    parser.add_argument("original", nargs="?", default=None, help="Optional original Python file for diff comparison")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    report = run_hallucination_check(args.refactored, args.original)
    print_report(report)
    return 1 if report.total_findings > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
