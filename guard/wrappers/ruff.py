"""Ruff linter and safe autofix wrapper module."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from pydantic import BaseModel, ConfigDict


class RuffLintResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_path: str
    success: bool
    return_code: int
    stdout: str
    stderr: str
    message: str


class RuffFixResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_path: str
    success: bool
    modified: bool
    message: str


def _get_project_root() -> Path:
    return Path.cwd()


def _ruff_base_cmd() -> list[str]:
    venv_ruff = _get_project_root() / ".venv" / "bin" / "ruff"
    if venv_ruff.exists():
        return [str(venv_ruff)]
    if shutil.which("uv") is not None:
        return ["uv", "run", "-q", "ruff"]
    return ["ruff"]


def _run_cmd(cmd: list[str], timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        cwd=str(_get_project_root()),
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def run_ruff_check(path: Path | str) -> RuffLintResult:
    target = Path(path)
    if not target.exists():
        return RuffLintResult(
            file_path=str(target),
            success=False,
            return_code=1,
            stdout="",
            stderr=f"File not found: {target}",
            message=f"File not found: {target}",
        )

    cmd = [*_ruff_base_cmd(), "check", str(target)]
    try:
        proc = _run_cmd(cmd)
        ok = proc.returncode == 0
        msg = "Ruff check passed cleanly." if ok else f"Ruff check failed:\n{proc.stdout or proc.stderr}"
        return RuffLintResult(
            file_path=str(target),
            success=ok,
            return_code=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            message=msg,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        return RuffLintResult(
            file_path=str(target),
            success=False,
            return_code=1,
            stdout="",
            stderr=str(exc),
            message=f"Ruff execution error: {exc}",
        )


def _apply_autofix_passes(target: Path, base: list[str]) -> None:
    alias_cmd = [
        *base,
        "check",
        "--target-version",
        "py312",
        "--select",
        "UP040",
        "--fix",
        "--unsafe-fixes",
        str(target),
    ]
    fix_cmd = [
        *base,
        "check",
        "--target-version",
        "py312",
        "--select",
        "F401,I,W",
        "--fix",
        str(target),
    ]
    fmt_cmd = [*base, "format", str(target)]

    _run_cmd(alias_cmd)
    _run_cmd(fix_cmd)
    _run_cmd(fmt_cmd)


def run_ruff_autofix(path: Path | str) -> RuffFixResult:
    target = Path(path)
    if not target.exists() or target.suffix != ".py":
        return RuffFixResult(
            file_path=str(target),
            success=False,
            modified=False,
            message=f"File not found or not Python: {target}",
        )

    try:
        before_bytes = target.read_bytes()
        base = _ruff_base_cmd()
        _apply_autofix_passes(target, base)
        after_bytes = target.read_bytes()
        modified = before_bytes != after_bytes
        return RuffFixResult(
            file_path=str(target),
            success=True,
            modified=modified,
            message="Autofix completed (modified)" if modified else "Autofix completed (clean, no changes)",
        )
    except (subprocess.SubprocessError, OSError) as exc:
        return RuffFixResult(
            file_path=str(target),
            success=False,
            modified=False,
            message=f"Autofix failed: {exc}",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Ruff linting and autofixes")
    parser.add_argument("path", help="Target Python file to lint/fix")
    parser.add_argument("--fix", action="store_true", help="Run safe autofixes (UP040, F401, I, W, format)")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    if args.fix:
        fix_res = run_ruff_autofix(args.path)
        print(fix_res.message)
        return 0 if fix_res.success else 1

    lint_res = run_ruff_check(args.path)
    print(lint_res.message)
    return 0 if lint_res.success else 1


if __name__ == "__main__":
    sys.exit(main())
