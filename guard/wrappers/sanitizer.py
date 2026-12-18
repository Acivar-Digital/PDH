"""LLM escape artifact sanitizer wrapper module."""

from __future__ import annotations

import argparse
import ast
import io
import sys
import tokenize
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict

_BS: Final[str] = chr(92)
DOUBLE_BACKSLASH_N: Final[str] = _BS + _BS + "n"
SINGLE_BACKSLASH_N: Final[str] = _BS + "n"
DOUBLE_BACKSLASH_U: Final[str] = _BS + _BS + "u"
SINGLE_BACKSLASH_U: Final[str] = _BS + "u"


class SanitizerResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_path: str
    success: bool
    modified: bool
    message: str


def _is_raw_string(token_str: str) -> bool:
    prefix = ""
    for char in token_str:
        if char in ("'", '"'):
            break
        prefix += char
    return "r" in prefix.lower()


def _sanitize_string_token(token_str: str) -> str:
    if _is_raw_string(token_str):
        return token_str
    return token_str.replace(DOUBLE_BACKSLASH_N, SINGLE_BACKSLASH_N).replace(DOUBLE_BACKSLASH_U, SINGLE_BACKSLASH_U)


def _tokenize_content(raw_bytes: bytes, file_path: str) -> list[tokenize.TokenInfo] | None:
    try:
        return list(tokenize.tokenize(io.BytesIO(raw_bytes).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError, UnicodeDecodeError):
        return None


def _process_tokens(
    tokens: list[tokenize.TokenInfo],
) -> tuple[bool, list[tokenize.TokenInfo]]:
    modified = False
    new_tokens: list[tokenize.TokenInfo] = []
    for tok in tokens:
        if tok.type == tokenize.STRING:
            sanitized_str = _sanitize_string_token(tok.string)
            if sanitized_str != tok.string:
                modified = True
                new_tokens.append(
                    tokenize.TokenInfo(
                        tok.type,
                        sanitized_str,
                        tok.start,
                        tok.end,
                        tok.line,
                    )
                )
                continue
        new_tokens.append(tok)
    return modified, new_tokens


def _untokenize_and_validate(new_tokens: list[tokenize.TokenInfo]) -> str | None:
    try:
        raw_res = tokenize.untokenize(new_tokens)
        sanitized_content = raw_res.decode("utf-8") if isinstance(raw_res, bytes) else str(raw_res)
        ast.parse(sanitized_content)
        return sanitized_content
    except (tokenize.TokenError, ValueError, UnicodeDecodeError, SyntaxError):
        return None


def _apply_sanitization(tokens: list[tokenize.TokenInfo], target: Path) -> SanitizerResult:
    modified, new_tokens = _process_tokens(tokens)
    if not modified:
        return SanitizerResult(
            file_path=str(target),
            success=True,
            modified=False,
            message=f"Clean: {target} (No escape artifacts)",
        )

    sanitized_content = _untokenize_and_validate(new_tokens)
    if sanitized_content is None:
        return SanitizerResult(
            file_path=str(target),
            success=False,
            modified=False,
            message=f"Syntax validation failed after untokenizing {target}",
        )

    target.write_text(sanitized_content, encoding="utf-8", newline="\n")
    return SanitizerResult(
        file_path=str(target),
        success=True,
        modified=True,
        message=f"Sanitized: {target} (Fixed LLM escape artifacts)",
    )


def sanitize_file(path: Path | str) -> SanitizerResult:
    target = Path(path)
    if not target.exists() or not target.is_file():
        return SanitizerResult(
            file_path=str(target),
            success=False,
            modified=False,
            message=f"File not found: {target}",
        )

    try:
        raw_bytes = target.read_bytes()
        tokens = _tokenize_content(raw_bytes, str(target))
        if tokens is None:
            return SanitizerResult(
                file_path=str(target),
                success=False,
                modified=False,
                message=f"Tokenization failed for {target}",
            )
        return _apply_sanitization(tokens, target)
    except (OSError, UnicodeDecodeError) as exc:
        return SanitizerResult(
            file_path=str(target),
            success=False,
            modified=False,
            message=f"Sanitizer error: {exc}",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sanitize LLM escape artifacts in Python files")
    parser.add_argument("path", help="Target Python file to sanitize")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    result = sanitize_file(args.path)
    print(result.message)
    return 0 if result.success else 1


if __name__ == "__main__":
    sys.exit(main())
