"""Unit tests for guard.rules.contracts (static AST call-site contract verification)."""

from __future__ import annotations

from pathlib import Path

import pytest

from guard.rules.base import DiagnosticFinding
from guard.rules.contracts import (
    DEFAULT_CONTRACTS,
    ModelContract,
    check_contracts,
    clear_schema_contracts_cache,
    discover_schema_contracts,
    get_discovered_contracts,
    scan_source,
)


def _assert_missing_field_meta(f: DiagnosticFinding, model_name: str, missing_field: str) -> None:
    assert f.rule_id == "MISSING_REQUIRED_FIELD"
    assert f.symbol == model_name
    assert missing_field in f.what


def _assert_missing_field_guidance(f: DiagnosticFinding) -> None:
    assert "Mandatory schema fields" in f.why
    assert "Pass required field(s)" in f.how


def _assert_missing_field_finding(f: DiagnosticFinding, model_name: str, missing_field: str) -> None:
    _assert_missing_field_meta(f, model_name, missing_field)
    _assert_missing_field_guidance(f)


def _assert_extra_key_meta(f: DiagnosticFinding, model_name: str, extra_key: str) -> None:
    assert f.rule_id == "FORBIDDEN_EXTRA_KEY"
    assert f.symbol == model_name
    assert extra_key in f.what


def _assert_extra_key_guidance(f: DiagnosticFinding) -> None:
    assert "extra='forbid'" in f.why
    assert "Remove forbidden field(s)" in f.how


def _assert_extra_key_finding(f: DiagnosticFinding, model_name: str, extra_key: str) -> None:
    _assert_extra_key_meta(f, model_name, extra_key)
    _assert_extra_key_guidance(f)


def test_valid_model_call_passes() -> None:
    """Verify valid model construction with all required fields produces 0 findings."""
    code = """
from pydantic import BaseModel

class TestProfile(BaseModel):
    profile_id: str
    day_master: str
    dm_element: str
    gender: str
    year_pillar: str
    month_pillar: str
    day_pillar: str
    hour_pillar: str
    favorable_elements: list[str]
    unfavorable_elements: list[str]
    neutral_elements: list[str]

profile = TestProfile(
    profile_id="test-id",
    day_master="Jia",
    dm_element="Wood",
    gender="Female",
    year_pillar="Jia Zi",
    month_pillar="Bing Yin",
    day_pillar="Jia Chen",
    hour_pillar="Wu Chen",
    favorable_elements=["Wood", "Fire"],
    unfavorable_elements=["Metal"],
    neutral_elements=["Water"],
)
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 0


def test_missing_required_field_flagged() -> None:
    """Verify constructor call missing required field produces MISSING_REQUIRED_FIELD finding."""
    code = """
from pydantic import BaseModel

class TestProfile(BaseModel):
    profile_id: str
    day_master: str
    dm_element: str
    gender: str
    year_pillar: str
    month_pillar: str
    day_pillar: str
    hour_pillar: str
    favorable_elements: list[str]
    unfavorable_elements: list[str]
    neutral_elements: list[str]

profile = TestProfile(
    profile_id="test-id",
    day_master="Jia",
    dm_element="Wood",
    gender="Female",
    year_pillar="Jia Zi",
    month_pillar="Bing Yin",
    hour_pillar="Wu Chen",
    favorable_elements=["Wood", "Fire"],
    unfavorable_elements=["Metal"],
    neutral_elements=["Water"],
)
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_missing_field_finding(findings[0], "TestProfile", "day_pillar")


def test_forbidden_extra_key_flagged() -> None:
    """Verify model call with unmapped extra key produces FORBIDDEN_EXTRA_KEY finding."""
    code = """
from src2.engine.pydantic_prompt_engine import PromptTemplateData

data = PromptTemplateData(
    system_prompt="chart_data",
    language="English",
)
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_extra_key_finding(findings[0], "PromptTemplateData", "language")


def test_to_user_profile_missing_required_field_in_dict() -> None:
    """Verify to_user_profile called with dict missing required fields is flagged."""
    code = """
from src2.engine.transformer import to_user_profile

profile = to_user_profile({
    "alias": "Francis",
    "gender": "M",
})
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_missing_field_finding(findings[0], "UserProfile", "day_pillar")


def test_to_chart_profile_extra_key_in_dict() -> None:
    """Verify to_chart_profile called with extra unmapped keys in dict is flagged."""
    code = """
from council.transformer import to_chart_profile

profile = to_chart_profile({
    "chart_id": "test-chart",
    "profile_id": "test-id",
    "gender": "Female",
    "solar_birth_date": "1984-02-04",
    "year_pillar": "Jia Zi",
    "month_pillar": "Bing Yin",
    "day_pillar": "Jia Chen",
    "hour_pillar": "Wu Chen",
    "favorable_elements": ["Wood"],
    "unfavorable_elements": ["Metal"],
    "neutral_elements": ["Water"],
    "non_existent_field": "invalid",
})
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_extra_key_finding(findings[0], "ChartProfile", "non_existent_field")


def _assert_custom_missing(f: DiagnosticFinding) -> None:
    assert f.rule_id == "MISSING_REQUIRED_FIELD"
    assert f.symbol == "OrderPayload"
    assert "amount" in f.what


def _assert_custom_extra(f: DiagnosticFinding) -> None:
    assert f.rule_id == "FORBIDDEN_EXTRA_KEY"
    assert f.symbol == "OrderPayload"
    assert "coupon" in f.what


def test_custom_in_file_model_contract() -> None:
    """Verify contracts checker extracts and validates models defined in the same AST."""
    code = """
from pydantic import BaseModel, ConfigDict, Field

class OrderPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str
    amount: float
    discount: float = 0.0

good = OrderPayload(order_id="123", amount=50.0)
missing = OrderPayload(order_id="123")
extra = OrderPayload(order_id="123", amount=50.0, coupon="SAVE10")
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 2
    _assert_custom_missing(findings[0])
    _assert_custom_extra(findings[1])


def test_model_validate_with_dict_literal() -> None:
    """Verify Model.model_validate({...}) is inspected for contract violations."""
    code = """
from src2.core.schemas.unified import UserProfile

profile = UserProfile.model_validate({
    "alias": "Alice",
    "gender": "F",
})
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_missing_field_finding(findings[0], "UserProfile", "day_pillar")


def _assert_bad_file_diagnostic(violation: str) -> None:
    assert "[FORBIDDEN_EXTRA_KEY] PromptTemplateData" in violation
    assert "• WHAT:" in violation
    assert "• WHY:" in violation
    assert "• HOW:" in violation


def test_file_scan_with_tmp_path(tmp_path: Path) -> None:
    """Verify check_contracts reads from disk and formats diagnostic strings."""
    clean_file = tmp_path / "clean_call.py"
    clean_file.write_text(
        "from src2.engine.pydantic_prompt_engine import PromptTemplateData\n\n"
        "data = PromptTemplateData(system_prompt='data')\n",
        encoding="utf-8",
    )
    violations = check_contracts(clean_file)
    assert len(violations) == 0

    bad_file = tmp_path / "bad_call.py"
    bad_file.write_text(
        "from src2.engine.pydantic_prompt_engine import PromptTemplateData\n\n"
        "data = PromptTemplateData(system_prompt='data', invalid_prop='bad')\n",
        encoding="utf-8",
    )
    bad_violations = check_contracts(bad_file)
    assert len(bad_violations) == 1
    _assert_bad_file_diagnostic(bad_violations[0])


def test_nonexistent_file_handling() -> None:
    """Verify check_contracts returns descriptive error for nonexistent files."""
    violations = check_contracts("nonexistent_path_contracts_123.py")
    assert len(violations) == 1
    assert "File not found" in violations[0]


def test_geju_validation_contract_positive() -> None:
    """Verify valid TestGeJu construction passes with 0 findings."""
    code = """
from pydantic import BaseModel

class TestGeJu(BaseModel):
    is_special_structure: bool
    dominant_element: str
    supporting_elements: list[str]
    counter_elements: list[str]
    supporting_percentage: float
    supporting_count: int
    counter_count: int
    seasonal_supported: bool
    reason: str
    void_branches: list[str]

validation = TestGeJu(
    is_special_structure=True,
    dominant_element="Wood",
    supporting_elements=["Wood", "Water"],
    counter_elements=["Metal"],
    supporting_percentage=0.75,
    supporting_count=5,
    counter_count=1,
    seasonal_supported=True,
    reason="Strong seasonal support",
    void_branches=["Zi", "Chou"],
)
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 0


def _assert_geju_missing(f: DiagnosticFinding) -> None:
    _assert_missing_field_finding(f, "TestGeJu", "is_special_structure")
    for key in ("reason", "supporting_elements", "counter_elements", "void_branches"):
        assert key in f.what


def test_geju_validation_contract_missing_fields() -> None:
    """Verify TestGeJu construction missing required fields is flagged."""
    code = """
from pydantic import BaseModel

class TestGeJu(BaseModel):
    is_special_structure: bool
    dominant_element: str
    supporting_elements: list[str]
    counter_elements: list[str]
    supporting_percentage: float
    supporting_count: int
    counter_count: int
    seasonal_supported: bool
    reason: str
    void_branches: list[str]

validation = TestGeJu(
    dominant_element="Wood",
    seasonal_supported=True,
)
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_geju_missing(findings[0])


def test_geju_validation_contract_extra_fields() -> None:
    """Verify TestGeJu construction with extra unmapped keys is flagged."""
    code = """
from pydantic import BaseModel

class TestGeJu(BaseModel):
    is_special_structure: bool
    dominant_element: str
    supporting_elements: list[str]
    counter_elements: list[str]
    supporting_percentage: float
    supporting_count: int
    counter_count: int
    seasonal_supported: bool
    reason: str
    void_branches: list[str]

validation = TestGeJu(
    is_special_structure=False,
    dominant_element="None",
    supporting_elements=[],
    counter_elements=[],
    supporting_percentage=0.0,
    supporting_count=0,
    counter_count=0,
    seasonal_supported=False,
    reason="None",
    void_branches=[],
    invalid_extra_key="extra_value",
)
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_extra_key_finding(findings[0], "TestGeJu", "invalid_extra_key")


def _assert_geju_discovered(contracts: dict[str, ModelContract]) -> None:
    assert "TestGeJu" in contracts
    assert "TestProfile" in contracts


def test_auto_discovery_and_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify automatic schema discovery indexes core schemas and caches results."""
    schema_file = tmp_path / "test_schemas.py"
    schema_file.write_text(
        "from pydantic import BaseModel\n\n"
        "class TestGeJu(BaseModel):\n"
        "    is_special_structure: bool\n"
        "    void_branches: list[str]\n\n"
        "class TestProfile(BaseModel):\n"
        "    profile_id: str\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("guard.rules.contracts.SCHEMAS_DIR", tmp_path)
    clear_schema_contracts_cache()
    contracts = get_discovered_contracts()
    _assert_geju_discovered(contracts)
    geju = contracts["TestGeJu"]
    assert "is_special_structure" in geju.required_fields
    assert "void_branches" in geju.required_fields
    cached = get_discovered_contracts()
    assert cached == contracts
    clear_schema_contracts_cache()


def test_discover_custom_schemas_dir(tmp_path: Path) -> None:
    """Verify discovering schemas from a custom directory."""
    schema_file = tmp_path / "custom_schema.py"
    schema_file.write_text(
        "from pydantic import BaseModel\n\nclass CustomOrder(BaseModel):\n    item_id: str\n    qty: int\n",
        encoding="utf-8",
    )
    contracts = discover_schema_contracts(tmp_path)
    assert "CustomOrder" in contracts
    assert contracts["CustomOrder"].required_fields == {"item_id", "qty"}


def test_default_contracts_retained() -> None:
    """Verify DEFAULT_CONTRACTS and adapters are present."""
    assert "UserProfileInput" in DEFAULT_CONTRACTS
    assert "UserProfile" in DEFAULT_CONTRACTS
    assert DEFAULT_CONTRACTS["UserProfileInput"].required_fields == {
        "day_pillar",
        "month_pillar",
        "year_pillar",
    }
