---
name: coding
description: 🛡️ Master Python engineering handbook for council. High-yield transformation recipes to pass the 11-step AST quality gate (Radon CC <= 5, nesting depth <= 3, 100% Pydantic extra="forbid", PEP 695 type aliases, zero Any, banned fallbacks) on the first try.
keywords: [coding, clean code, guardrails, radon, cc, cyclomatic complexity, kill-tries, pydantic, pep 695, ast, type alias, first pass]
---

# 🛡️ Council First-Pass Coding Handbook

> **CORE PHILOSOPHY: A CRASH IS VASTLY PREFERRED OVER A SILENT CALCULATION LIE.**
> LLMs naturally optimize for "not crashing" by swallowing errors and hallucinating defaults. In this deterministic engine, silent fallbacks corrupt outputs downstream.
> 1. **Fail Fast**: Catch errors at input boundaries before compute.
> 2. **Fail Loudly**: Full tracebacks; zero bare `except: pass` or empty model returns.
> 3. **Fail Cheaply**: Inexpensive Pydantic assertions before expensive operations.

---

## ⚡ The 5 Internet Habits vs. Council Invariants

Frontier LLMs fail our quality gates on the first try because open-source training data defaults to patterns strictly forbidden here:

| Internet / Standard LLM Habit | Council Invariant | Repository Quality Gate |
| :--- | :--- | :--- |
| `except Exception: return None` or `return Model()` | **BANNED**: Must log & re-raise or raise domain error | Gate 8 (`banned_fallbacks`) |
| Nested `if / elif / for / try` (depth > 3) | **BANNED**: Max AST nesting depth ≤ 3 | Gate 10 (`cc_nested`, Kill-Tries) |
| Functions with 6+ branching paths (CC ≥ 6) | **BANNED**: McCabe Cyclomatic Complexity ≤ 5 | Gate 10 (`cc_nested`, Radon) |
| `class Foo(BaseModel): pass` (plain) | **BANNED**: `model_config = ConfigDict(extra="forbid")` required | Gate 7 (`strict_schema`) |
| `from typing import TypeAlias; Foo: TypeAlias = ...` | **BANNED**: PEP 695 `type Foo = Bar` required | Gate 3 (`bad_style`, Ruff UP040) |
| `data: dict[str, Any]` | **BANNED**: Zero `Any` allowed; use concrete models | Gate 11 (`any_types`, 100% Pydantic) |
| `time.sleep()` / `requests.get()` in `async def` | **BANNED**: Must use non-blocking async primitives | Gate 4 (`async_blocking`) |

---

## 🍳 Recipe 1: The CC ≤ 5 & Depth ≤ 3 Flattener (Kill-Tries)

Radon McCabe Cyclomatic Complexity counts independent decision paths (`if`, `elif`, `for`, `while`, `except`, `and`, `or`). AST nesting depth counts indentation layers of control structures (`if`, `for`, `try`, `with`).

### Technique 1.1: Guard Clause Inversion (Early Return)
Flatten nested `if` trees into linear guards at the top:

```python
# ❌ BANNED: Nested depth = 4, CC = 6
def evaluate_pillar(stem: str, branch: str, season: str | None) -> str:
    if stem in HEAVENLY_STEMS:
        if branch in EARTHLY_BRANCHES:
            if season is not None:
                if season == "spring":
                    return "wood_strong"
                else:
                    return "normal"
            else:
                return "unknown_season"
        else:
            return "invalid_branch"
    return "invalid_stem"

# ✅ COMPLIANT: Depth = 1, CC <= 4
def evaluate_pillar(stem: str, branch: str, season: str | None) -> str:
    if stem not in HEAVENLY_STEMS:
        return "invalid_stem"
    if branch not in EARTHLY_BRANCHES:
        return "invalid_branch"
    if season is None:
        return "unknown_season"
    return "wood_strong" if season == "spring" else "normal"
```

### Technique 1.2: Dictionary Dispatch (Replaces `elif` ladders)
`if / elif / elif / elif` chains explode CC by +1 per branch. Replace with a frozen lookup map:

```python
# ❌ BANNED: CC = 7
def get_element_color(element: str) -> str:
    if element == "wood": return "green"
    elif element == "fire": return "red"
    elif element == "earth": return "yellow"
    elif element == "metal": return "white"
    elif element == "water": return "black"
    return "gray"

# ✅ COMPLIANT: CC = 1, Depth = 1
_ELEMENT_COLORS: Final[dict[str, str]] = {
    "wood": "green", "fire": "red", "earth": "yellow",
    "metal": "white", "water": "black",
}

def get_element_color(element: str) -> str:
    return _ELEMENT_COLORS.get(element, "gray")
```

### Technique 1.3: Private Helper Extraction
Whenever a loop contains a `try` block or an `if` condition, extract the loop body into a private single-responsibility helper:

```python
# ❌ BANNED: Depth = 4 (for -> try -> if -> action)
def process_records(records: list[RawRecord]) -> list[CleanRecord]:
    results = []
    for r in records:
        try:
            if r.is_valid:
                results.append(clean(r))
        except ValidationError:
            logger.warning("Dropped %s", r.id)
    return results

# ✅ COMPLIANT: Depth <= 2 across both functions
def _try_clean_record(r: RawRecord) -> CleanRecord | None:
    if not r.is_valid:
        return None
    try:
        return clean(r)
    except ValidationError:
        logger.warning("Dropped %s", r.id)
        return None

def process_records(records: list[RawRecord]) -> list[CleanRecord]:
    cleaned = (_try_clean_record(r) for r in records)
    return [r for r in cleaned if r is not None]
```

---

## 🍳 Recipe 2: The Mandatory 100% Pydantic Model Scaffold

Every data model must be an airtight Pydantic V2 model. **No raw dicts, no empty shells.**

```python
from pydantic import BaseModel, ConfigDict, Field

class DayMasterStrength(BaseModel):
    """Immutable strength evaluation result for a Day Master."""

    model_config = ConfigDict(
        extra="forbid",              # MANDATORY: extra="ignore" and extra="allow" are BANNED
        validate_assignment=True,
        frozen=True,                 # Encouraged for immutable calculation entities
    )

    day_master: str = Field(..., min_length=1, max_length=2, description="Heavenly Stem character")
    score: float = Field(..., ge=0.0, le=100.0, description="Raw strength score 0-100")
    is_strong: bool = Field(..., description="Calculated strength category")
    dominant_element: str = Field(..., min_length=1)

    # ❌ DEADLY DEFAULT BAN:
    # notes: str = "" <--- BANNED for mandatory calculation outputs
    # sub_eval: SubModel = Field(default_factory=SubModel) <--- BANNED (hides missing data)

    # ✅ PERMITTED: Truly optional metadata only
    audit_notes: str | None = None
```

### The Structured Output Pre-Validator Airlock
When receiving LLM outputs that might contain echoed prompt keys, wrap the target model with a `@model_validator(mode="before")` to discard extraneous wrapper envelopes without relaxing `extra="forbid"`:

```python
from pydantic import BaseModel, ConfigDict, model_validator

class ExtractedAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str
    recommendation: str

    @model_validator(mode="before")
    @classmethod
    def unwrap_envelopes(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        for key in ("data", "payload", "result", "output"):
            if key in data and isinstance(data[key], dict):
                return data[key]
        return data
```

---

## 🍳 Recipe 3: Python 3.14 PEP 695 Type Aliases

Python 3.14 deprecates and Ruff rule `UP040` strictly rejects `from typing import TypeAlias` or `X: TypeAlias = ...`. Always use the native `type` statement:

```python
# ❌ BANNED (Fails Ruff UP040)
from typing import TypeAlias
BranchScoreMap: TypeAlias = dict[str, float]
PillarTuple: TypeAlias = tuple[str, str]

# ✅ COMPLIANT (Python 3.14 PEP 695)
type BranchScoreMap = dict[str, float]
type PillarTuple = tuple[str, str]

# Generic Type Aliases with PEP 695:
type LookupResult[T] = dict[str, T]
```

---

## 🍳 Recipe 4: The Fail-Loud Exception Contract (No Banned Fallbacks)

Gate 8 mechanically flags any `except` block returning: `None`, `""`, `0`, `False`, `[]`, `{}`, or `Model()`.

```python
# ❌ BANNED (Gate 8 Violation - Silent Fallback Shell)
def calculate_geju(chart: BaziChart) -> GejuResult:
    try:
        return _resolve_geju(chart)
    except Exception:
        return None  # or return GejuResult() -> BANNED!

# ✅ COMPLIANT Pattern A: Log and re-raise (engine calculation failure)
def calculate_geju(chart: BaziChart) -> GejuResult:
    try:
        return _resolve_geju(chart)
    except MetaphysicsError:
        logger.error("Failed to resolve Ge Ju for chart: %s", chart.id)
        raise

# ✅ COMPLIANT Pattern B: Raise specific domain exception
class ChartCalculationError(RuntimeError):
    """Raised when astrological calculation inputs violate invariants."""

def calculate_geju(chart: BaziChart) -> GejuResult:
    try:
        return _resolve_geju(chart)
    except KeyError as exc:
        raise ChartCalculationError(f"Missing required pillar stem: {exc}") from exc

# ✅ COMPLIANT Pattern C: Explicit Result Union (Strict Type Contract)
type CalculationOutcome = CalculationSuccess | CalculationFailure

def safe_calculate(chart: BaziChart) -> CalculationOutcome:
    try:
        return CalculationSuccess(data=_resolve_geju(chart))
    except MetaphysicsError as exc:
        return CalculationFailure(reason=str(exc), code="INVALID_CHART")
```

---

## 🍳 Recipe 5: Zero-`Any` & Strict Typing Contract

`typing.Any` is strictly banned across all production code.

### 5.1 Replacing `dict[str, Any]`
```python
# ❌ BANNED
def parse_payload(raw: dict[str, Any]) -> UserProfile: ...

# ✅ COMPLIANT: Use concrete Pydantic model
def parse_payload(raw: RawPayloadModel) -> UserProfile: ...

# ✅ COMPLIANT: Or use TypedDict / concrete value unions
from typing import TypedDict

class ConfigPayload(TypedDict):
    endpoint: str
    timeout_ms: int
    debug_mode: bool
```

### 5.2 Replacing Generic `Any` with TypeVar / PEP 695 Generics
```python
# ❌ BANNED
def get_first_item(items: list[Any]) -> Any: ...

# ✅ COMPLIANT (PEP 695 generic function)
def get_first_item[T](items: list[T]) -> T:
    if not items:
        raise IndexError("Empty collection")
    return items[0]
```

### 5.3 Modern Collections Standard
Always import collection types from `collections.abc` rather than deprecated `typing`:
```python
# ❌ DEPRECATED
from typing import Dict, List, Set, Sequence

# ✅ COMPLIANT
from collections.abc import Callable, Mapping, Sequence
```

---

## 🍳 Recipe 6: Async Safety (Gate 4)

Synchronous blocking calls inside `async def` stall the event loop:

```python
# ❌ BANNED inside async def
async def fetch_user_forecast(user_id: int) -> Forecast:
    time.sleep(2)                        # BANNED: Stalls event loop
    res = requests.get("https://...")    # BANNED: Synchronous I/O
    subprocess.run(["ls"])               # BANNED: Synchronous process

# ✅ COMPLIANT
async def fetch_user_forecast(user_id: int) -> Forecast:
    await asyncio.sleep(2)
    async with httpx.AsyncClient() as client:
        res = await client.get("https://...")
    proc = await asyncio.create_subprocess_exec("ls")
    await proc.wait()
```

---

## 🍳 Recipe 7: Metaphysics Domain Whitelist Protocol (Council-Specific)

- **Calculation & Data Models**: MUST use genuine Chinese characters for core symbols when modeling domain entities.
- **Code Annotations & Documentation**: Docstrings, comments, log messages (`logger.info`), and variable names MUST remain in English.

```python
# ✅ COMPLIANT
class TenGodEvaluator:
    """Evaluates relative Ten God affinity based on Day Master polarity."""

    def map_god(self, dm: str, target: str) -> str:
        logger.info("Mapping Ten God for Day Master %s against %s", dm, target)
        return "正官"
```

---

## 📋 The 6-Second Pre-Write Mental Diff Checklist

Before invoking `clean_python`, `patch_file`, or `replace_function`, run this 6-second mental self-check:

1. [ ] **Nesting Check**: Is any block nested 4 levels deep? (If `for -> if -> try -> if`, extract a helper function).
2. [ ] **Complexity Check**: Does any function have more than 4 decision branches (`if/elif/for/while`)? (If yes, use a lookup dict or early returns).
3. [ ] **Pydantic Config**: Does every `BaseModel` have `model_config = ConfigDict(extra="forbid")`?
4. [ ] **Type Aliases**: Did I use `type Foo = Bar` instead of `TypeAlias`?
5. [ ] **Zero-Any**: Did I avoid `Any` completely?
6. [ ] **No Silent Fallback**: Does every `except` block re-raise or raise a domain error rather than returning `None`, `""`, or `0`?
7. [ ] **Verification**: Did I run native `guard({ filePath: "<file>" })` immediately after editing?
