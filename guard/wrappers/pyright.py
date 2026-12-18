"""Pyright typechecker wrapper module with JSON diagnostic extraction."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

DEFAULT_TIMEOUT_SECS: Final[int] = 180


class PyrightDiagnostic(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_path: str
    line: int
    column: int
    severity: str
    message: str
    rule: str = ""


class PyrightResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_path: str
    success: bool
    return_code: int
    total_errors: int
    diagnostics: list[PyrightDiagnostic] = Field(default_factory=list)
    message: str


def _get_project_root() -> Path:
    return Path.cwd()


def _get_typecheck_cmd(path: Path) -> list[str]:
    if shutil.which("uv") is not None:
        return ["uv", "run", "-q", "pyright", "--outputjson", str(path)]
    if shutil.which("pyright") is not None:
        return ["pyright", "--outputjson", str(path)]
    return ["pyright", "--outputjson", str(path)]


def _parse_diag_dict(d: dict[str, object], target_name: str) -> PyrightDiagnostic | None:
    sev = str(d.get("severity", ""))
    if sev != "error":
        return None
    file_val = str(d.get("file", ""))
    if Path(file_val).name != target_name:
        return None

    range_obj = d.get("range")
    line = 1
    col = 1
    if isinstance(range_obj, dict):
        start_obj = range_obj.get("start")
        if isinstance(start_obj, dict):
            line = int(str(start_obj.get("line", 0))) + 1
            col = int(str(start_obj.get("character", 0))) + 1

    return PyrightDiagnostic(
        file_path=file_val,
        line=line,
        column=col,
        severity=sev,
        message=str(d.get("message", "")),
        rule=str(d.get("rule", "")),
    )


def _extract_items(raw_list: list[object], target_name: str) -> list[PyrightDiagnostic]:
    diagnostics: list[PyrightDiagnostic] = []
    for item in raw_list:
        if isinstance(item, dict):
            diag = _parse_diag_dict(item, target_name)
            if diag is not None:
                diagnostics.append(diag)
    return diagnostics


def _extract_json_diagnostics(output: str, target_name: str) -> list[PyrightDiagnostic]:
    try:
        data = json.loads(output)
        if not isinstance(data, dict):
            return []
        raw_list = data.get("generalDiagnostics")
        if not isinstance(raw_list, list):
            return []
        return _extract_items(raw_list, target_name)
    except (json.JSONDecodeError, ValueError, TypeError):
        return []


def _extract_text_diagnostics(output: str, target: Path) -> list[PyrightDiagnostic]:
    diagnostics: list[PyrightDiagnostic] = []
    fname = target.name
    for line in output.splitlines():
        if fname in line and "error" in line.lower():
            diagnostics.append(
                PyrightDiagnostic(
                    file_path=str(target),
                    line=1,
                    column=1,
                    severity="error",
                    message=line.strip(),
                    rule="",
                )
            )
    return diagnostics


def _parse_output(output: str, target: Path) -> list[PyrightDiagnostic]:
    if not output:
        return []
    json_diags = _extract_json_diagnostics(output, target.name)
    if json_diags:
        return json_diags
    return _extract_text_diagnostics(output, target)


def _format_diagnostics_message(diags: list[PyrightDiagnostic]) -> str:
    lines = [f"Pyright check failed — {len(diags)} type error(s):"]
    for d in diags:
        rule_suffix = f" [{d.rule}]" if d.rule else ""
        lines.append(f"  Line {d.line}:{d.column} - {d.message}{rule_suffix}")
    return "\n".join(lines)


def _build_pyright_result(proc: subprocess.CompletedProcess[str], target: Path) -> PyrightResult:
    diags = _parse_output(proc.stdout, target)
    ok = len(diags) == 0 and proc.returncode == 0
    msg = "Pyright typecheck passed (0 errors)." if ok else _format_diagnostics_message(diags)
    return PyrightResult(
        file_path=str(target),
        success=ok,
        return_code=proc.returncode,
        total_errors=len(diags),
        diagnostics=diags,
        message=msg,
    )


def run_pyright(path: Path | str, timeout: int = DEFAULT_TIMEOUT_SECS) -> PyrightResult:
    target = Path(path)
    if not target.exists():
        return PyrightResult(
            file_path=str(target),
            success=False,
            return_code=1,
            total_errors=1,
            diagnostics=[],
            message=f"File not found: {target}",
        )

    cmd = _get_typecheck_cmd(target)
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            cwd=str(_get_project_root()),
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return _build_pyright_result(proc, target)
    except subprocess.TimeoutExpired:
        return PyrightResult(
            file_path=str(target),
            success=False,
            return_code=1,
            total_errors=1,
            diagnostics=[],
            message=f"Pyright check timed out after {timeout}s",
        )
    except (subprocess.SubprocessError, OSError) as exc:
        return PyrightResult(
            file_path=str(target),
            success=False,
            return_code=1,
            total_errors=1,
            diagnostics=[],
            message=f"Pyright execution error: {exc}",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run scoped Pyright typechecker on Python file")
    parser.add_argument("path", help="Target Python file to typecheck")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECS, help="Timeout in seconds")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    result = run_pyright(args.path, timeout=args.timeout)
    print(result.message)
    return 0 if result.success else 1


if __name__ == "__main__":
    sys.exit(main())
