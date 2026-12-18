"""AST Scanner: Enforce 100% Pydantic compliance across all classes."""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

from guard.rules.base import DiagnosticFinding

type PydanticFinding = DiagnosticFinding

RULE_ID: Final[str] = "PYDANTIC_COMPLIANCE"

PYDANTIC_WHY: Final[str] = (
    "All domain objects and data structures must inherit from Pydantic models "
    "to guarantee strict schema validation, type safety, and serialization. "
    "Unvalidated plain Python classes are banned in active code."
)

PYDANTIC_BASES: Final[frozenset[str]] = frozenset(
    {
        "BaseModel",
        "RootModel",
        "GenericModel",
        "BaseSettings",
    }
)

ALLOWED_NON_PYDANTIC_BASES: Final[frozenset[str]] = frozenset(
    {
        # Standard builtins / types
        "Exception",
        "BaseException",
        "ValueError",
        "TypeError",
        "KeyError",
        "RuntimeError",
        "Enum",
        "IntEnum",
        "StrEnum",
        "dict",
        "str",
        "int",
        "float",
        "list",
        "set",
        # SQLAlchemy ORM
        "Base",
        "DeclarativeBase",
        # Abstract Base Classes & typing
        "ABC",
        "Protocol",
        # Testing frameworks
        "TestCase",
        "IsolatedAsyncioTestCase",
        # OpenTelemetry
        "SpanProcessor",
        # AST visitors
        "NodeVisitor",
        "NodeTransformer",
        "ast.NodeVisitor",
        "ast.NodeTransformer",
    }
)

PYDANTIC_SUBCLASSES: Final[frozenset[str]] = frozenset(
    {
        "IERResult",
        "CheckResult",
        "DiagnosticFinding",
    }
)

CORE_SERVICE_ALLOWLIST: Final[frozenset[str]] = frozenset(
    {
        "src2/core/memory/memory_manager.py:MemoryManager",
        "src2/core/memory/mem0_store.py:Mem0Store",
        "src2/core/memory/mem0_store.py:InHouseBGEM3Embedder",
        "src2/core/memory/mem0_store.py:InHouseMem0LLM",
        "src2/core/platforms/channel.py:ChannelAdapter",
        "src2/core/platforms/telegram.py:TelegramAdapter",
        "src2/core/models/factory.py:ModelFactory",
        "src2/core/telemetry/training_spans.py:TrainingDataSpanProcessor",
        "src2/interfaces/telegram/gatekeeper.py:Gatekeeper",
        "src2/interfaces/telegram/gatekeeper.py:InputEvaluator",
        "src2/interfaces/telegram/text_manager.py:TextManager",
        "src2/interfaces/telegram/conductor.py:_StakeholderInfo",
        "src2/interfaces/telegram/conductor.py:ConductorDeps",
        "src2/interfaces/telegram/conductor.py:SafeDict",
        "src2/interfaces/telegram/conductor.py:ChronomancerReply",
        "tools/web_search.py:WebOrchestrator",
    }
)


class NonPydanticClass(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    line: int
    bases: list[str] = Field(default_factory=list)
    decorators: list[str] = Field(default_factory=list)


class PydanticComplianceResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    file_path: str
    success: bool
    total_classes: int
    non_pydantic_classes: list[NonPydanticClass] = Field(default_factory=list)
    findings: list[DiagnosticFinding] = Field(default_factory=list)
    message: str


class PydanticScanSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scanned_files: int = 0
    compliant_files: int = 0
    non_compliant_files: int = 0
    total_violations: int = 0
    results: list[PydanticComplianceResult] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


def _format_what(cls_name: str) -> str:
    return (
        f"Class '{cls_name}' does not inherit from a recognized Pydantic base "
        "(BaseModel, BaseSettings) or exempt in-code base (Enum, Exception, ABC, Protocol, etc.)"
    )


def _format_how(cls_name: str) -> str:
    return (
        '1. Inherit from BaseModel and add model_config = ConfigDict(extra="forbid")\n'
        f"2. If representing fixed constants, inherit from Enum (class {cls_name}(str, Enum))\n"
        "3. If an abstract interface, inherit from abc.ABC."
    )


def _get_code_snippet(node: ast.ClassDef, source_lines: list[str] | None = None) -> str:
    if not source_lines:
        return f"class {node.name}:"
    idx = node.lineno - 1
    if 0 <= idx < len(source_lines):
        return source_lines[idx].strip()
    return f"class {node.name}:"


def _create_finding(
    node: ast.ClassDef,
    file_path: str,
    source_lines: list[str] | None = None,
) -> DiagnosticFinding:
    snippet = _get_code_snippet(node, source_lines)
    return DiagnosticFinding(
        file_path=file_path,
        line=node.lineno,
        rule_id=RULE_ID,
        symbol=node.name,
        what=_format_what(node.name),
        why=PYDANTIC_WHY,
        how=_format_how(node.name),
        code_snippet=snippet,
    )


def _get_base_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        return _get_base_name(node.value)
    return ""


def _build_attr_string(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_build_attr_string(node.value)}.{node.attr}"
    return ""


def _extract_dec_name(dec: ast.expr) -> str:
    actual_dec = dec.func if isinstance(dec, ast.Call) else dec
    if isinstance(actual_dec, ast.Name):
        return actual_dec.id
    if isinstance(actual_dec, ast.Attribute):
        return _build_attr_string(actual_dec)
    return ""


def _get_decorator_names(decorators: list[ast.expr]) -> list[str]:
    names = [_extract_dec_name(d) for d in decorators]
    return [n for n in names if n]


def _is_pydantic_dataclass(decorator_names: list[str], aliases: dict[str, str] | None = None) -> bool:
    for d in decorator_names:
        if d in {"pydantic.dataclass", "pydantic.dataclasses.dataclass"}:
            return True
        if aliases and aliases.get(d) in {"pydantic.dataclass", "pydantic.dataclasses.dataclass"}:
            return True
    return False


def _record_import_aliases(node: ast.Import, aliases: dict[str, str]) -> None:
    for name in node.names:
        aliases[name.asname or name.name] = name.name


def _record_import_from_aliases(node: ast.ImportFrom, aliases: dict[str, str]) -> None:
    mod = node.module or ""
    for name in node.names:
        full = f"{mod}.{name.name}"
        aliases[name.asname or name.name] = full


def _collect_import_aliases(tree: ast.AST) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            _record_import_aliases(node, aliases)
        elif isinstance(node, ast.ImportFrom):
            _record_import_from_aliases(node, aliases)
    return aliases


def _resolve_base_name(b_name: str, aliases: dict[str, str]) -> str:
    if b_name in aliases:
        return aliases[b_name].split(".")[-1]
    return b_name


def _has_matching_bases(resolved_bases: list[str], known_bases: set[str]) -> bool:
    all_allowed = known_bases | ALLOWED_NON_PYDANTIC_BASES
    return bool(set(resolved_bases) & all_allowed)


def _is_allowed_service(rel_path: str, class_name: str) -> bool:
    if not rel_path:
        return False
    return f"{rel_path}:{class_name}" in CORE_SERVICE_ALLOWLIST


def _is_compliant_class(
    resolved_bases: list[str],
    known_bases: set[str],
    decorators: list[str],
    aliases: dict[str, str],
) -> bool:
    if _has_matching_bases(resolved_bases, known_bases):
        return True
    return _is_pydantic_dataclass(decorators, aliases)


def _is_pytest_test_class(node: ast.ClassDef) -> bool:
    """Detect pytest test classes by naming convention: class TestFoo with no bases."""
    return node.name.startswith("Test") and not node.bases


def _class_bases_compliant(
    node: ast.ClassDef,
    known_bases: set[str],
    aliases: dict[str, str],
) -> bool:
    """Check if class bases/decorators match known Pydantic or exempt bases."""
    base_names = [_get_base_name(b) for b in node.bases]
    resolved_bases = [_resolve_base_name(b, aliases) for b in base_names]
    decorator_names = _get_decorator_names(node.decorator_list)
    return _is_compliant_class(resolved_bases, known_bases, decorator_names, aliases)


def _is_exempt_class(
    node: ast.ClassDef,
    known_bases: set[str],
    aliases: dict[str, str],
    rel_path: str,
) -> bool:
    """Return True if the class is exempt from Pydantic compliance checks."""
    if _is_pytest_test_class(node) or _is_allowed_service(rel_path, node.name):
        known_bases.add(node.name)
        return True
    if _class_bases_compliant(node, known_bases, aliases):
        known_bases.add(node.name)
        return True
    return False


def _inspect_class(
    node: ast.ClassDef,
    known_bases: set[str],
    aliases: dict[str, str],
    rel_path: str,
    file_path: str,
    source_lines: list[str] | None = None,
) -> DiagnosticFinding | None:
    if _is_exempt_class(node, known_bases, aliases, rel_path):
        return None
    return _create_finding(node, file_path, source_lines)


def _scan_classes(
    classes: list[ast.ClassDef],
    known_bases: set[str],
    aliases: dict[str, str],
    rel_path: str,
    file_path: str,
    source_lines: list[str] | None = None,
) -> list[DiagnosticFinding]:
    findings: list[DiagnosticFinding] = []
    for node in classes:
        np_finding = _inspect_class(node, known_bases, aliases, rel_path, file_path, source_lines)
        if np_finding is not None:
            findings.append(np_finding)
    return findings


def _resolve_relative(p: Path) -> str:
    try:
        cwd = Path.cwd().resolve()
        resolved = p.resolve()
        if resolved.is_relative_to(cwd):
            return resolved.relative_to(cwd).as_posix()
    except (ValueError, RuntimeError):
        pass
    return p.as_posix()


def _normalize_rel_path(file_path: str) -> str:
    p = Path(file_path)
    if not p.is_absolute():
        return p.as_posix()
    return _resolve_relative(p)


def scan_source(source_text: str, file_path: str) -> list[DiagnosticFinding]:
    try:
        tree = ast.parse(source_text, filename=file_path)
    except SyntaxError:
        tree = None
    if tree is None:
        return []

    known_bases: set[str] = set(PYDANTIC_BASES) | set(PYDANTIC_SUBCLASSES)
    aliases = _collect_import_aliases(tree)
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    classes.sort(key=lambda n: n.lineno)
    rel_path = _normalize_rel_path(file_path)
    source_lines = source_text.splitlines()
    return _scan_classes(classes, known_bases, aliases, rel_path, file_path, source_lines)


def _read_file_safe(path: Path) -> tuple[str | None, str | None]:
    if not path.is_file():
        return None, f"File not found: {path}"
    try:
        content = path.read_text(encoding="utf-8")
        err = None
    except (OSError, UnicodeDecodeError) as exc:
        content = None
        err = f"Read error: {exc}"
    return content, err


def _format_diagnostics(findings: list[DiagnosticFinding]) -> list[str]:
    return [f.format_diagnostic() for f in findings]


def _scan_pydantic_dir(dir_path: Path) -> list[str]:
    summary = scan_pydantic_compliance([dir_path])
    all_diags: list[str] = []
    for r in summary.results:
        all_diags.extend(_format_diagnostics(r.findings))
    return all_diags


def _scan_pydantic_file(p: Path, path_str: str) -> list[str]:
    content, err = _read_file_safe(p)
    if content is None:
        return [err or f"Error reading {p}"]
    return _format_diagnostics(scan_source(content, path_str))


def check_pydantic_compliance(filepath: str | Path, source: str | None = None) -> list[str]:
    """Check a single file or directory for 100% Pydantic compliance and return formatted diagnostics."""
    path_str = str(filepath)
    if source is not None:
        return _format_diagnostics(scan_source(source, path_str))
    p = Path(filepath)
    if p.is_dir():
        return _scan_pydantic_dir(p)
    return _scan_pydantic_file(p, path_str)


def _count_classes(tree: ast.AST) -> int:
    return sum(1 for n in ast.walk(tree) if isinstance(n, ast.ClassDef))


def _parse_classes_count(source: str, file_path: str) -> int:
    try:
        tree = ast.parse(source, filename=file_path)
    except SyntaxError:
        tree = None
    if tree is None:
        return 0
    return _count_classes(tree)


def _build_pydantic_result(
    file_path: str,
    findings: list[DiagnosticFinding],
    total_classes: int,
) -> PydanticComplianceResult:
    ok = len(findings) == 0
    msg = "100% Pydantic compliant." if ok else f"{len(findings)} non-Pydantic class(es) found."
    return PydanticComplianceResult(
        file_path=file_path,
        success=ok,
        total_classes=total_classes,
        non_pydantic_classes=[NonPydanticClass(name=f.symbol, line=f.line) for f in findings],
        findings=findings,
        message=msg,
    )


def check_file_pydantic(file_path: Path | str) -> PydanticComplianceResult:
    path = Path(file_path)
    content, err = _read_file_safe(path)
    if content is None:
        return PydanticComplianceResult(
            file_path=str(path),
            success=False,
            total_classes=0,
            non_pydantic_classes=[],
            findings=[],
            message=err or "Unknown error",
        )
    findings = scan_source(content, str(path))
    total_classes = _parse_classes_count(content, str(path))
    return _build_pydantic_result(str(path), findings, total_classes)


def _collect_dir_files(target: Path) -> list[Path]:
    return [p for p in sorted(target.rglob("*.py")) if "__pycache__" not in p.parts and ".venv" not in p.parts]


def _collect_py_files(target: Path) -> list[Path]:
    if not target.exists():
        return []
    if target.is_file():
        return [target] if target.suffix == ".py" else []
    return _collect_dir_files(target)


def _scan_files_list(unique_files: list[Path]) -> tuple[list[PydanticComplianceResult], int, int, int]:
    results: list[PydanticComplianceResult] = []
    compliant_count = 0
    non_compliant_count = 0
    total_violations = 0

    for py_file in unique_files:
        res = check_file_pydantic(py_file)
        results.append(res)
        if res.success:
            compliant_count += 1
        else:
            non_compliant_count += 1
            total_violations += len(res.findings)

    return results, compliant_count, non_compliant_count, total_violations


def scan_pydantic_compliance(paths: list[str | Path]) -> PydanticScanSummary:
    all_files: list[Path] = []
    errors: list[str] = []
    for p in paths:
        target = Path(p)
        if not target.exists():
            errors.append(f"Target path does not exist: {p}")
            continue
        all_files.extend(_collect_py_files(target))

    unique_files = sorted(set(all_files))
    results, comp, non_comp, total_v = _scan_files_list(unique_files)

    return PydanticScanSummary(
        scanned_files=len(unique_files),
        compliant_files=comp,
        non_compliant_files=non_comp,
        total_violations=total_v,
        results=results,
        errors=errors,
    )


def _print_finding(finding: DiagnosticFinding) -> None:
    print(finding.format_diagnostic())
    print()


def _print_result_violations(res: PydanticComplianceResult) -> None:
    if res.success:
        return
    print(f"\n🚨 {res.file_path} ({len(res.findings)} violations):\n")
    for f in res.findings:
        _print_finding(f)


def _print_report_body(results: list[PydanticComplianceResult]) -> None:
    for res in results:
        _print_result_violations(res)


def _print_report_summary(summary: PydanticScanSummary) -> None:
    print("\n" + "-" * 80)
    print(f"Total Files Analyzed : {summary.scanned_files}")
    print(f"100% Pydantic Files  : {summary.compliant_files}")
    print(f"Non-Pydantic Files   : {summary.non_compliant_files}")
    print(f"Total Non-Pydantic Cls: {summary.total_violations}")
    if summary.errors:
        print("\nErrors:")
        for err in summary.errors:
            print(f"  ⚠️ {err}")


def print_report(summary: PydanticScanSummary) -> None:
    print("=" * 80)
    print("PYDANTIC COMPLIANCE REPORT (100% PYDANTIC GATE)")
    print("=" * 80)

    if summary.non_compliant_files == 0:
        print("✓ All scanned Python files are 100% Pydantic compliant!")
    else:
        _print_report_body(summary.results)

    _print_report_summary(summary)
    print("=" * 80)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan Python files for 100% Pydantic compliance")
    parser.add_argument("paths", nargs="*", default=["src2/"], help="Files or directories to scan (default: src2/)")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    summary = scan_pydantic_compliance(args.paths)
    print_report(summary)
    return 1 if summary.non_compliant_files > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
