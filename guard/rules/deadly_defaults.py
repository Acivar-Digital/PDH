"""AST Scanner: Hunt down deadly synthetic defaults and silent fallbacks for Bazi chart properties."""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from guard.rules.base import DiagnosticFinding

type ViolationType = Literal[
    "DICT_GET_FALLBACK",
    "GETATTR_FALLBACK",
    "PILLAR_PARSER_CALL",
    "PILLAR_PARSER_DEF",
    "FUNCTION_DEFAULT",
    "BOOL_OR_FALLBACK",
    "MODEL_FIELD_DEFAULT",
]

RULE_ID: Final[str] = "DEADLY_DEFAULT"

DEADLY_DEFAULT_WHY: Final[str] = (
    "In calculation engines, mandatory mathematical fields must never use "
    "synthetic defaults or None=None cheats. If calculation data is missing "
    "or dropped by a producer, Pydantic must crash loudly with ValidationError "
    "rather than fabricating empty results."
)

CHART_KEYWORDS: Final[frozenset[str]] = frozenset(
    {
        "day_master",
        "dm",
        "stem",
        "branch",
        "element",
        "ten_god",
        "ten_gods",
        "strength",
        "tier",
        "structure",
        "geju",
        "useful_god",
        "yong_shen",
        "year_pillar",
        "month_pillar",
        "day_pillar",
        "hour_pillar",
        "pillar",
        "polarity",
        "favorable_element",
        "favorable_elements",
        "unfavorable_elements",
        "gender",
    }
)

SUSPICIOUS_LITERALS: Final[frozenset[str]] = frozenset(
    {
        # Stems (Pinyin & Hanzi)
        "Jia",
        "Yi",
        "Bing",
        "Ding",
        "Wu",
        "Ji",
        "Geng",
        "Xin",
        "Ren",
        "Gui",
        "甲",
        "乙",
        "丙",
        "丁",
        "戊",
        "己",
        "庚",
        "辛",
        "壬",
        "癸",
        # Branches (Pinyin & Hanzi)
        "Zi",
        "Chou",
        "Yin",
        "Mao",
        "Chen",
        "Si",
        "Wu",
        "Wei",
        "Shen",
        "You",
        "Xu",
        "Hai",
        "子",
        "丑",
        "寅",
        "卯",
        "辰",
        "巳",
        "午",
        "未",
        "申",
        "酉",
        "戌",
        "亥",
        # Five Elements
        "Wood",
        "Fire",
        "Earth",
        "Metal",
        "Water",
        "wood",
        "fire",
        "earth",
        "metal",
        "water",
        "木",
        "火",
        "土",
        "金",
        "水",
        # Strength Tiers
        "Strong",
        "Weak",
        "Vibrant",
        "Follower",
        "Extreme",
        "Balanced",
        "strong",
        "weak",
        "vibrant",
        "follower",
        "extreme",
        "balanced",
        "VERY_STRONG",
        "VERY_WEAK",
        "EXTREMELY_STRONG",
        "EXTREMELY_WEAK",
        # Ten Gods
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
        "比肩",
        "劫财",
        "食神",
        "伤官",
        "偏财",
        "正财",
        "七杀",
        "正官",
        "偏印",
        "正印",
        # Gender & Identity Fallbacks
        "M",
        "F",
        "male",
        "female",
        "Male",
        "Female",
        # Placeholders
        "Unknown",
        "None",
        "Default",
        "Jia Zi",
    }
)


def _format_how(field_name: str = "field_name", type_name: str = "type_name") -> str:
    return (
        f"1. Make the field strictly required without defaults: `{field_name}: {type_name}`\n"
        '2. Remove default_factory=Model or default=""\n'
        "3. Only use None on ingress schemas if user input is genuinely optional."
    )


class DeadlyDefaultFinding(DiagnosticFinding):
    model_config = ConfigDict(extra="forbid")

    finding_type: ViolationType


class DeadlyDefaultScanSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scanned_files: int = 0
    total_violations: int = 0
    violations_by_type: dict[str, int] = Field(default_factory=dict)
    violations: list[DeadlyDefaultFinding] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


def _is_suspicious_node(node: ast.AST) -> bool:
    if not isinstance(node, ast.Constant):
        return False
    if not isinstance(node.value, str):
        return False
    return node.value.strip() in SUSPICIOUS_LITERALS


def _match_keyword(val: str, keyword: str) -> bool:
    return val == keyword or f"_{keyword}" in val or f"{keyword}_" in val


def _has_chart_keyword(node: ast.AST) -> bool:
    if not isinstance(node, ast.Constant):
        return False
    if not isinstance(node.value, str):
        return False
    val = node.value.lower()
    return any(_match_keyword(val, k) for k in CHART_KEYWORDS)


def _is_chart_kw(name: str) -> bool:
    name_lower = name.lower()
    return any(_match_keyword(name_lower, k) for k in CHART_KEYWORDS)


def _is_dict_get_call(node: ast.Call) -> bool:
    return isinstance(node.func, ast.Attribute) and node.func.attr == "get" and len(node.args) >= 2


def _check_dict_get(node: ast.Call, file_path: str) -> DeadlyDefaultFinding | None:
    if not _is_dict_get_call(node):
        return None
    key_node, default_node = node.args[0], node.args[1]
    if not (_is_suspicious_node(default_node) or _has_chart_keyword(key_node)):
        return None
    snippet = ast.unparse(node)
    key_name = ast.unparse(key_node).strip("'\"")
    return DeadlyDefaultFinding(
        file_path=file_path,
        line=node.lineno,
        rule_id=RULE_ID,
        symbol=key_name,
        what=f"dict.get() call uses chart keyword or suspicious fallback literal: `{snippet}`",
        why=DEADLY_DEFAULT_WHY,
        how=_format_how(key_name, "str"),
        code_snippet=snippet,
        finding_type="DICT_GET_FALLBACK",
    )


def _is_getattr_call(node: ast.Call) -> bool:
    return isinstance(node.func, ast.Name) and node.func.id == "getattr" and len(node.args) >= 3


def _check_getattr(node: ast.Call, file_path: str) -> DeadlyDefaultFinding | None:
    if not _is_getattr_call(node):
        return None
    attr_node, default_node = node.args[1], node.args[2]
    if not (_is_suspicious_node(default_node) or _has_chart_keyword(attr_node)):
        return None
    snippet = ast.unparse(node)
    attr_name = ast.unparse(attr_node).strip("'\"")
    return DeadlyDefaultFinding(
        file_path=file_path,
        line=node.lineno,
        rule_id=RULE_ID,
        symbol=attr_name,
        what=f"getattr() call uses chart keyword or suspicious fallback literal: `{snippet}`",
        why=DEADLY_DEFAULT_WHY,
        how=_format_how(attr_name, "str"),
        code_snippet=snippet,
        finding_type="GETATTR_FALLBACK",
    )


def _is_pillar_parser_name(name: str) -> bool:
    name_lower = name.lower()
    return name_lower in ("parse_pillar", "_parse_pillar", "pillar_parse", "_pillar_parse")


def _get_call_func_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def _check_pillar_parser_call(node: ast.Call, file_path: str) -> DeadlyDefaultFinding | None:
    func_name = _get_call_func_name(node)
    if not (func_name and _is_pillar_parser_name(func_name)):
        return None
    snippet = ast.unparse(node)
    return DeadlyDefaultFinding(
        file_path=file_path,
        line=node.lineno,
        rule_id=RULE_ID,
        symbol=func_name,
        what=f"Defensive pillar parser call: `{func_name}()`",
        why=DEADLY_DEFAULT_WHY,
        how=_format_how(func_name, "Pillar"),
        code_snippet=snippet,
        finding_type="PILLAR_PARSER_CALL",
    )


def _check_function_def_name(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    file_path: str,
) -> DeadlyDefaultFinding | None:
    if not _is_pillar_parser_name(node.name):
        return None
    sig = f"def {node.name}({ast.unparse(node.args)})"
    return DeadlyDefaultFinding(
        file_path=file_path,
        line=node.lineno,
        rule_id=RULE_ID,
        symbol=node.name,
        what=f"Defensive pillar parser definition: `{node.name}()`",
        why=DEADLY_DEFAULT_WHY,
        how=_format_how(node.name, "Pillar"),
        code_snippet=sig,
        finding_type="PILLAR_PARSER_DEF",
    )


def _check_function_def_defaults(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    file_path: str,
) -> list[DeadlyDefaultFinding]:
    findings: list[DeadlyDefaultFinding] = []
    all_defaults = node.args.kw_defaults + node.args.defaults
    for arg in all_defaults:
        if arg is not None and _is_suspicious_node(arg):
            snippet = ast.unparse(node.args)
            findings.append(
                DeadlyDefaultFinding(
                    file_path=file_path,
                    line=node.lineno,
                    rule_id=RULE_ID,
                    symbol=node.name,
                    what=f"Function default argument contains suspicious literal in `{node.name}()`",
                    why=DEADLY_DEFAULT_WHY,
                    how=_format_how(node.name, "str"),
                    code_snippet=snippet,
                    finding_type="FUNCTION_DEFAULT",
                )
            )
    return findings


def _check_field_keyword(kw: ast.keyword) -> tuple[bool, str]:
    if kw.arg == "default" and _is_suspicious_node(kw.value):
        return True, f"default={ast.unparse(kw.value)}"
    if kw.arg == "default_factory" and isinstance(kw.value, ast.Name):
        return True, f"default_factory={kw.value.id}"
    return False, ""


def _check_field_default(node: ast.AST) -> tuple[bool, str]:
    if not isinstance(node, ast.Call):
        return False, ""
    func_name = _get_call_func_name(node)
    if func_name not in ("Field", "pydantic.Field"):
        return False, ""
    for kw in node.keywords:
        matched, detail = _check_field_keyword(kw)
        if matched:
            return True, detail
    return False, ""


def _is_deadly_field(is_kw: bool, is_susp: bool, has_field_default: bool) -> bool:
    if is_kw and (is_susp or has_field_default):
        return True
    return is_susp


def _check_class_ann_assign(
    node: ast.AnnAssign,
    cls_name: str,
    file_path: str,
) -> DeadlyDefaultFinding | None:
    if not isinstance(node.target, ast.Name) or node.value is None:
        return None
    field_name = node.target.id
    is_kw = _is_chart_kw(field_name)
    is_susp = _is_suspicious_node(node.value)
    has_fc, detail = _check_field_default(node.value)
    if not _is_deadly_field(is_kw, is_susp, has_fc):
        return None

    snippet = ast.unparse(node)
    type_name = ast.unparse(node.annotation)
    explanation = detail if detail else ast.unparse(node.value)
    return DeadlyDefaultFinding(
        file_path=file_path,
        line=node.lineno,
        rule_id=RULE_ID,
        symbol=f"{cls_name}.{field_name}",
        what=(
            f"Model '{cls_name}' declares mandatory calculation field '{field_name}' "
            f"with synthetic default or optional fallback: {explanation}"
        ),
        why=DEADLY_DEFAULT_WHY,
        how=_format_how(field_name, type_name),
        code_snippet=snippet,
        finding_type="MODEL_FIELD_DEFAULT",
    )


def _is_base_enum(base: ast.AST) -> bool:
    if isinstance(base, ast.Name):
        return base.id in ("Enum", "IntEnum", "StrEnum")
    if isinstance(base, ast.Attribute):
        return base.attr in ("Enum", "IntEnum", "StrEnum")
    return False


def _is_enum_class(node: ast.ClassDef) -> bool:
    return any(_is_base_enum(b) for b in node.bases)


def _check_or_node(node: ast.BoolOp, file_path: str) -> list[DeadlyDefaultFinding]:
    findings: list[DeadlyDefaultFinding] = []
    for right_val in node.values[1:]:
        if _is_suspicious_node(right_val):
            snippet = ast.unparse(node)
            left_name = ast.unparse(node.values[0])
            findings.append(
                DeadlyDefaultFinding(
                    file_path=file_path,
                    line=node.lineno,
                    rule_id=RULE_ID,
                    symbol=left_name,
                    what=f"Boolean OR fallback with suspicious literal (e.g. x or 'Default'): `{snippet}`",
                    why=DEADLY_DEFAULT_WHY,
                    how=_format_how(left_name, "str"),
                    code_snippet=snippet,
                    finding_type="BOOL_OR_FALLBACK",
                )
            )
    return findings


class DeadlyDefaultVisitor(ast.NodeVisitor):
    def __init__(self, file_path: str) -> None:
        self.file_path = file_path
        self.findings: list[DeadlyDefaultFinding] = []
        self.current_class: str = ""

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        prev_class = self.current_class
        self.current_class = node.name
        if not _is_enum_class(node):
            self._check_class_body(node)
        self.generic_visit(node)
        self.current_class = prev_class

    def _check_class_body(self, node: ast.ClassDef) -> None:
        for stmt in node.body:
            if isinstance(stmt, ast.AnnAssign):
                if finding := _check_class_ann_assign(stmt, node.name, self.file_path):
                    self.findings.append(finding)

    def visit_Call(self, node: ast.Call) -> None:
        if get_finding := _check_dict_get(node, self.file_path):
            self.findings.append(get_finding)
        if getattr_finding := _check_getattr(node, self.file_path):
            self.findings.append(getattr_finding)
        if parser_finding := _check_pillar_parser_call(node, self.file_path):
            self.findings.append(parser_finding)
        self.generic_visit(node)

    def visit_BoolOp(self, node: ast.BoolOp) -> None:
        if isinstance(node.op, ast.Or):
            self.findings.extend(_check_or_node(node, self.file_path))
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._check_func_node(node)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._check_func_node(node)
        self.generic_visit(node)

    def _check_func_node(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if name_finding := _check_function_def_name(node, self.file_path):
            self.findings.append(name_finding)
        self.findings.extend(_check_function_def_defaults(node, self.file_path))


def scan_source(source_text: str, file_path: str) -> list[DeadlyDefaultFinding]:
    try:
        tree = ast.parse(source_text, filename=file_path)
    except SyntaxError:
        tree = None
    if tree is None:
        return []
    visitor = DeadlyDefaultVisitor(file_path)
    visitor.visit(tree)
    visitor.findings.sort(key=lambda f: f.line)
    return visitor.findings


def _scan_file_safe(file_path: Path) -> list[DeadlyDefaultFinding]:
    try:
        source = file_path.read_text(encoding="utf-8")
    except OSError:
        source = ""
    if not source:
        return []
    return scan_source(source, str(file_path))


def _is_valid_py_file(p: Path) -> bool:
    return "__pycache__" not in p.parts and ".venv" not in p.parts and p.suffix == ".py"


def _collect_dir_py_files(target: Path) -> list[Path]:
    return [p for p in sorted(target.rglob("*.py")) if _is_valid_py_file(p)]


def _collect_py_files(target: Path) -> list[Path]:
    if not target.exists():
        return []
    if target.is_file():
        return [target] if _is_valid_py_file(target) else []
    return _collect_dir_py_files(target)


def _scan_directory_files(target_path: Path) -> list[str]:
    violations: list[str] = []
    for py_file in _collect_dir_py_files(target_path):
        findings = _scan_file_safe(py_file)
        violations.extend([f.format_diagnostic() for f in findings])
    return violations


def _check_path_on_disk(target_path: Path) -> list[str]:
    if not target_path.exists():
        return [f"Path not found: {target_path}"]
    if target_path.is_file():
        findings = _scan_file_safe(target_path)
        return [f.format_diagnostic() for f in findings]
    return _scan_directory_files(target_path)


def check_deadly_defaults(filepath: str | Path, source: str | None = None) -> list[str]:
    path_str = str(filepath)
    if source is not None:
        findings = scan_source(source, path_str)
        return [f.format_diagnostic() for f in findings]
    return _check_path_on_disk(Path(filepath))


def _tally_violations(violations: list[DeadlyDefaultFinding]) -> dict[str, int]:
    tally: dict[str, int] = {}
    for v in violations:
        tally[v.finding_type] = tally.get(v.finding_type, 0) + 1
    return tally


def scan_deadly_defaults(paths: list[str | Path]) -> DeadlyDefaultScanSummary:
    all_files: list[Path] = []
    errors: list[str] = []
    for p in paths:
        target = Path(p)
        if not target.exists():
            errors.append(f"Path not found: {p}")
            continue
        all_files.extend(_collect_py_files(target))

    unique_files = sorted(set(all_files))
    all_violations: list[DeadlyDefaultFinding] = []

    for py_file in unique_files:
        all_violations.extend(_scan_file_safe(py_file))

    return DeadlyDefaultScanSummary(
        scanned_files=len(unique_files),
        total_violations=len(all_violations),
        violations_by_type=_tally_violations(all_violations),
        violations=all_violations,
        errors=errors,
    )


def _print_report_body(summary: DeadlyDefaultScanSummary) -> None:
    if summary.total_violations == 0:
        print("✓ Zero synthetic Bazi chart defaults or silent fallbacks found.")
        return
    for v in summary.violations:
        print(f"\n{v.format_diagnostic()}")


def _print_report_summary(summary: DeadlyDefaultScanSummary) -> None:
    print("\n" + "-" * 80)
    print(f"Total Files Scanned    : {summary.scanned_files}")
    print(f"Total Violations Found : {summary.total_violations}")
    for ftype, count in sorted(summary.violations_by_type.items()):
        print(f"  - {ftype:<24}: {count}")
    if summary.errors:
        print("\nErrors:")
        for err in summary.errors:
            print(f"  ⚠️ {err}")


def print_report(summary: DeadlyDefaultScanSummary) -> None:
    print("=" * 80)
    print("AST SCANNER REPORT: DEADLY DEFAULTS & SILENT METAPHYSICAL FALLBACKS")
    print("=" * 80)
    _print_report_body(summary)
    _print_report_summary(summary)
    print("=" * 80)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan Python files for deadly synthetic defaults and silent fallbacks")
    parser.add_argument("paths", nargs="*", default=["src2/"], help="Files or directories to scan (default: src2/)")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    summary = scan_deadly_defaults(args.paths)
    print_report(summary)
    return 1 if summary.total_violations > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
