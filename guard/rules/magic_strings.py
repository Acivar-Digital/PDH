"""AST scanner for hardcoded domain magic strings in Bazi engine and interface code."""

from __future__ import annotations

import argparse
import ast
import json
import sys
from collections import defaultdict
from collections.abc import Sequence
from enum import StrEnum
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

from guard.rules.base import DiagnosticFinding

type FindingList = list[MagicFinding]
type FileGroupedFindings = dict[str, list[MagicFinding]]
type CategoryCounters = dict[str, int]

RULE_ID: Final[str] = "MAGIC_STRING"

WHY_GUIDANCE: Final[str] = (
    "Domain strings (Ten Gods, Stems, Branches, Shen Sha stars) must use canonical "
    "Enums (TenGod, Stems, Branches, ShenShaEnum) to eliminate typos and guarantee "
    "runtime schema validation."
)


class MagicCategory(StrEnum):
    VALENCE = "valence_polarity"
    TEN_GOD = "ten_god_variant"
    SHEN_SHA = "shen_sha_star"
    MODULE10_UNALIASED = "module10_unaliased_star"


VALENCE_POLARITY_TERMS: Final[frozenset[str]] = frozenset(
    {
        "auspicious",
        "inauspicious",
        "favorable",
        "unfavorable",
        "neutral",
        "dual",
        "吉",
        "凶",
        "吉凶",
        "大吉",
        "大凶",
        "小吉",
        "小凶",
        "平",
    }
)

TEN_GOD_TERMS: Final[frozenset[str]] = frozenset(
    {
        # Hanzi
        "比肩",
        "劫财",
        "食神",
        "伤官",
        "偏财",
        "正财",
        "七杀",
        "七殺",
        "正官",
        "偏印",
        "正印",
        "偏官",
        "枭神",
        "梟神",
        "倒食",
        "印绶",
        "印綬",
        "比劫",
        # English standard & variants
        "Bi Jian",
        "Jie Cai",
        "Shi Shen",
        "Shang Guan",
        "Pian Cai",
        "Zheng Cai",
        "Qi Sha",
        "Zheng Guan",
        "Pian Yin",
        "Zheng Yin",
        "7 Killings",
        "Seven Killings",
        "7-Killings",
        "Direct Wealth",
        "Indirect Wealth",
        "True Wealth",
        "Secondary Wealth",
        "Partial Wealth",
        "Direct Officer",
        "Indirect Officer",
        "Hurt Officer",
        "Hurting Officer",
        "Eating God",
        "Direct Resource",
        "Indirect Resource",
        "Main Resource",
        "Rob Wealth",
        "Friend",
        "Companion",
        "Peer",
    }
)

SHEN_SHA_TERMS: Final[frozenset[str]] = frozenset(
    {
        # Hanzi
        "天乙贵人",
        "天乙",
        "太极贵人",
        "太极",
        "文昌",
        "文昌贵人",
        "红鸾",
        "天喜",
        "驿马",
        "桃花",
        "咸池",
        "劫煞",
        "岁破",
        "白虎",
        "勾陈",
        "天哭",
        "华盖",
        "天德",
        "天德贵人",
        "月德",
        "月德贵人",
        "羊刃",
        "禄神",
        "禄",
        "孤辰",
        "寡宿",
        "天罗",
        "地网",
        "帝旺",
        "空亡",
        "将星",
        "金舆",
        "血刃",
        "飞刃",
        "亡神",
        "元辰",
        "大耗",
        "小耗",
        "灾煞",
        "福星贵人",
        "德秀贵人",
        "国印贵人",
        "学堂",
        "词馆",
        "红艳",
        "流霞",
        "十恶大败",
        "阴阳差错",
        "孤鸾",
        "金神",
        "魁罡",
        "天赦",
        # English / Romanized
        "Tian Yi Gui Ren",
        "Tian Yi",
        "Tai Ji Gui Ren",
        "Tai Ji",
        "Wen Chang",
        "Hong Luan",
        "Tian Xi",
        "Yi Ma",
        "Tao Hua",
        "Peach Blossom",
        "Jie Sha",
        "Sui Po",
        "Bai Hu",
        "Gou Chen",
        "Tian Ku",
        "Hua Gai",
        "Tian De",
        "Yue De",
        "Yang Ren",
        "Lu",
        "Lu Clash",
        "Gu Chen",
        "Gua Xiu",
        "Tian Luo",
        "Di Wang",
        "Kong Wang",
        "Jiang Xing",
        "Jin Yu",
        "Xue Ren",
        "Fei Ren",
        "Wang Shen",
        "Yuan Chen",
        "Da Hao",
        "Xiao Hao",
        "Zai Sha",
        "Fu Xing Gui Ren",
        "De Xiu Gui Ren",
        "Guo Yin Gui Ren",
        "Xue Tang",
        "Ci Guan",
        "Hong Yan",
        "Liu Xia",
        "Shi E Da Bai",
        "Yin Yang Cha Cuo",
        "Gu Luan",
        "Jin Shen",
        "Kui Gang",
        "Tian She",
    }
)

MODULE10_RAW_STAR_CHECKS: Final[frozenset[str]] = frozenset(
    {
        "Yang Ren",
        "Lu",
        "Lu Clash",
        "Tian Yi",
        "Direct Wealth",
        "Indirect Wealth",
        "7 Killings",
        "Hurt Officer",
        "Eating God",
        "Direct Officer",
        "Indirect Officer",
        "Peach Blossom",
        "Tao Hua",
        "Yi Ma",
        "Hua Gai",
        "Wen Chang",
        "Hong Luan",
        "Tian Xi",
    }
)

LOG_METHODS: Final[frozenset[str]] = frozenset(
    {
        "info",
        "debug",
        "warning",
        "error",
        "critical",
        "exception",
        "log",
    }
)


class MagicFinding(DiagnosticFinding):
    """Structured diagnostic finding for domain magic string violation."""

    model_config = ConfigDict(extra="forbid")

    category: MagicCategory
    col: int = 0
    function_name: str = ""
    matched_string: str = ""
    context: str = ""
    description: str = ""


class FileScanSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_path: str
    total_findings: int
    findings: list[MagicFinding] = Field(default_factory=list)


class MagicReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_path: str
    total_files_scanned: int
    total_findings: int
    category_breakdown: dict[str, int] = Field(default_factory=dict)
    file_summaries: list[FileScanSummary] = Field(default_factory=list)
    scan_errors: list[str] = Field(default_factory=list)


def _is_docstring_node(node: ast.AST) -> bool:
    if not isinstance(node, ast.Expr):
        return False
    return isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)


def _collect_docstring_lines(body: Sequence[ast.stmt]) -> set[int]:
    if body and _is_docstring_node(body[0]):
        return {body[0].lineno}
    return set()


def _is_logger_call(node: ast.Call) -> bool:
    if isinstance(node.func, ast.Attribute) and node.func.attr in LOG_METHODS:
        return True
    return isinstance(node.func, ast.Name) and node.func.id in ("print", "logger", "logging")


def _get_call_ignored_lines(node: ast.Call) -> set[int]:
    if not _is_logger_call(node):
        return set()
    return {arg.lineno for arg in node.args if hasattr(arg, "lineno")}


def _detect_standard_category(val: str) -> tuple[MagicCategory, str] | None:
    if val in VALENCE_POLARITY_TERMS:
        return (MagicCategory.VALENCE, "Raw valence/polarity string")
    if val in TEN_GOD_TERMS:
        return (MagicCategory.TEN_GOD, "Hardcoded Ten God name/variant")
    if val in SHEN_SHA_TERMS:
        return (MagicCategory.SHEN_SHA, "Hardcoded Shen Sha star name")
    return None


def _detect_category_and_desc(
    val: str,
    is_module10: bool,
) -> tuple[MagicCategory, str] | None:
    if is_module10 and val in MODULE10_RAW_STAR_CHECKS:
        return (MagicCategory.MODULE10_UNALIASED, "Un-aliased star check in Module 10")
    return _detect_standard_category(val)


def _match_secondary_context(parent: ast.AST) -> str:
    if isinstance(parent, ast.Dict):
        return "dict_entry"
    if isinstance(parent, ast.Call):
        return "call_argument"
    if isinstance(parent, ast.Return):
        return "return_value"
    return "literal"


def _match_parent_context(parent: ast.AST) -> str:
    if isinstance(parent, ast.Compare):
        return "comparison"
    if isinstance(parent, (ast.List, ast.Set, ast.Tuple)):
        return "container"
    return _match_secondary_context(parent)


def _extract_snippet(node: ast.AST, parent: ast.AST | None) -> str:
    if parent is None or isinstance(parent, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
        return ast.unparse(node)
    return ast.unparse(parent)


def _format_what(string_val: str) -> str:
    return f"Raw domain magic string literal '{string_val}' used instead of canonical Enum."


def _format_how(string_val: str) -> str:
    return (
        "1. Import the corresponding Enum from src2.core.models or src2.engine.models\n"
        f"2. Replace '{string_val}' with `EnumName.{{enum_member}}` or `EnumName.{{enum_member}}.value`\n"
        "3. Type function arguments with the Enum type."
    )


def _create_magic_finding(
    file_path: str,
    node: ast.Constant,
    val: str,
    cat: MagicCategory,
    desc: str,
    ctx: str,
    parent: ast.AST | None,
    func_name: str,
) -> MagicFinding:
    return MagicFinding(
        file_path=file_path,
        line=node.lineno,
        col=node.col_offset,
        rule_id=RULE_ID,
        symbol=val,
        what=_format_what(val),
        why=WHY_GUIDANCE,
        how=_format_how(val),
        code_snippet=_extract_snippet(node, parent),
        function_name=func_name,
        category=cat,
        matched_string=val,
        context=ctx,
        description=desc,
    )


class MagicStringVisitor(ast.NodeVisitor):
    def __init__(self, file_path: str, is_module10: bool = False) -> None:
        self.file_path = file_path
        self.is_module10 = is_module10
        self.scope_stack: list[str] = ["<module>"]
        self.ignored_lines: set[int] = set()
        self.parent_map: dict[ast.AST, ast.AST] = {}
        self.findings: list[MagicFinding] = []

    def _current_scope(self) -> str:
        return self.scope_stack[-1] if self.scope_stack else "<module>"

    def visit_Module(self, node: ast.Module) -> None:
        self.ignored_lines.update(_collect_docstring_lines(node.body))
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.ignored_lines.update(_collect_docstring_lines(node.body))
        self.scope_stack.append(node.name)
        self.generic_visit(node)
        self.scope_stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.ignored_lines.update(_collect_docstring_lines(node.body))
        self.scope_stack.append(node.name)
        self.generic_visit(node)
        self.scope_stack.pop()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.ignored_lines.update(_collect_docstring_lines(node.body))
        self.scope_stack.append(node.name)
        self.generic_visit(node)
        self.scope_stack.pop()

    def visit_Call(self, node: ast.Call) -> None:
        self.ignored_lines.update(_get_call_ignored_lines(node))
        self.generic_visit(node)

    def _determine_context(self, node: ast.Constant) -> str:
        parent = self.parent_map.get(node)
        if parent is None:
            return "literal"
        return _match_parent_context(parent)

    def _record_finding(self, node: ast.Constant, val: str) -> None:
        cat_desc = _detect_category_and_desc(val, self.is_module10)
        if cat_desc is None:
            return
        cat, desc = cat_desc
        ctx = self._determine_context(node)
        parent = self.parent_map.get(node)
        finding = _create_magic_finding(
            file_path=self.file_path,
            node=node,
            val=val,
            cat=cat,
            desc=desc,
            ctx=ctx,
            parent=parent,
            func_name=self._current_scope(),
        )
        self.findings.append(finding)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str) and node.lineno not in self.ignored_lines:
            self._record_finding(node, node.value)
        self.generic_visit(node)


def _build_parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parent_map: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parent_map[child] = parent
    return parent_map


def scan_source_ast(source: str, file_path: str) -> list[MagicFinding]:
    try:
        tree = ast.parse(source, filename=file_path)
    except SyntaxError:
        tree = None
    if tree is None:
        return []
    is_m10 = "module10" in Path(file_path).name.lower()
    visitor = MagicStringVisitor(file_path=file_path, is_module10=is_m10)
    visitor.parent_map = _build_parent_map(tree)
    visitor.visit(tree)
    return visitor.findings


def scan_source(source_text: str, file_path: str) -> list[MagicFinding]:
    """Scan source string for magic string violations."""
    return scan_source_ast(source_text, file_path)


def scan_file(file_path: Path) -> tuple[list[MagicFinding], str | None]:
    try:
        source = file_path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError) as exc:
        source = None
        err_msg = f"{file_path}: {exc}"
    else:
        err_msg = None

    if source is None:
        return [], err_msg

    findings = scan_source_ast(source, str(file_path))
    return findings, None


def _collect_dir_files(target: Path) -> list[Path]:
    return [p for p in sorted(target.rglob("*.py")) if "__pycache__" not in p.parts and ".venv" not in p.parts]


def _collect_target_files(target: Path) -> list[Path]:
    if target.is_file():
        return [target] if target.suffix == ".py" else []
    return _collect_dir_files(target)


def _filter_category(findings: list[MagicFinding], cat_filter: str | None) -> list[MagicFinding]:
    if not cat_filter:
        return findings
    return [f for f in findings if f.category.value == cat_filter]


def _tally_categories(all_findings: list[MagicFinding]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for finding in all_findings:
        counts[finding.category.value] += 1
    return dict(counts)


def _build_file_summaries(
    files: list[Path],
    findings_by_file: dict[str, list[MagicFinding]],
) -> list[FileScanSummary]:
    summaries: list[FileScanSummary] = []
    for fpath in files:
        fkey = str(fpath)
        f_findings = findings_by_file.get(fkey, [])
        if f_findings:
            summaries.append(
                FileScanSummary(
                    file_path=fkey,
                    total_findings=len(f_findings),
                    findings=f_findings,
                )
            )
    return summaries


def run_scanner(
    target_path: Path,
    category_filter: str | None = None,
) -> MagicReport:
    py_files = _collect_target_files(target_path)
    all_findings: list[MagicFinding] = []
    errors: list[str] = []
    findings_by_file: dict[str, list[MagicFinding]] = defaultdict(list)

    for py_file in py_files:
        f_findings, err = scan_file(py_file)
        if err is not None:
            errors.append(err)
            continue
        filtered = _filter_category(f_findings, category_filter)
        if filtered:
            findings_by_file[str(py_file)].extend(filtered)
            all_findings.extend(filtered)

    file_summaries = _build_file_summaries(py_files, findings_by_file)
    category_breakdown = _tally_categories(all_findings)

    return MagicReport(
        target_path=str(target_path),
        total_files_scanned=len(py_files),
        total_findings=len(all_findings),
        category_breakdown=category_breakdown,
        file_summaries=file_summaries,
        scan_errors=errors,
    )


def _scan_file_diagnostics(file_path: Path) -> list[str]:
    findings, _ = scan_file(file_path)
    return [f.format_diagnostic() for f in findings]


def _scan_dir_diagnostics(dir_path: Path) -> list[str]:
    violations: list[str] = []
    for py_file in _collect_dir_files(dir_path):
        violations.extend(_scan_file_diagnostics(py_file))
    return violations


def check_magic_strings(filepath: str | Path, source: str | None = None) -> list[str]:
    """Scan a file, directory, or source code for hardcoded domain magic strings."""
    if source is not None:
        findings = scan_source_ast(source, str(filepath))
        return [f.format_diagnostic() for f in findings]

    target = Path(filepath)
    if not target.exists():
        return [f"Path not found: {filepath}"]
    if target.is_file():
        return _scan_file_diagnostics(target)
    return _scan_dir_diagnostics(target)


def _print_file_summary_block(summary: FileScanSummary) -> None:
    print(f"\n📁 {summary.file_path} ({summary.total_findings} finding(s)):")
    for f in summary.findings:
        print(f"  Line {f.line:4d}:{f.col:<3d} [{f.category.value}] in {f.function_name}()")
        print(f"    String : '{f.matched_string}' (ctx: {f.context})")
        print(f"    Notice : {f.description}")


def _print_cli_report_body(report: MagicReport) -> None:
    if not report.file_summaries:
        print("✓ Zero hardcoded domain magic strings detected.")
        return
    for summary in report.file_summaries:
        _print_file_summary_block(summary)


def _print_cli_report_footer(report: MagicReport) -> None:
    print("\n" + "-" * 80)
    print(f"Total Files Scanned   : {report.total_files_scanned}")
    print(f"Total Findings Found  : {report.total_findings}")
    for cat, count in sorted(report.category_breakdown.items()):
        print(f"  - {cat:<24} : {count}")
    if report.scan_errors:
        print("\nScan Errors:")
        for err in report.scan_errors:
            print(f"  ⚠️ {err}")


def print_cli_report(report: MagicReport) -> None:
    print("=" * 80)
    print(f"AST DOMAIN MAGIC STRINGS REPORT: {report.target_path}")
    print("=" * 80)
    _print_cli_report_body(report)
    _print_cli_report_footer(report)
    print("=" * 80)


def _output_report(report: MagicReport, as_json: bool) -> None:
    if as_json:
        print(json.dumps(report.model_dump(), indent=2, ensure_ascii=False))
    else:
        print_cli_report(report)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Scan Python files for hardcoded domain magic strings via AST")
    parser.add_argument("path", nargs="?", default="src2/engine", help="Target path (default: src2/engine)")
    parser.add_argument("--category", choices=[c.value for c in MagicCategory], default=None, help="Filter category")
    parser.add_argument("--json", action="store_true", help="Output raw JSON")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if findings exist")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    target = Path(args.path)
    if not target.exists():
        print(f"Error: Target path '{target}' does not exist.", file=sys.stderr)
        return 2

    report = run_scanner(target, category_filter=args.category)
    _output_report(report, args.json)

    if args.strict and report.total_findings > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
