"""Radon cyclomatic complexity wrapper module."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

DEFAULT_MAX_CC: Final[int] = 5


class CCFunctionViolation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    line: int
    cc: int
    max_allowed: int = DEFAULT_MAX_CC


class RadonCCResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_path: str
    success: bool
    total_violations: int
    violations: list[CCFunctionViolation] = Field(default_factory=list)
    message: str


def _format_remediation_line(v: CCFunctionViolation) -> str:
    return (
        f"  CC {v.cc} `{v.name}` line {v.line}\n"
        f"  [REMEDIATION]: Function '{v.name}' CC is {v.cc} (max allowed {v.max_allowed}). "
        "Refactor with early returns and extracting sub-helpers."
    )


def _format_cc_message(violations: list[CCFunctionViolation], max_cc: int) -> str:
    if not violations:
        return f"All functions have CC <= {max_cc}."
    lines = [f"CC check failed — {len(violations)} function(s) exceeded CC threshold (max {max_cc}):"]
    for v in violations:
        lines.append(_format_remediation_line(v))
    return "\n".join(lines)


def _collect_cc_violations(raw_results: list[object], max_cc: int) -> list[CCFunctionViolation]:
    violations: list[CCFunctionViolation] = []
    for r in raw_results:
        complexity = getattr(r, "complexity", 0)
        if complexity > max_cc:
            violations.append(
                CCFunctionViolation(
                    name=getattr(r, "name", "<anonymous>"),
                    line=getattr(r, "lineno", 0),
                    cc=complexity,
                    max_allowed=max_cc,
                )
            )
    violations.sort(key=lambda v: v.cc, reverse=True)
    return violations


def _analyze_source(source: str, target: Path, max_cc: int) -> RadonCCResult:
    from radon.complexity import cc_visit

    raw_results = cc_visit(source)
    violations = _collect_cc_violations(raw_results, max_cc)
    ok = len(violations) == 0
    return RadonCCResult(
        file_path=str(target),
        success=ok,
        total_violations=len(violations),
        violations=violations,
        message=_format_cc_message(violations, max_cc),
    )


def check_complexity(path: Path | str, max_cc: int = DEFAULT_MAX_CC) -> RadonCCResult:
    target = Path(path)
    if not target.exists() or not target.is_file():
        return RadonCCResult(
            file_path=str(target),
            success=False,
            total_violations=1,
            violations=[],
            message=f"File not found: {target}",
        )

    try:
        source = target.read_text(encoding="utf-8")
        return _analyze_source(source, target, max_cc)
    except ImportError:
        return RadonCCResult(
            file_path=str(target),
            success=False,
            total_violations=1,
            violations=[],
            message="Radon package not installed or import failed (fail-closed).",
        )
    except (OSError, UnicodeDecodeError, SyntaxError) as exc:
        return RadonCCResult(
            file_path=str(target),
            success=False,
            total_violations=1,
            violations=[],
            message=f"Error analyzing complexity for {target}: {exc}",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check cyclomatic complexity of Python functions using Radon")
    parser.add_argument("path", help="Target Python file")
    parser.add_argument("--max-cc", type=int, default=DEFAULT_MAX_CC, help="Max allowed cyclomatic complexity")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    result = check_complexity(args.path, max_cc=args.max_cc)
    print(result.message)
    return 0 if result.success else 1


if __name__ == "__main__":
    sys.exit(main())
