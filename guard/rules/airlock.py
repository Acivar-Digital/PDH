"""Airlock rule module: AST scanner for Ingress Airlock and Split-Brain Ingress violations.

Scans interface and engine modules for:
1. UNTRANSFORMED_INGRESS: Interface code passing untransformed objects/dicts directly to engine calculators.
2. RAW_DICT_INGRESS: Engine functions or callers accepting/passing raw dicts instead of canonical Pydantic models.
3. TELEGRAM_LEAK_IN_ENGINE: Engine modules importing or accepting Telegram types or interface modules.
4. SANDBOX_VIOLATION / READONLY_SRC_VIOLATION: Workspace boundary and read-only src/ modifications.
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from guard.rules.base import DiagnosticFinding

type AirlockFindingType = Literal[
    "UNTRANSFORMED_INGRESS",
    "RAW_DICT_INGRESS",
    "TELEGRAM_LEAK_IN_ENGINE",
    "SANDBOX_VIOLATION",
    "READONLY_SRC_VIOLATION",
]

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent.parent

DEFAULT_TARGETS: Final[list[str]] = [
    "api",
    "council",
    "core",
    "memory",
]

ENGINE_CALC_FUNCS: Final[frozenset[str]] = frozenset(
    {
        "run_pydantic_engine",
        "run_full_engine",
        "score_day",
        "score_range",
        "calculate_strength_profile",
        "calculate_interactions",
        "classify_ge_ju",
        "calculate_dm_strength_tier1",
        "classify_star_activation",
        "calculate_medicine",
        "calculate_compatibility",
        "evaluate_ten_gods",
        "generate_7day_chart",
        "generate_sparklines_summary",
    }
)

SAFE_TRANSFORMERS: Final[frozenset[str]] = frozenset(
    {
        "to_chart_profile",
        "to_user_profile",
        "transform_to_chart_profile",
        "ChartProfile",
        "UserProfile",
        "normalize_elements",
        "normalize_gender",
        "normalize_strength",
        "to_llm_response",
        "build_llm_request",
        "serialise_egress",
    }
)

FORBIDDEN_ENGINE_IMPORTS: Final[frozenset[str]] = frozenset(
    {
        "telegram",
        "telegram.ext",
    }
)

FORBIDDEN_TELEGRAM_TYPES: Final[frozenset[str]] = frozenset(
    {
        "Update",
        "User",
        "Message",
        "CallbackQuery",
        "CallbackContext",
        "InlineQuery",
        "Chat",
    }
)

SUSPICIOUS_INGRESS_ARG_NAMES: Final[frozenset[str]] = frozenset(
    {
        "raw_dict",
        "user_dict",
        "chart_dict",
        "raw_chart",
        "raw_profile",
        "raw_data",
        "user_data",
        "context_data",
        "payload_dict",
        "dict_payload",
        "data_dict",
    }
)

SANDBOX_WHY: Final[str] = (
    "'src/' is a permanent, read-only reference baseline. All active modifications "
    "must go into the workspace. Files outside the workspace violate sandbox isolation."
)

SANDBOX_HOW: Final[str] = (
    "1. Target files inside the workspace (e.g. api/, council/, core/, memory/)\n"
    "2. Never write or edit files inside 'src/'.\n"
    "3. Use scratch/ for temporary files."
)

INGRESS_WHY: Final[str] = (
    "Passing raw dicts or untransformed ingress payloads directly to calculation "
    "engine bypasses strict Pydantic schemas and risks unvalidated calculation inputs."
)

INGRESS_HOW: Final[str] = (
    "1. Define a strict Pydantic model with extra='forbid'.\n"
    "2. Use transformer functions (e.g. to_chart_profile) to transform ingress data into Pydantic models.\n"
    "3. Type engine parameters with concrete Pydantic schemas."
)

TELEGRAM_LEAK_WHY: Final[str] = "Engine modules must remain pure independent of interface or Telegram frameworks."

TELEGRAM_LEAK_HOW: Final[str] = (
    "1. Remove Telegram / interface imports from engine modules.\n"
    "2. Pass pure Pydantic domain models to engine functions.\n"
    "3. Transform Telegram types before invoking engine calculations."
)


class AirlockFinding(DiagnosticFinding):
    """Airlock and sandbox diagnostic finding model."""

    model_config = ConfigDict(extra="forbid")

    finding_type: AirlockFindingType


class AirlockScanSummary(BaseModel):
    """Scan summary container for airlock audit reports."""

    model_config = ConfigDict(extra="forbid")

    scanned_files: int = 0
    total_violations: int = 0
    violations_by_type: dict[str, int] = Field(default_factory=dict)
    violations: list[AirlockFinding] = Field(default_factory=list)


def is_engine_path(path_str: str) -> bool:
    normalized = path_str.replace("\\", "/")
    try:
        rel = Path(normalized).resolve().relative_to(PROJECT_ROOT.resolve())
        return len(rel.parts) > 1 and rel.parts[0] in ("council", "core")
    except ValueError:
        return "/council/" in normalized or "/core/" in normalized


def is_interface_path(path_str: str) -> bool:
    normalized = path_str.replace("\\", "/")
    try:
        rel = Path(normalized).resolve().relative_to(PROJECT_ROOT.resolve())
        return len(rel.parts) > 1 and rel.parts[0] in ("api", "interfaces")
    except ValueError:
        return "/api/" in normalized or "/interfaces/" in normalized


def is_transformer_path(path_str: str) -> bool:
    normalized = path_str.replace("\\", "/")
    return "transformer.py" in normalized


def is_outside_workspace(path: Path, workspace_root: Path | None = None) -> bool:
    root = workspace_root or PROJECT_ROOT
    try:
        path.resolve().relative_to(root.resolve())
        outside = False
    except ValueError:
        outside = True
    return outside


def is_readonly_src(path: Path, workspace_root: Path | None = None) -> bool:
    root = workspace_root or PROJECT_ROOT
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
        is_src = rel == "src" or rel.startswith("src/")
    except ValueError:
        is_src = False
    return is_src


def _make_sandbox_finding(
    path: Path | str,
    rule_id: AirlockFindingType,
    what: str,
) -> list[AirlockFinding]:
    return [
        AirlockFinding(
            file_path=str(path),
            line=1,
            rule_id=rule_id,
            symbol=str(path),
            what=what,
            why=SANDBOX_WHY,
            how=SANDBOX_HOW,
            code_snippet=str(path),
            finding_type=rule_id,
        )
    ]


def _check_rel_path_sandbox(rel: str, path: Path | str) -> list[AirlockFinding]:
    if rel == "src" or rel.startswith("src/"):
        return _make_sandbox_finding(
            path,
            "READONLY_SRC_VIOLATION",
            f"Attempted modification to read-only directory 'src/' or path outside workspace: {path}",
        )
    return []


def check_sandbox_boundary(
    path: Path | str,
    workspace_root: Path | None = None,
) -> list[AirlockFinding]:
    """Check if a path violates workspace sandbox or read-only src/ boundary."""
    root = (workspace_root or PROJECT_ROOT).resolve()
    target = Path(path).resolve()
    try:
        rel = target.relative_to(root).as_posix()
    except ValueError:
        return _make_sandbox_finding(
            path,
            "SANDBOX_VIOLATION",
            f"Attempted modification to read-only directory 'src/' or path outside workspace: {path}",
        )
    return _check_rel_path_sandbox(rel, path)


def _is_forbidden_import_str(mod_name: str) -> bool:
    if mod_name in FORBIDDEN_ENGINE_IMPORTS:
        return True
    if "interfaces" in mod_name.split("."):
        return True
    return mod_name.startswith(("telegram.", "api.", "api"))


def _check_import_alias(
    alias_name: str,
    lineno: int,
    rel_path: str,
    snippet: str,
) -> AirlockFinding | None:
    if not _is_forbidden_import_str(alias_name):
        return None
    return AirlockFinding(
        file_path=rel_path,
        line=lineno,
        rule_id="TELEGRAM_LEAK_IN_ENGINE",
        symbol=alias_name,
        what=f"Engine imports interface/telegram module '{alias_name}'",
        why=TELEGRAM_LEAK_WHY,
        how=TELEGRAM_LEAK_HOW,
        code_snippet=snippet,
        finding_type="TELEGRAM_LEAK_IN_ENGINE",
    )


def _check_import_node(node: ast.Import, rel_path: str) -> list[AirlockFinding]:
    findings: list[AirlockFinding] = []
    snippet = ast.unparse(node)
    for alias in node.names:
        finding = _check_import_alias(alias.name, node.lineno, rel_path, snippet)
        if finding is not None:
            findings.append(finding)
    return findings


def _check_import_from_node(node: ast.ImportFrom, rel_path: str) -> AirlockFinding | None:
    mod = node.module or ""
    if not _is_forbidden_import_str(mod):
        return None
    return AirlockFinding(
        file_path=rel_path,
        line=node.lineno,
        rule_id="TELEGRAM_LEAK_IN_ENGINE",
        symbol=mod,
        what=f"Engine imports from interface/telegram module '{mod}'",
        why=TELEGRAM_LEAK_WHY,
        how=TELEGRAM_LEAK_HOW,
        code_snippet=ast.unparse(node),
        finding_type="TELEGRAM_LEAK_IN_ENGINE",
    )


def _is_telegram_type_name(ann_str: str) -> bool:
    clean = ann_str.strip()
    if clean in FORBIDDEN_TELEGRAM_TYPES:
        return True
    return any(clean.startswith(f"telegram.{t}") for t in FORBIDDEN_TELEGRAM_TYPES)


def _is_dict_type_name(ann_str: str) -> bool:
    clean = ann_str.strip().lower()
    return clean.startswith(("dict[", "dict")) or "mapping[" in clean


def _check_telegram_param(
    arg: ast.arg,
    func_name: str,
    rel_path: str,
    ann_str: str,
    lineno: int,
) -> AirlockFinding | None:
    if not _is_telegram_type_name(ann_str):
        return None
    return AirlockFinding(
        file_path=rel_path,
        line=lineno,
        rule_id="TELEGRAM_LEAK_IN_ENGINE",
        symbol=f"{func_name}.{arg.arg}",
        what=f"Engine function '{func_name}' parameter '{arg.arg}' accepts Telegram type '{ann_str}'",
        why=TELEGRAM_LEAK_WHY,
        how=TELEGRAM_LEAK_HOW,
        code_snippet=f"{arg.arg}: {ann_str}",
        finding_type="TELEGRAM_LEAK_IN_ENGINE",
    )


def _check_dict_param(
    arg: ast.arg,
    func_name: str,
    rel_path: str,
    ann_str: str,
    lineno: int,
) -> AirlockFinding | None:
    if not (_is_dict_type_name(ann_str) and arg.arg in SUSPICIOUS_INGRESS_ARG_NAMES):
        return None
    return AirlockFinding(
        file_path=rel_path,
        line=lineno,
        rule_id="RAW_DICT_INGRESS",
        symbol=f"{func_name}.{arg.arg}",
        what=f"Engine function '{func_name}' parameter '{arg.arg}' accepts raw dict instead of Pydantic model",
        why=INGRESS_WHY,
        how=INGRESS_HOW,
        code_snippet=f"{arg.arg}: {ann_str}",
        finding_type="RAW_DICT_INGRESS",
    )


def _inspect_param(
    arg: ast.arg,
    func_name: str,
    rel_path: str,
    lineno: int,
) -> AirlockFinding | None:
    if not arg.annotation:
        return None
    ann_str = ast.unparse(arg.annotation)
    tg_finding = _check_telegram_param(arg, func_name, rel_path, ann_str, lineno)
    if tg_finding is not None:
        return tg_finding
    return _check_dict_param(arg, func_name, rel_path, ann_str, lineno)


def _get_call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def _is_safe_transformed_expr(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    callee = _get_call_name(node)
    return callee in SAFE_TRANSFORMERS


def _is_untransformed_ingress_var(node: ast.AST) -> bool:
    if _is_safe_transformed_expr(node):
        return False
    if isinstance(node, ast.Dict):
        return True
    if isinstance(node, ast.Name):
        return node.id in SUSPICIOUS_INGRESS_ARG_NAMES
    if isinstance(node, ast.Attribute):
        return node.attr in SUSPICIOUS_INGRESS_ARG_NAMES
    return False


def _check_calc_call(
    node: ast.Call,
    callee: str,
    caller: str,
    rel_path: str,
) -> AirlockFinding | None:
    if not node.args:
        return None
    first_arg = node.args[0]
    if isinstance(first_arg, ast.Dict):
        return AirlockFinding(
            file_path=rel_path,
            line=node.lineno,
            rule_id="RAW_DICT_INGRESS",
            symbol=f"{caller} -> {callee}",
            what=f"Passing raw dict literal directly to engine calculator '{callee}'",
            why=INGRESS_WHY,
            how=INGRESS_HOW,
            code_snippet=ast.unparse(node),
            finding_type="RAW_DICT_INGRESS",
        )
    if is_interface_path(rel_path) and _is_untransformed_ingress_var(first_arg):
        return AirlockFinding(
            file_path=rel_path,
            line=node.lineno,
            rule_id="UNTRANSFORMED_INGRESS",
            symbol=f"{caller} -> {callee}",
            what=f"Interface passes untransformed argument '{ast.unparse(first_arg)}' to engine calculator '{callee}'",
            why=INGRESS_WHY,
            how=INGRESS_HOW,
            code_snippet=ast.unparse(node),
            finding_type="UNTRANSFORMED_INGRESS",
        )
    return None


class AirlockASTVisitor(ast.NodeVisitor):
    def __init__(self, rel_path: str) -> None:
        self.rel_path = rel_path
        self.current_function: str = "<module>"
        self.violations: list[AirlockFinding] = []

    def visit_Import(self, node: ast.Import) -> None:
        if is_engine_path(self.rel_path):
            self.violations.extend(_check_import_node(node, self.rel_path))
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if is_engine_path(self.rel_path):
            v = _check_import_from_node(node, self.rel_path)
            if v is not None:
                self.violations.append(v)
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._inspect_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._inspect_function(node)

    def _inspect_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        prev_func = self.current_function
        self.current_function = node.name
        if is_engine_path(self.rel_path) and not is_transformer_path(self.rel_path):
            self._inspect_function_params(node)
        self.generic_visit(node)
        self.current_function = prev_func

    def _inspect_function_params(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        all_args = node.args.args + node.args.kwonlyargs
        for arg in all_args:
            v = _inspect_param(arg, node.name, self.rel_path, node.lineno)
            if v is not None:
                self.violations.append(v)

    def visit_Call(self, node: ast.Call) -> None:
        callee = _get_call_name(node)
        if callee in ENGINE_CALC_FUNCS:
            v = _check_calc_call(node, callee, self.current_function, self.rel_path)
            if v is not None:
                self.violations.append(v)
        self.generic_visit(node)


def scan_source(source_text: str, rel_path: str) -> list[AirlockFinding]:
    try:
        tree = ast.parse(source_text, filename=rel_path)
    except SyntaxError:
        tree = None
    if tree is None:
        return []
    visitor = AirlockASTVisitor(rel_path)
    visitor.visit(tree)
    visitor.violations.sort(key=lambda f: f.line)
    return visitor.violations


def _is_valid_py_file(path: Path) -> bool:
    return "__pycache__" not in path.parts and ".venv" not in path.parts and path.suffix == ".py"


def _read_source_safe(filepath: Path) -> tuple[str | None, str | None]:
    if not filepath.is_file():
        return None, f"File not found: {filepath}"
    try:
        content = filepath.read_text(encoding="utf-8")
        err = None
    except (OSError, UnicodeDecodeError) as exc:
        content = None
        err = f"Read error: {exc}"
    return content, err


def _scan_file_airlock(file_path: Path) -> list[AirlockFinding]:
    src, err = _read_source_safe(file_path)
    if err is not None or src is None:
        return []
    return scan_source(src, str(file_path))


def _scan_dir_airlock(dir_path: Path) -> list[AirlockFinding]:
    findings: list[AirlockFinding] = []
    for py_file in sorted(dir_path.rglob("*.py")):
        if _is_valid_py_file(py_file):
            findings.extend(_scan_file_airlock(py_file))
    return findings


def _scan_target_findings(target: Path) -> list[AirlockFinding]:
    if target.is_file():
        return _scan_file_airlock(target)
    return _scan_dir_airlock(target)


def check_airlock(filepath: str | Path, source: str | None = None) -> list[str]:
    """Scan a file or directory for Airlock violations. Returns formatted diagnostic strings."""
    if source is not None:
        findings = scan_source(source, str(filepath))
        return [f.format_diagnostic() for f in findings]
    target = Path(filepath)
    findings = _scan_target_findings(target)
    return [f.format_diagnostic() for f in findings]


def _collect_dir_py_files(target: Path) -> list[Path]:
    return [p for p in sorted(target.rglob("*.py")) if _is_valid_py_file(p)]


def _collect_py_files(target: Path) -> list[Path]:
    if not target.exists():
        return []
    if target.is_file():
        return [target] if target.suffix == ".py" else []
    return _collect_dir_py_files(target)


def _tally_violations(violations: list[AirlockFinding]) -> dict[str, int]:
    tally: dict[str, int] = {}
    for v in violations:
        tally[v.finding_type] = tally.get(v.finding_type, 0) + 1
    return tally


def scan_airlock_paths(paths: list[str | Path]) -> AirlockScanSummary:
    """Scan multiple paths and return a consolidated summary."""
    all_files: list[Path] = []
    for p in paths:
        all_files.extend(_collect_py_files(Path(p)))

    unique_files = sorted(set(all_files))
    all_violations: list[AirlockFinding] = []

    for py_file in unique_files:
        all_violations.extend(_scan_target_findings(py_file))

    return AirlockScanSummary(
        scanned_files=len(unique_files),
        total_violations=len(all_violations),
        violations_by_type=_tally_violations(all_violations),
        violations=all_violations,
    )


def print_report(summary: AirlockScanSummary) -> None:
    print("=" * 80)
    print("AIRLOCK SCANNER REPORT: INGRESS & SPLIT-BRAIN VIOLATIONS")
    print("=" * 80)
    if summary.total_violations == 0:
        print("✓ No Ingress Airlock violations found across scanned files.")
        return

    for v in summary.violations:
        print(f"\n{v.format_diagnostic()}")

    print("\n" + "-" * 80)
    print(f"Total Files Scanned    : {summary.scanned_files}")
    print(f"Total Violations Found : {summary.total_violations}")
    for ftype, count in sorted(summary.violations_by_type.items()):
        print(f"  - {ftype:<24}: {count}")
    print("=" * 80)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan for Ingress Airlock and Split-Brain Ingress violations")
    parser.add_argument("paths", nargs="*", default=DEFAULT_TARGETS, help="Files or directories to scan")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    summary = scan_airlock_paths(args.paths)
    print_report(summary)
    return 1 if summary.total_violations > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
