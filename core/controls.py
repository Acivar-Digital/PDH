"""Controls module for LiteRouter inference gateway and model management.

Patterned after baziforecaster/admin/controls/controls.py:
- Strongly-typed controls and provider registry
- Pre-instantiated models with ModelSettings
- Centralized ControlSheetSchema and CONTROL_SHEET singleton
- Logfire observability configuration with token management
"""

import logging

import httpx
import logfire
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.profiles.openai import OpenAIModelProfile
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.settings import ModelSettings

from core.config import settings

logger = logging.getLogger(__name__)

# =====================================================================
# 1. LOGFIRE OBSERVABILITY INITIALIZATION
# =====================================================================
LOGFIRE_API_KEY = settings.LOGFIRE_TOKEN

try:
    logfire.configure(
        token=LOGFIRE_API_KEY,
        service_name=settings.LOGFIRE_SERVICE_NAME,
        send_to_logfire="if-token-present" if settings.LOGFIRE_SEND_TO_LOGFIRE else False,
        console=False,
    )
    logfire.instrument_pydantic_ai()
    logfire.instrument_httpx()
except Exception as exc:
    logger.warning("Logfire initialization warning: %s", exc)

# =====================================================================
# 2. HTTP CLIENT & PROVIDER REGISTRY
# =====================================================================
http_client = httpx.AsyncClient(
    limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
    timeout=120.0,
)

PROVIDERS: dict[str, OpenAIProvider] = {
    "antigravity_manager": OpenAIProvider(
        base_url=settings.ANTIGRAVITY_MANAGER_URL,
        api_key=settings.ANTIGRAVITY_MANAGER_KEY,
    ),
    "antigravity": OpenAIProvider(
        base_url=settings.ANTIGRAVITY_MANAGER_URL,
        api_key=settings.ANTIGRAVITY_MANAGER_KEY,
    ),
    "literouter": OpenAIProvider(
        base_url=settings.LITEROUTER_BASE_URL,
        api_key=settings.LITEROUTER_API_KEY,
    ),
}


def get_provider(provider_name: str = "antigravity_manager") -> OpenAIProvider:
    """Retrieve an initialized OpenAI-compatible provider."""
    provider = PROVIDERS.get(provider_name)
    if not provider:
        raise ValueError(f"Provider '{provider_name}' not recognized. Available: {list(PROVIDERS.keys())}")
    return provider


# =====================================================================
# 3. MODELS INSTANTIATION (Patterned after BaziForecaster controls.py)
# =====================================================================
# Primary Antigravity Manager Models
gemini_flash_low = OpenAIChatModel(
    "gemini-3.8-flash-low",
    provider=PROVIDERS["antigravity_manager"],
    settings=ModelSettings(temperature=0.7, max_tokens=16000),
    profile=OpenAIModelProfile(openai_supports_tool_choice_required=False),
)

gemini_flash = gemini_flash_low
web_search_model = gemini_flash

gemini_flash_high = OpenAIChatModel(
    "gemini-3.8-flash-high",
    provider=PROVIDERS["antigravity_manager"],
    settings=ModelSettings(temperature=0.7, max_tokens=16000),
    profile=OpenAIModelProfile(openai_supports_tool_choice_required=False),
)

claude_sonnet_antigravity = OpenAIChatModel(
    "claude-sonnet-4-6",
    provider=PROVIDERS["antigravity_manager"],
    settings=ModelSettings(temperature=0.5, max_tokens=16000),
    profile=OpenAIModelProfile(openai_supports_tool_choice_required=False),
)

# LiteRouter Gateway Models (Alternative inference pool)
gemini_2_5_pro = OpenAIChatModel(
    "gemini-2.5-pro",
    provider=PROVIDERS["literouter"],
    settings=ModelSettings(temperature=0.7, max_tokens=16000),
    profile=OpenAIModelProfile(openai_supports_tool_choice_required=False),
)

gemini_2_5_flash = OpenAIChatModel(
    "gemini-2.5-flash",
    provider=PROVIDERS["literouter"],
    settings=ModelSettings(temperature=0.7, max_tokens=16000),
    profile=OpenAIModelProfile(openai_supports_tool_choice_required=False),
)

claude_3_7_sonnet = OpenAIChatModel(
    "claude-3-7-sonnet",
    provider=PROVIDERS["literouter"],
    settings=ModelSettings(temperature=0.5, max_tokens=16000),
    profile=OpenAIModelProfile(openai_supports_tool_choice_required=False),
)


# =====================================================================
# 4. CONTROL SHEET (Single source of truth for agent model bindings)
# =====================================================================
TELEGRAM_BOT_TOKEN: str = settings.TELEGRAM_BOT_TOKEN
TELEGRAM_GROUP_CHAT_URL: str = settings.TELEGRAM_GROUP_CHAT_URL
TELEGRAM_WEBHOOK_URL: str = settings.TELEGRAM_WEBHOOK_URL
TELEGRAM_WEBHOOK_SECRET: str = settings.TELEGRAM_WEBHOOK_SECRET
CLOUDFLARE_TUNNEL_ID: str = settings.CLOUDFLARE_TUNNEL_ID
CLOUDFLARE_TUNNEL_TOKEN: str = settings.CLOUDFLARE_TUNNEL_TOKEN
ALLOWED_CHAT_IDS: list[int] = (
    [int(x) for x in settings.ALLOWED_CHAT_IDS] if isinstance(settings.ALLOWED_CHAT_IDS, list) else []
)


class ControlSheetSchema(BaseModel):
    """Centralized model allocations for council agent roles."""

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    telegram_bot_token: str = Field(
        default=TELEGRAM_BOT_TOKEN,
        description="Active Telegram bot token",
    )
    telegram_group_chat_url: str = Field(
        default=TELEGRAM_GROUP_CHAT_URL,
        description="Active Telegram group chat invite URL",
    )
    telegram_webhook_secret: str = Field(
        default=TELEGRAM_WEBHOOK_SECRET,
        description="Active Telegram webhook secret token",
    )
    allowed_chat_ids: list[int] = Field(
        default_factory=lambda: list(ALLOWED_CHAT_IDS),
        description="Whitelisted Telegram chat IDs allowed to interact with Council",
    )
    cloudflare_tunnel_id: str = Field(
        default=CLOUDFLARE_TUNNEL_ID,
        description="Active Cloudflare Tunnel UUID",
    )
    cloudflare_tunnel_token: str = Field(
        default=CLOUDFLARE_TUNNEL_TOKEN,
        description="Active Cloudflare Tunnel token",
    )
    # Model facades (simply swap object reference here to reassign personas)
    creator_model: OpenAIChatModel = Field(
        default_factory=lambda: gemini_flash_low,
        description="Model assigned to the Creator / Proposer persona",
    )
    contrarian_model: OpenAIChatModel = Field(
        default_factory=lambda: gemini_flash_low,
        description="Model assigned to the Contrarian / Adversary persona",
    )
    synthesizer_model: OpenAIChatModel = Field(
        default_factory=lambda: gemini_flash_low,
        description="Model assigned to the Synthesizer / Consensus persona",
    )
    default_model: OpenAIChatModel = Field(
        default_factory=lambda: gemini_flash_low,
        description="Default fallback model for utility tasks",
    )
    web_search_model: OpenAIChatModel = Field(
        default_factory=lambda: gemini_flash,
        description="Model assigned to the Web Search grounding tool and query specialist",
    )


# ---------------------------------------------------------------------
# Role-to-Model Facade Mapping Dictionary
# Patterned after baziforecaster _CONTROL_SHEET_DICT:
# To swap a model, change the target model variable right here.
# Zero changes required in business logic / agent scripts.
# ---------------------------------------------------------------------
CONTROL_SHEET = ControlSheetSchema(
    creator_model=gemini_flash_low,
    contrarian_model=gemini_flash_low,
    synthesizer_model=gemini_flash_low,
    default_model=gemini_flash_low,
    web_search_model=gemini_flash,
    telegram_bot_token=TELEGRAM_BOT_TOKEN,
    telegram_group_chat_url=TELEGRAM_GROUP_CHAT_URL,
    telegram_webhook_secret=TELEGRAM_WEBHOOK_SECRET,
    allowed_chat_ids=ALLOWED_CHAT_IDS,
    cloudflare_tunnel_id=CLOUDFLARE_TUNNEL_ID,
    cloudflare_tunnel_token=CLOUDFLARE_TUNNEL_TOKEN,
)

_CONTROL_SHEET_DICT: dict[str, object] = {
    "creator_model": CONTROL_SHEET.creator_model,
    "contrarian_model": CONTROL_SHEET.contrarian_model,
    "synthesizer_model": CONTROL_SHEET.synthesizer_model,
    "default_model": CONTROL_SHEET.default_model,
    "web_search_model": CONTROL_SHEET.web_search_model,
    "telegram_bot_token": CONTROL_SHEET.telegram_bot_token,
    "telegram_group_chat_url": CONTROL_SHEET.telegram_group_chat_url,
    "telegram_webhook_secret": CONTROL_SHEET.telegram_webhook_secret,
    "allowed_chat_ids": CONTROL_SHEET.allowed_chat_ids,
    "cloudflare_tunnel_id": CONTROL_SHEET.cloudflare_tunnel_id,
    "cloudflare_tunnel_token": CONTROL_SHEET.cloudflare_tunnel_token,
}


# =====================================================================
# 5. MODEL RESOLVER FACTORY
# =====================================================================
def get_model(
    model_name: str,
    provider_name: str = "antigravity_manager",
    *,
    settings: ModelSettings | None = None,
    profile: OpenAIModelProfile | None = None,
) -> OpenAIChatModel:
    """Factory returning an OpenAIChatModel instance.

    Resolves direct model IDs, settings aliases (e.g. 'MODEL_CREATOR'),
    or control sheet roles (e.g. 'creator_model', 'contrarian_model', 'synthesizer_model').
    """
    # 1. Map known persona aliases to control sheet facade roles
    alias_map: dict[str, str] = {
        "MODEL_CREATOR": "creator_model",
        "MODEL_CONTRARIAN": "contrarian_model",
        "MODEL_SYNTHESIZER": "synthesizer_model",
        "MODEL_WEB_SEARCH": "web_search_model",
        "creator": "creator_model",
        "contrarian": "contrarian_model",
        "synthesizer": "synthesizer_model",
        "web_search": "web_search_model",
    }
    role = alias_map.get(model_name, model_name)

    # 2. Check if model_name matches a control sheet role facade
    if hasattr(CONTROL_SHEET, role):
        return getattr(CONTROL_SHEET, role)

    # 3. Check if model_name is an environment setting alias
    resolved_name = getattr(settings, model_name, model_name)

    # 4. Check known pre-instantiated models
    known_models: dict[str, OpenAIChatModel] = {
        "gemini_flash": gemini_flash,
        "gemini_flash_low": gemini_flash_low,
        "gemini-3.8-flash-low": gemini_flash_low,
        "gemini-3.8-flash-high": gemini_flash_high,
        "claude-sonnet-4-6": claude_sonnet_antigravity,
        "gemini-2.5-pro": gemini_2_5_pro,
        "gemini-2.5-flash": gemini_2_5_flash,
        "claude-3-7-sonnet": claude_3_7_sonnet,
        "web_search_model": web_search_model,
    }
    if resolved_name in known_models and settings is None and profile is None:
        return known_models[resolved_name]

    # 5. Dynamic instantiation with requested provider
    provider = get_provider(provider_name)
    return OpenAIChatModel(
        model_name=resolved_name,
        provider=provider,
        settings=settings,
        profile=profile,
    )


# =====================================================================
# 6. TOKEN POLICY & CONTEXT BUDGETS (Central cost/context ceilings)
# =====================================================================
# Additive central policy only. Consumers (telemetry/telegram/dag) are
# rewired in Batch2; today they keep their local literals so behavior
# is unchanged. Defaults mirror today's live values:
# prompt 0.50 USD/M (telemetry), completion 1.50 USD/M (standard),
# max_tokens 16000 (ModelSettings), chunk 4000 (telegram), timeout
# 120s (http_client). History/reserve split the 16k window
# (8000 history + 2000 reserve, 6000 headroom for the live turn).
class ContextBudgets(BaseModel):
    """Token window ceilings shared by memory, chunking, and timeouts."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True, frozen=True)

    max_tokens: int = Field(default=16000, gt=0, description="Per-request model token ceiling")
    max_history_tokens: int = Field(default=8000, ge=0, description="History window token budget")
    reserve_tokens: int = Field(default=2000, ge=0, description="Reserved headroom for the live turn")
    chunk_ceiling: int = Field(default=4000, gt=0, description="Telegram message chunk ceiling in chars")
    timeout_s: float = Field(default=120.0, gt=0.0, description="Inference HTTP timeout in seconds")

    @model_validator(mode="after")
    def _check_budget_sum(self) -> "ContextBudgets":
        if self.max_history_tokens + self.reserve_tokens > self.max_tokens:
            raise ValueError("max_history_tokens + reserve_tokens must fit within max_tokens")
        return self


class TokenPolicy(BaseModel):
    """Central inference cost rates plus context budget ceilings."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True, frozen=True)

    prompt_rate_per_m: float = Field(default=0.50, ge=0.0, description="Prompt USD per million tokens")
    completion_rate_per_m: float = Field(default=1.50, ge=0.0, description="Completion USD per million tokens")
    max_tokens: int = Field(default=16000, gt=0, description="Per-request model token ceiling")
    max_history_tokens: int = Field(default=8000, ge=0, description="History window token budget")
    reserve_tokens: int = Field(default=2000, ge=0, description="Reserved headroom for the live turn")
    chunk_ceiling: int = Field(default=4000, gt=0, description="Telegram message chunk ceiling in chars")
    timeout_s: float = Field(default=120.0, gt=0.0, description="Inference HTTP timeout in seconds")

    @model_validator(mode="after")
    def _check_budget_sum(self) -> "TokenPolicy":
        if self.max_history_tokens + self.reserve_tokens > self.max_tokens:
            raise ValueError("max_history_tokens + reserve_tokens must fit within max_tokens")
        return self

    def to_context_budgets(self) -> ContextBudgets:
        """Project the budget subset as a standalone ContextBudgets value."""
        return ContextBudgets(
            max_tokens=self.max_tokens,
            max_history_tokens=self.max_history_tokens,
            reserve_tokens=self.reserve_tokens,
            chunk_ceiling=self.chunk_ceiling,
            timeout_s=self.timeout_s,
        )


TOKEN_POLICY: TokenPolicy = TokenPolicy()

CONTEXT_BUDGETS: ContextBudgets = ContextBudgets()


def get_token_policy() -> TokenPolicy:
    """Return the process-wide TokenPolicy singleton."""
    return TOKEN_POLICY


def get_context_budgets() -> ContextBudgets:
    """Return the process-wide ContextBudgets singleton."""
    return CONTEXT_BUDGETS
