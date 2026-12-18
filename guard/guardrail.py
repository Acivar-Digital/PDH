"""guardrail.py — Post-edit checkpoint → sanitize → lint → verify pipeline orchestrator.

Modular pipeline orchestrator enforcing workspace boundary, AST rules,
Kill-Tries (CC <= 5, depth <= 3), Ruff, Pyright, duplicates, Pydantic,
deadly defaults, and airlock boundaries.
"""

from __future__ import annotations

import difflib
import json
import logging
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict

from guard.rules.airlock import check_airlock
from guard.rules.any_types import check_any_types
from guard.rules.async_blocking import check_async_blocking
from guard.rules.bad_style import check_bad_style
from guard.rules.banned_fallbacks import check_banned_fallbacks
from guard.rules.banned_imports import check_banned_imports
from guard.rules.base import DiagnosticFinding
from guard.rules.cc_nested import check_cc_nested
from guard.rules.contracts import check_contracts
from guard.rules.deadly_defaults import check_deadly_defaults
from guard.rules.duplicates import detect_duplicate_definitions
from guard.rules.frozen_boundaries import check_frozen_boundaries
from guard.rules.no_type_ignore import check_no_type_ignore
from guard.rules.pydantic_compliance import check_pydantic_compliance
from guard.rules.strict_schema import check_strict_schema
from guard.wrappers.pyright import run_pyright
from guard.wrappers.radon import check_complexity
from guard.wrappers.ruff import run_ruff_autofix, run_ruff_check
from guard.wrappers.sanitizer import sanitize_file

logger = logging.getLogger("guardrail")

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent
CHECKPOINT_DIR: Final[Path] = PROJECT_ROOT / ".checkpoints"
MAX_CC_LIMIT: Final[int] = 5
MAX_DEPTH_LIMIT: Final[int] = 3


class CheckResult(BaseModel):
    """Result of a guardrail validation stage or overall run."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    success: bool
    stage: str = ""
    message: str = ""


def checkpoint(file_path: str | Path) -> str | None:
    """Create a timestamped pre-edit backup of the target file in .checkpoints/."""
    path = Path(file_path).resolve()
    if not path.is_file():
        return None
    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S_%f")
    dst = CHECKPOINT_DIR / f"{path.parent.name}_{path.stem}_{ts}{path.suffix}.bak"
    shutil.copy2(str(path), str(dst))
    return str(dst)


def _latest_checkpoint(path: Path) -> Path | None:
    if not CHECKPOINT_DIR.exists():
        return None
    prefix = f"{path.parent.name}_{path.stem}"
    backups = sorted(CHECKPOINT_DIR.glob(f"{prefix}_[0-9]*{path.suffix}.bak"), reverse=True)
    return backups[0] if backups else None


def diff_against_checkpoint(file_path: str | Path) -> str:
    """Compute unified diff between current file and its latest checkpoint backup."""
    path = Path(file_path).resolve()
    if not path.is_file():
        return f"Error: File not found: {path}"
    latest = _latest_checkpoint(path)
    if latest is None:
        return "Error: No checkpoint found"
    old = latest.read_text(encoding="utf-8").splitlines(keepends=True)
    new = path.read_text(encoding="utf-8").splitlines(keepends=True)
    diff = list(difflib.unified_diff(old, new, fromfile=f"checkpoint/{latest.name}", tofile=f"current/{path.name}"))
    return "".join(diff).strip() or "No changes detected."


def _is_outside_workspace(path: Path) -> bool:
    infra_root = PROJECT_ROOT.parent / "infra"
    return not (path.is_relative_to(PROJECT_ROOT) or path.is_relative_to(infra_root))


def _is_readonly_src(path: Path) -> bool:
    if not path.is_relative_to(PROJECT_ROOT):
        return False
    rel = path.relative_to(PROJECT_ROOT).as_posix()
    return rel == "src" or rel.startswith("src/")


def _check_sandbox(path: Path) -> CheckResult | None:
    if _is_outside_workspace(path):
        return CheckResult(success=False, stage="sandbox", message=f"SECURITY VIOLATION: '{path}' outside workspace.")
    if _is_readonly_src(path):
        return CheckResult(success=False, stage="sandbox", message="SECURITY VIOLATION: src/ is read-only.")
    return None


def _format_findings(header: str, items: list[str]) -> str:
    return f"[{header} VIOLATIONS]:\n" + "\n".join(items)


def _format_tripartite_finding(f: object) -> str:
    if isinstance(f, DiagnosticFinding):
        return f.format_diagnostic()
    what = str(getattr(f, "what", ""))
    why = str(getattr(f, "why", ""))
    how = str(getattr(f, "how", ""))
    file_path = str(getattr(f, "file_path", ""))
    line = int(getattr(f, "line", 1))
    rule_id = str(getattr(f, "rule_id", "VIOLATION"))
    symbol = str(getattr(f, "symbol", ""))
    code_snippet = getattr(f, "code_snippet", None)
    finding = DiagnosticFinding(
        file_path=file_path,
        line=line,
        rule_id=rule_id,
        symbol=symbol,
        what=what,
        why=why,
        how=how,
        code_snippet=code_snippet if isinstance(code_snippet, str) else None,
    )
    return finding.format_diagnostic()


def _format_legacy_finding(f: object) -> str:
    line = getattr(f, "line", 0)
    ftype = getattr(f, "finding_type", "VIOLATION")
    msg = getattr(f, "message", "")
    return f"  Line {line}: [{ftype}] {msg}"


def _is_diagnostic_finding(f: object) -> bool:
    if isinstance(f, DiagnosticFinding):
        return True
    return hasattr(f, "what") and hasattr(f, "why") and hasattr(f, "how")


def _format_rule_item(f: object) -> str:
    if isinstance(f, str):
        return f"  {f}"
    if _is_diagnostic_finding(f):
        return _format_tripartite_finding(f)
    return _format_legacy_finding(f)


def _format_rule_findings(findings: Sequence[object]) -> list[str]:
    return [_format_rule_item(f) for f in findings]


def _run_rule_check(
    path: Path,
    rule_fn: Callable[[Path], Sequence[object]],
    stage: str,
    header: str,
) -> CheckResult | None:
    findings = rule_fn(path)
    if not findings:
        return None
    return CheckResult(success=False, stage=stage, message=_format_findings(header, _format_rule_findings(findings)))


def _check_kt_and_cc(path: Path) -> CheckResult | None:
    findings = check_cc_nested(path, max_cc=MAX_CC_LIMIT, max_depth=MAX_DEPTH_LIMIT)
    if not findings:
        return None
    lines = _format_rule_findings(findings)
    return CheckResult(success=False, stage="kill-tries", message=_format_findings("KILL-TRIES / CC", lines))


def _check_pydantic(path: Path) -> CheckResult | None:
    findings = check_pydantic_compliance(path)
    if not findings:
        return None
    return CheckResult(
        success=False,
        stage="pydantic",
        message=_format_findings("PYDANTIC COMPLIANCE", _format_rule_findings(findings)),
    )


def _check_lint_and_type(path: Path) -> CheckResult | None:
    lint_res = run_ruff_check(path)
    if not lint_res.success:
        return CheckResult(success=False, stage="lint", message=lint_res.message)
    type_res = run_pyright(path)
    if not type_res.success:
        return CheckResult(success=False, stage="typecheck", message=type_res.message)
    return None


def _check_extra_gates(path: Path) -> CheckResult | None:
    return _check_kt_and_cc(path) or _check_lint_and_type(path) or _check_pydantic(path)


def _run_py_checks(path: Path) -> CheckResult | None:
    san_res = sanitize_file(path)
    if not san_res.success:
        return CheckResult(success=False, stage="sanitize", message=san_res.message)
    run_ruff_autofix(path)

    ast_rules: list[tuple[Callable[[Path], Sequence[object]], str, str]] = [
        (check_bad_style, "ast-style", "STYLE / SLOP"),
        (check_async_blocking, "async-blocking", "ASYNC BLOCKING"),
        (check_banned_imports, "banned-imports", "BANNED IMPORTS"),
        (detect_duplicate_definitions, "duplicates", "DUPLICATES"),
        (check_deadly_defaults, "deadly-defaults", "DEADLY DEFAULTS"),
        (check_airlock, "airlock", "AIRLOCK"),
        (check_contracts, "contracts", "CONTRACTS"),
        (check_strict_schema, "strict-schema", "STRICT SCHEMA"),
        (check_banned_fallbacks, "banned-fallbacks", "BANNED FALLBACKS"),
        (check_no_type_ignore, "no-type-ignore", "TYPE IGNORES"),
        (check_frozen_boundaries, "frozen-boundaries", "FROZEN BOUNDARIES"),
        (check_any_types, "any-types", "ANY TYPES"),
    ]
    for fn, stage, hdr in ast_rules:
        err = _run_rule_check(path, fn, stage, hdr)
        if err is not None:
            return err
    return _check_extra_gates(path)


def validate(file_path: str | Path) -> CheckResult:
    """Execute complete 11-step verification pipeline against target file."""
    path = Path(file_path).resolve()
    if not path.is_file():
        return CheckResult(success=False, stage="validate", message=f"File not found: {path}")

    sandbox_err = _check_sandbox(path)
    if sandbox_err is not None:
        return sandbox_err

    if path.suffix == ".py":
        py_err = _run_py_checks(path)
        if py_err is not None:
            return py_err

    return CheckResult(success=True, stage="complete", message=f"✓ Guardrail passed for {path.name}.")


def _format_ruff_item(d: dict[str, object]) -> str:
    loc = d.get("location")
    row = loc.get("row", "?") if isinstance(loc, dict) else "?"
    return f"  • Line {row}: [{d.get('code', '')}] {d.get('message', '')}"


def _extract_ruff_items(data: list[object]) -> list[str]:
    return [_format_ruff_item(d) for d in data if isinstance(d, dict)]


def _get_ruff_suggestions(path: Path) -> list[str]:
    cmd = ["ruff", "check", "--select", "SIM,RET", "--output-format", "json", str(path)]
    if shutil.which("uv") is not None:
        cmd = ["uv", "run", "-q", *cmd]
    items: list[str] = []
    try:
        proc = subprocess.run(cmd, capture_output=True, cwd=str(PROJECT_ROOT), text=True, timeout=10, check=False)
        data = json.loads(proc.stdout.strip())
        if isinstance(data, list):
            items = _extract_ruff_items(data)
    except (subprocess.SubprocessError, OSError, json.JSONDecodeError) as exc:
        logger.debug("Failed to get ruff suggestions: %s", exc)
    return items


def _cmd_suggest(file_path: str) -> int:
    path = Path(file_path).resolve()
    if not path.is_file() or path.suffix != ".py":
        print(f"Error: {file_path} is not a valid Python file.")
        return 1
    print(f"\n🔍 Structural Analysis for {path.name}:")
    kt_err = _check_kt_and_cc(path)
    print(
        kt_err.message if kt_err else f"✅ Complexity & Nesting OK (CC <= {MAX_CC_LIMIT}, depth <= {MAX_DEPTH_LIMIT})."
    )
    suggestions = _get_ruff_suggestions(path)
    if not suggestions:
        print("✅ No automated flake8-simplify / flake8-return simplifications found.")
        return 0
    print("\n💡 Flattener Suggestions (flake8-simplify & flake8-return):\n" + "\n".join(suggestions))
    print("\n👉 Action: Surgically refactor the lines above. Do NOT use automated bulk-fixers.")
    return 0


def _cmd_check_scan(arg: str, fn: Callable[[Path], Sequence[object]], header: str) -> int:
    findings = fn(Path(arg).resolve())
    if not findings:
        print(f"✓ {header} scan clean.")
        return 0
    print(_format_findings(header, _format_rule_findings(findings)))
    return 1


def _cmd_wrapper_run(arg: str, fn: Callable[[str | Path], object]) -> int:
    res = fn(arg)
    print(getattr(res, "message", str(res)))
    return 0 if getattr(res, "success", False) else 1


def _cmd_checkpoint_action(arg: str) -> int:
    bak = checkpoint(arg)
    print(f"Checkpoint created: {bak}" if bak else f"Failed to checkpoint: {arg}")
    return 0 if bak else 1


def _cmd_kill_tries_action(arg: str) -> int:
    kt_res = _check_kt_and_cc(Path(arg).resolve())
    if kt_res is None:
        print(f"✓ Kill-Tries passed (CC <= {MAX_CC_LIMIT}, depth <= {MAX_DEPTH_LIMIT}).")
        return 0
    print(kt_res.message)
    return 1


def _cmd_full_action(arg: str) -> int:
    checkpoint(arg)
    return _cmd_wrapper_run(arg, validate)


_SUBCOMMAND_HANDLERS: Final[dict[str, Callable[[str], int]]] = {
    "validate": lambda a: _cmd_wrapper_run(a, validate),
    "val": lambda a: _cmd_wrapper_run(a, validate),
    "checkpoint": _cmd_checkpoint_action,
    "diff": lambda a: 0 if print(diff_against_checkpoint(a)) is None else 0,
    "suggest": _cmd_suggest,
    "sanitize": lambda a: _cmd_wrapper_run(a, sanitize_file),
    "cc-check": lambda a: _cmd_wrapper_run(a, lambda p: check_complexity(p, max_cc=MAX_CC_LIMIT)),
    "pydantic": lambda a: _cmd_check_scan(a, check_pydantic_compliance, "PYDANTIC COMPLIANCE"),
    "pydantic-check": lambda a: _cmd_check_scan(a, check_pydantic_compliance, "PYDANTIC COMPLIANCE"),
    "kill-tries": _cmd_kill_tries_action,
    "async-blocking": lambda a: _cmd_check_scan(a, check_async_blocking, "ASYNC BLOCKING"),
    "deadly-defaults": lambda a: _cmd_check_scan(a, check_deadly_defaults, "DEADLY DEFAULTS"),
    "deadly-check": lambda a: _cmd_check_scan(a, check_deadly_defaults, "DEADLY DEFAULTS"),
    "airlock": lambda a: _cmd_check_scan(a, check_airlock, "AIRLOCK"),
    "contracts": lambda a: _cmd_check_scan(a, check_contracts, "CONTRACTS"),
    "strict-schema": lambda a: _cmd_check_scan(a, check_strict_schema, "STRICT SCHEMA"),
    "fallbacks": lambda a: _cmd_check_scan(a, check_banned_fallbacks, "BANNED FALLBACKS"),
    "type-ignores": lambda a: _cmd_check_scan(a, check_no_type_ignore, "TYPE IGNORES"),
    "no-type-ignore": lambda a: _cmd_check_scan(a, check_no_type_ignore, "TYPE IGNORES"),
    "frozen-boundaries": lambda a: _cmd_check_scan(a, check_frozen_boundaries, "FROZEN BOUNDARIES"),
    "frozen": lambda a: _cmd_check_scan(a, check_frozen_boundaries, "FROZEN BOUNDARIES"),
    "any-types": lambda a: _cmd_check_scan(a, check_any_types, "ANY TYPES"),
    "any": lambda a: _cmd_check_scan(a, check_any_types, "ANY TYPES"),
    "full": _cmd_full_action,
}


def _handle_subcommand(cmd: str, arg: str) -> int:
    handler = _SUBCOMMAND_HANDLERS.get(cmd)
    if handler is None:
        print(f"Unknown command: {cmd}")
        return 1
    return handler(arg)


_ZERO_ARG_CMDS: Final[dict[str, Callable[[], int]]] = {
    "deadly-defaults": lambda: _cmd_check_scan("council", check_deadly_defaults, "DEADLY DEFAULTS"),
    "deadly-check": lambda: _cmd_check_scan("council", check_deadly_defaults, "DEADLY DEFAULTS"),
    "airlock": lambda: _cmd_check_scan("council", check_airlock, "AIRLOCK"),
    "contracts": lambda: _cmd_check_scan("council", check_contracts, "CONTRACTS"),
    "strict-schema": lambda: _cmd_check_scan("council", check_strict_schema, "STRICT SCHEMA"),
    "fallbacks": lambda: _cmd_check_scan("council", check_banned_fallbacks, "BANNED FALLBACKS"),
    "type-ignores": lambda: _cmd_check_scan("council", check_no_type_ignore, "TYPE IGNORES"),
    "no-type-ignore": lambda: _cmd_check_scan("council", check_no_type_ignore, "TYPE IGNORES"),
    "frozen-boundaries": lambda: _cmd_check_scan("council", check_frozen_boundaries, "FROZEN BOUNDARIES"),
    "frozen": lambda: _cmd_check_scan("council", check_frozen_boundaries, "FROZEN BOUNDARIES"),
    "any-types": lambda: _cmd_check_scan("council", check_any_types, "ANY TYPES"),
    "any": lambda: _cmd_check_scan("council", check_any_types, "ANY TYPES"),
}


def _dispatch_single_arg(single: str) -> int:
    if single in _ZERO_ARG_CMDS:
        return _ZERO_ARG_CMDS[single]()
    if not single.startswith("-"):
        return _handle_subcommand("validate", single)
    print("Usage: guardrail.py [<command>] <file_or_path>")
    return 1


def _dispatch_cli(args: list[str]) -> int:
    if len(args) == 1:
        return _dispatch_single_arg(args[0])
    if len(args) >= 2:
        return _handle_subcommand(args[0], args[1])
    print("Usage: guardrail.py [<command>] <file_or_path>")
    return 1


def main() -> None:
    """CLI entry point for unified guardrail orchestrator."""
    sys.exit(_dispatch_cli(sys.argv[1:]))


if __name__ == "__main__":
    main()
