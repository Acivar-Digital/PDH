"""Base diagnostic models and formatting interfaces for guard rules."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


def _format_header(file_path: str, line: int, rule_id: str, symbol: str) -> str:
    if not symbol:
        return f"{file_path}:{line}: [{rule_id}]"
    return f"{file_path}:{line}: [{rule_id}] {symbol}"


def _format_snippet(snippet: str | None) -> list[str]:
    if not snippet:
        return []
    clean = snippet.strip()
    if not clean:
        return []
    lines = ["  • CODE:"]
    for line in clean.splitlines():
        lines.append(f"    {line}")
    return lines


class DiagnosticFinding(BaseModel):
    """Structured diagnostic finding with tri-partite (What, Why, How) guidance."""

    model_config = ConfigDict(extra="forbid")

    file_path: str
    line: int = 1
    rule_id: str
    symbol: str = ""
    what: str
    why: str
    how: str
    code_snippet: str | None = None

    def format_diagnostic(self) -> str:
        """Format finding as a multiline What/Why/How diagnostic string."""
        lines = [
            _format_header(self.file_path, self.line, self.rule_id, self.symbol),
            f"  • WHAT: {self.what}",
            f"  • WHY:  {self.why}",
            f"  • HOW:  {self.how}",
        ]
        lines.extend(_format_snippet(self.code_snippet))
        return "\n".join(lines)

    @property
    def message(self) -> str:
        """Alias for what to support legacy and test assertions."""
        return self.what
