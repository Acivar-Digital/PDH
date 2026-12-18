"""AST Scanner: Static Pydantic call-site contract verification rule."""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

from guard.rules.base import DiagnosticFinding

RULE_ID: Final[str] = "CONTRACTS"

CONTRACTS_WHY: Final[str] = (
    "Call sites creating or validating Pydantic models must fulfill the schema contract "
    "by supplying all required fields and omitting unmapped or forbidden extra keys."
)

CONTRACTS_HOW: Final[str] = (
    "1. Ensure all mandatory fields declared on the Pydantic schema are passed.\n"
    "2. Remove unrecognized keyword arguments when instantiating or validating models.\n"
    "3. Use transformer functions or explicit model schemas for ingress conversions."
)

KNOWN_PYDANTIC_BASES: Final[frozenset[str]] = frozenset(
    {
        "BaseModel",
        "RootModel",
        "GenericModel",
        "BaseSettings",
    }
)

IGNORED_MODEL_ATTRIBUTES: Final[frozenset[str]] = frozenset({"model_config"})

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent.parent
SCHEMAS_DIR: Final[Path] = PROJECT_ROOT / "src2" / "core" / "schemas"


class ModelContract(BaseModel):
    """Pydantic model contract definition for call-site verification."""

    model_config = ConfigDict(extra="forbid")

    name: str
    required_fields: set[str] = Field(default_factory=set)
    optional_fields: set[str] = Field(default_factory=set)


type ContractFinding = DiagnosticFinding


class ContractScanSummary(BaseModel):
    """Summary of contract scanning across targets."""

    model_config = ConfigDict(extra="forbid")

    scanned_files: int = 0
    total_violations: int = 0
    violations: list[ContractFinding] = Field(default_factory=list)


DEFAULT_CONTRACTS: Final[dict[str, ModelContract]] = {
    "ValidatedPillar": ModelContract(
        name="ValidatedPillar",
        required_fields={"stem", "branch"},
        optional_fields=set(),
    ),
    "Pillar": ModelContract(
        name="Pillar",
        required_fields={"stem", "branch"},
        optional_fields={"date"},
    ),
    "UserProfile": ModelContract(
        name="UserProfile",
        required_fields={
            "chart_id",
            "profile_id",
            "gender",
            "solar_birth_date",
            "year_pillar",
            "month_pillar",
            "day_pillar",
        },
        optional_fields={
            "solar_birth_time",
            "birth_city",
            "birth_longitude",
            "timezone_str",
            "hour_pillar",
            "da_yun_pillar",
            "da_yun_start_year",
            "months_into_dayun",
            "favorable_elements",
            "unfavorable_elements",
            "neutral_elements",
            "void_branches",
            "ge_ju_type",
            "dm_strength_type",
            "strength_profile",
            "domain_focus",
            "tailoring_context",
            "tailoring_concerns",
            "semantic_id",
            "mem0_user_id",
            "alias",
            "role",
            "schema_version",
            "ephemeris_version",
        },
    ),
    "UserProfileInput": ModelContract(
        name="UserProfile",
        required_fields={
            "day_pillar",
            "month_pillar",
            "year_pillar",
        },
        optional_fields={
            "chart_id",
            "solar_birth_date",
            "solar_birth_time",
            "birth_date",
            "void_branches",
            "favorable_elements",
            "unfavorable_elements",
            "neutral_elements",
            "profile_id",
            "semantic_id",
            "hour_pillar",
            "da_yun_pillar",
            "da_yun_start_year",
            "ge_ju_type",
            "alias",
            "gender",
            "day_master_strength",
            "day_stem_stream",
            "structure",
            "domain_focus",
            "relation_category",
            "sexuality_dynamic",
            "tailoring_context",
            "tailoring_concerns",
            "birth_city",
            "current_city",
            "timezone_str",
        },
    ),
    "ChartProfile": ModelContract(
        name="ChartProfile",
        required_fields={
            "chart_id",
            "profile_id",
            "gender",
            "solar_birth_date",
            "year_pillar",
            "month_pillar",
            "day_pillar",
        },
        optional_fields={
            "solar_birth_time",
            "birth_city",
            "birth_longitude",
            "timezone_str",
            "hour_pillar",
            "da_yun_pillar",
            "da_yun_start_year",
            "months_into_dayun",
            "favorable_elements",
            "unfavorable_elements",
            "neutral_elements",
            "void_branches",
            "ge_ju_type",
            "dm_strength_type",
            "strength_profile",
            "domain_focus",
            "tailoring_context",
            "tailoring_concerns",
            "semantic_id",
            "mem0_user_id",
            "alias",
            "role",
            "schema_version",
            "ephemeris_version",
        },
    ),
    "PromptTemplateData": ModelContract(
        name="PromptTemplateData",
        required_fields=set(),
        optional_fields={
            "system_instruction",
            "system_prompt",
            "user_prompt",
            "retries",
            "variables",
        },
    ),
    "TailoringState": ModelContract(
        name="TailoringState",
        required_fields=set(),
        optional_fields={
            "step",
            "career",
            "relationships",
            "wealth",
            "health",
            "health_concern",
            "skipped",
        },
    ),
    "SessionState": ModelContract(
        name="SessionState",
        required_fields=set(),
        optional_fields={
            "step",
            "profile_data",
            "tailoring",
        },
    ),
}

FACTORY_MODEL_MAP: Final[dict[str, str]] = {
    "to_user_profile": "UserProfileInput",
    "to_chart_profile": "ChartProfile",
}


def _get_base_name(base: ast.AST) -> str:
    if isinstance(base, ast.Name):
        return base.id
    if isinstance(base, ast.Attribute):
        return base.attr
    if isinstance(base, ast.Subscript):
        return _get_base_name(base.value)
    return ""


def _is_pydantic_class(node: ast.ClassDef) -> bool:
    for base in node.bases:
        base_name = _get_base_name(base)
        if base_name in KNOWN_PYDANTIC_BASES:
            return True
        if base_name.endswith(("Model", "Schema", "Result", "State", "Params", "Payload", "Request", "Response")):
            return True
    return False


def _has_ellipsis_arg(call: ast.Call) -> bool:
    return any(isinstance(a, ast.Constant) and a.value is ... for a in call.args)


def _has_default_kw(call: ast.Call) -> bool:
    return any(kw.arg in ("default", "default_factory") for kw in call.keywords)


def _is_field_call_required(call: ast.Call) -> bool:
    if _has_ellipsis_arg(call):
        return True
    if _has_default_kw(call):
        return False
    return not call.args


def _is_field_call(val: ast.AST | None) -> bool:
    return isinstance(val, ast.Call) and isinstance(val.func, ast.Name) and val.func.id == "Field"


def _is_ann_required(val: ast.AST | None) -> bool:
    if val is None:
        return True
    if _is_field_call(val) and isinstance(val, ast.Call):
        return _is_field_call_required(val)
    return False


def _extract_field_from_ann(stmt: ast.AnnAssign) -> tuple[str, bool] | None:
    if not isinstance(stmt.target, ast.Name):
        return None
    if stmt.target.id in IGNORED_MODEL_ATTRIBUTES or stmt.target.id.startswith("__"):
        return None
    return stmt.target.id, _is_ann_required(stmt.value)


def _record_ann_field(stmt: ast.AnnAssign, req: set[str], opt: set[str]) -> None:
    res = _extract_field_from_ann(stmt)
    if res is not None:
        name, is_req = res
        (req if is_req else opt).add(name)


def _populate_contract_fields(node: ast.ClassDef, req: set[str], opt: set[str]) -> None:
    for stmt in node.body:
        if isinstance(stmt, ast.AnnAssign):
            _record_ann_field(stmt, req, opt)


def _extract_contract_from_class(node: ast.ClassDef) -> ModelContract | None:
    if not _is_pydantic_class(node):
        return None
    req: set[str] = set()
    opt: set[str] = set()
    _populate_contract_fields(node, req, opt)
    return ModelContract(name=node.name, required_fields=req, optional_fields=opt)


_SCHEMA_CONTRACTS_CACHE: dict[str, ModelContract] | None = None


def extract_contracts_from_ast(tree: ast.AST) -> dict[str, ModelContract]:
    """Extract model contracts from all BaseModel classes in an AST."""
    contracts: dict[str, ModelContract] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            c = _extract_contract_from_class(node)
            if c is not None:
                contracts[c.name] = c
    return contracts


def _parse_source_tree(source: str, file_path: str) -> ast.AST | None:
    try:
        tree = ast.parse(source, filename=file_path)
    except SyntaxError:
        tree = None
    return tree


def _extract_contracts_from_source(source: str, file_path: str) -> dict[str, ModelContract]:
    tree = _parse_source_tree(source, file_path)
    if tree is None:
        return {}
    return extract_contracts_from_ast(tree)


def _scan_schema_file(path: Path) -> dict[str, ModelContract]:
    content, err = _read_file_safe(path)
    if err is not None or content is None:
        return {}
    return _extract_contracts_from_source(content, str(path))


def _is_valid_py_file(path: Path) -> bool:
    return path.is_file() and not path.name.startswith(".")


def _collect_schema_contracts(target_dir: Path) -> dict[str, ModelContract]:
    contracts: dict[str, ModelContract] = {}
    for p in sorted(target_dir.glob("*.py")):
        if _is_valid_py_file(p):
            contracts.update(_scan_schema_file(p))
    return contracts


def discover_schema_contracts(schemas_dir: Path | None = None) -> dict[str, ModelContract]:
    """Scan all .py files in schemas directory and extract ModelContract definitions."""
    target = schemas_dir or SCHEMAS_DIR
    if not target.is_dir():
        return {}
    return _collect_schema_contracts(target)


def get_discovered_contracts(schemas_dir: Path | None = None) -> dict[str, ModelContract]:
    """Get discovered schema contracts, using cache when default schemas_dir is used."""
    global _SCHEMA_CONTRACTS_CACHE
    if schemas_dir is not None and schemas_dir != SCHEMAS_DIR:
        return discover_schema_contracts(schemas_dir)
    if _SCHEMA_CONTRACTS_CACHE is None:
        _SCHEMA_CONTRACTS_CACHE = discover_schema_contracts(SCHEMAS_DIR)
    return dict(_SCHEMA_CONTRACTS_CACHE)


def clear_schema_contracts_cache() -> None:
    """Clear the cached schema contracts."""
    global _SCHEMA_CONTRACTS_CACHE
    _SCHEMA_CONTRACTS_CACHE = None


def _check_py_target(target: Path) -> Path | None:
    if target.with_suffix(".py").is_file():
        return target.with_suffix(".py")
    init_file = target / "__init__.py"
    return init_file if init_file.is_file() else None


def _resolve_relative_import(node: ast.ImportFrom, current_file: Path) -> Path | None:
    base_dir = current_file.parents[node.level - 1]
    target = base_dir / node.module.replace(".", "/") if node.module else base_dir
    return _check_py_target(target)


def _resolve_absolute_import(module: str) -> Path | None:
    target = PROJECT_ROOT / module.replace(".", "/")
    return _check_py_target(target)


def _resolve_import_path(node: ast.ImportFrom, current_file: Path) -> Path | None:
    """Resolve file path for a relative or local import."""
    if node.level > 0:
        return _resolve_relative_import(node, current_file)
    if node.module:
        return _resolve_absolute_import(node.module)
    return None


def _extract_imported_alias(
    alias: ast.alias,
    file_contracts: dict[str, ModelContract],
    out: dict[str, ModelContract],
) -> None:
    if alias.name in file_contracts:
        c = file_contracts[alias.name]
        as_name = alias.asname or alias.name
        out[as_name] = ModelContract(
            name=as_name,
            required_fields=c.required_fields,
            optional_fields=c.optional_fields,
        )


def _process_import_node(
    node: ast.ImportFrom,
    current_file: Path,
    out: dict[str, ModelContract],
) -> None:
    target_path = _resolve_import_path(node, current_file)
    if target_path is None or not target_path.is_file():
        return
    file_contracts = _scan_schema_file(target_path)
    for alias in node.names:
        _extract_imported_alias(alias, file_contracts, out)


def _resolve_imported_contracts(tree: ast.AST, current_file: Path) -> dict[str, ModelContract]:
    """Resolve model contracts from explicitly imported local modules."""
    imported_contracts: dict[str, ModelContract] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            _process_import_node(node, current_file, imported_contracts)
    return imported_contracts


def _extract_in_file_contracts(tree: ast.AST, file_path: str = "") -> dict[str, ModelContract]:
    contracts = dict(DEFAULT_CONTRACTS)
    contracts.update(get_discovered_contracts())
    if file_path:
        curr = Path(file_path).resolve()
        if curr.is_file():
            contracts.update(_resolve_imported_contracts(tree, curr))
    contracts.update(extract_contracts_from_ast(tree))
    return contracts


def _extract_dict_keys(node: ast.Dict) -> set[str]:
    keys: set[str] = set()
    for k in node.keys:
        if isinstance(k, ast.Constant) and isinstance(k.value, str):
            keys.add(k.value)
    return keys


def _resolve_factory_call(node: ast.Call, func_name: str) -> tuple[str | None, set[str] | None]:
    model = FACTORY_MODEL_MAP[func_name]
    if node.args and isinstance(node.args[0], ast.Dict):
        return model, _extract_dict_keys(node.args[0])
    return None, None


def _has_dynamic_kwargs(node: ast.Call) -> bool:
    return any(kw.arg is None and not isinstance(kw.value, ast.Dict) for kw in node.keywords)


def _extract_dict_kwarg_keys(kw: ast.keyword) -> set[str]:
    if kw.arg is None and isinstance(kw.value, ast.Dict):
        return _extract_dict_keys(kw.value)
    return set()


def _collect_call_keys(node: ast.Call) -> set[str]:
    keys = {kw.arg for kw in node.keywords if kw.arg is not None}
    for kw in node.keywords:
        keys.update(_extract_dict_kwarg_keys(kw))
    return keys


def _resolve_direct_model_call(node: ast.Call, func_name: str) -> tuple[str | None, set[str] | None]:
    if _has_dynamic_kwargs(node):
        return None, None
    return func_name, _collect_call_keys(node)


def _resolve_name_target(
    node: ast.Call,
    func_name: str,
    contracts: dict[str, ModelContract],
) -> tuple[str | None, set[str] | None]:
    if func_name in FACTORY_MODEL_MAP:
        return _resolve_factory_call(node, func_name)
    if func_name in contracts:
        return _resolve_direct_model_call(node, func_name)
    return None, None


def _extract_model_name_from_attr(func_node: ast.AST) -> str | None:
    if isinstance(func_node, ast.Attribute) and func_node.attr == "model_validate":
        if isinstance(func_node.value, ast.Name):
            return func_node.value.id
    return None


def _extract_first_dict_arg(node: ast.Call) -> set[str] | None:
    if node.args and isinstance(node.args[0], ast.Dict):
        return _extract_dict_keys(node.args[0])
    return None


def _resolve_attr_target(
    node: ast.Call,
    contracts: dict[str, ModelContract],
) -> tuple[str | None, set[str] | None]:
    model = _extract_model_name_from_attr(node.func)
    if model is None or model not in contracts:
        return None, None
    keys = _extract_first_dict_arg(node)
    if keys is None:
        return None, None
    return model, keys


def _resolve_call_target(
    node: ast.Call,
    contracts: dict[str, ModelContract],
) -> tuple[str | None, set[str] | None]:
    if isinstance(node.func, ast.Name):
        return _resolve_name_target(node, node.func.id, contracts)
    if isinstance(node.func, ast.Attribute):
        return _resolve_attr_target(node, contracts)
    return None, None


def _get_call_snippet(node: ast.Call, source_lines: list[str] | None) -> str | None:
    if not source_lines:
        return None
    idx = node.lineno - 1
    if 0 <= idx < len(source_lines):
        return source_lines[idx].strip()
    return None


def _create_missing_finding(
    node: ast.Call,
    model_name: str,
    missing: set[str],
    file_path: str,
    source_lines: list[str] | None,
) -> ContractFinding:
    return DiagnosticFinding(
        file_path=file_path,
        line=node.lineno,
        rule_id="MISSING_REQUIRED_FIELD",
        symbol=model_name,
        what=f"Missing mandatory field(s) for '{model_name}': {', '.join(sorted(missing))}",
        why="Mandatory schema fields must be provided when constructing or validating models.",
        how="Pass required field(s) explicitly in the call.",
        code_snippet=_get_call_snippet(node, source_lines),
    )


def _create_extra_finding(
    node: ast.Call,
    model_name: str,
    extra: set[str],
    file_path: str,
    source_lines: list[str] | None,
) -> ContractFinding:
    return DiagnosticFinding(
        file_path=file_path,
        line=node.lineno,
        rule_id="FORBIDDEN_EXTRA_KEY",
        symbol=model_name,
        what=f"Forbidden extra field(s) for '{model_name}': {', '.join(sorted(extra))}",
        why="Model schema specifies extra='forbid' and cannot accept unmapped keys.",
        how="Remove forbidden field(s) from the call or model input.",
        code_snippet=_get_call_snippet(node, source_lines),
    )


def _check_call_contract(
    node: ast.Call,
    model_name: str,
    provided: set[str],
    contract: ModelContract,
    file_path: str,
    source_lines: list[str] | None,
) -> list[ContractFinding]:
    missing = contract.required_fields - provided
    allowed = contract.required_fields | contract.optional_fields
    extra = provided - allowed
    findings: list[ContractFinding] = []
    if missing:
        findings.append(_create_missing_finding(node, model_name, missing, file_path, source_lines))
    if extra:
        findings.append(_create_extra_finding(node, model_name, extra, file_path, source_lines))
    return findings


def _scan_call_node(
    node: ast.Call,
    contracts: dict[str, ModelContract],
    file_path: str,
    source_lines: list[str] | None,
) -> list[ContractFinding]:
    model_name, provided = _resolve_call_target(node, contracts)
    if model_name is None or provided is None:
        return []
    contract = contracts.get(model_name)
    if contract is None:
        return []
    return _check_call_contract(node, contract.name, provided, contract, file_path, source_lines)


def _collect_call_findings(
    tree: ast.AST,
    contracts: dict[str, ModelContract],
    file_path: str,
    source_lines: list[str] | None,
) -> list[ContractFinding]:
    findings: list[ContractFinding] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            findings.extend(_scan_call_node(node, contracts, file_path, source_lines))
    return findings


def scan_source(source_text: str, file_path: str) -> list[ContractFinding]:
    """Parse source code and return contract findings."""
    try:
        tree = ast.parse(source_text, filename=file_path)
    except SyntaxError:
        tree = None
    if tree is None:
        return []
    source_lines = source_text.splitlines()
    contracts = _extract_in_file_contracts(tree, file_path=file_path)
    findings = _collect_call_findings(tree, contracts, file_path, source_lines)
    findings.sort(key=lambda f: f.line)
    return findings


def _read_file_safe(path: Path) -> tuple[str | None, str | None]:
    try:
        content = path.read_text(encoding="utf-8")
        err = None
    except (OSError, UnicodeDecodeError) as exc:
        content = None
        err = f"Read error: {exc}"
    return content, err


def _scan_file(path: Path) -> list[ContractFinding]:
    src, err = _read_file_safe(path)
    if err is not None or src is None:
        return []
    return scan_source(src, str(path))


def _scan_dir(dir_path: Path) -> list[ContractFinding]:
    findings: list[ContractFinding] = []
    for p in sorted(dir_path.rglob("*.py")):
        if p.is_file() and not p.name.startswith("."):
            findings.extend(_scan_file(p))
    return findings


def _scan_target(target: Path) -> list[ContractFinding]:
    if target.is_dir():
        return _scan_dir(target)
    return _scan_file(target)


def _check_source_contracts(source: str, filepath: str) -> list[str]:
    findings = scan_source(source, filepath)
    return [f.format_diagnostic() for f in findings]


def _check_path_contracts(filepath: str | Path) -> list[str]:
    p = Path(filepath)
    if not p.exists():
        return [f"File not found: {filepath}"]
    if not p.is_file() and not p.is_dir():
        return [f"File not found: {filepath}"]
    findings = _scan_target(p)
    return [f.format_diagnostic() for f in findings]


def check_contracts(filepath: str | Path, source: str | None = None) -> list[str]:
    """Scan file or directory for Pydantic call-site contract violations."""
    if source is not None:
        return _check_source_contracts(source, str(filepath))
    return _check_path_contracts(filepath)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for contracts rule scanner."""
    parser = argparse.ArgumentParser(description="Scan for Pydantic call-site contract violations")
    parser.add_argument("paths", nargs="*", default=["src2"], help="Files or directories to scan")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    all_violations: list[str] = []
    for p in args.paths:
        all_violations.extend(check_contracts(p))

    for v in all_violations:
        print(v)
    return 1 if all_violations else 0


if __name__ == "__main__":
    sys.exit(main())
