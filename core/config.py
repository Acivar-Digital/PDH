"""Configuration module for Pydantic Telegram Council.

Handles environment settings, model definitions, and persona loading.
"""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _parse_chat_ids_str(v: str) -> list[int]:
    """Parse comma-separated string of chat IDs."""
    result: list[int] = []
    for item in v.split(","):
        cleaned = item.strip()
        if cleaned:
            result.append(int(cleaned))
    return result


def _parse_single_chat_id(item: object) -> int:
    """Convert a single chat ID item into an integer."""
    if isinstance(item, (int, str)):
        return int(item)
    raise ValueError(f"Invalid chat ID item: {item}")


def _parse_chat_ids_sequence(v: list[object] | tuple[object, ...] | set[object]) -> list[int]:
    """Convert an iterable of chat IDs into a list of integers."""
    return [_parse_single_chat_id(item) for item in v]


def _parse_container_chat_ids(v: object) -> list[int]:
    """Parse string or sequence container into integer chat IDs."""
    if isinstance(v, str):
        return _parse_chat_ids_str(v)
    if isinstance(v, (list, tuple, set)):
        return _parse_chat_ids_sequence(v)
    raise ValueError(f"Invalid format for ALLOWED_CHAT_IDS: {v}")


def _parse_allowed_chat_ids(v: object) -> list[int]:
    """Parse ALLOWED_CHAT_IDS input into a list of integers."""
    if v is None or v == "":
        return []
    if isinstance(v, int):
        return [v]
    return _parse_container_chat_ids(v)


class Settings(BaseSettings):
    """Strongly-typed application settings loaded from environment or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Telegram Bot Configuration
    TELEGRAM_BOT_TOKEN: str = Field(
        default="",
        validation_alias="TELEGRAM_BOT_TOKEN",
    )
    TELEGRAM_GROUP_CHAT_URL: str = Field(
        default="",
        validation_alias="TELEGRAM_GROUP_CHAT_URL",
    )
    ALLOWED_CHAT_IDS: list[int] | list[str] | str | int | None = Field(
        default_factory=list,
        validation_alias="ALLOWED_CHAT_IDS",
    )
    TELEGRAM_WEBHOOK_URL: str = Field(
        default="",
        validation_alias="TELEGRAM_WEBHOOK_URL",
    )
    TELEGRAM_WEBHOOK_SECRET: str = Field(
        default="",
        validation_alias="TELEGRAM_WEBHOOK_SECRET",
    )

    # Cloudflare Tunnel Configuration
    CLOUDFLARE_TUNNEL_ID: str = Field(
        default="",
        validation_alias="CLOUDFLARE_TUNNEL_ID",
    )
    CLOUDFLARE_TUNNEL_TOKEN: str = Field(
        default="",
        validation_alias="CLOUDFLARE_TUNNEL_TOKEN",
    )

    # LiteRouter & Antigravity Inference Gateways
    LITEROUTER_BASE_URL: str = "http://localhost:7766/v1"
    LITEROUTER_API_KEY: str = Field(
        default="",
        validation_alias="LITEROUTER_API_KEY",
    )
    LITEROUTER_SEARCH_URL: str = Field(
        default="http://localhost:7766/v1beta/models/gemini-3.5-flash-lite:generateContent",
        validation_alias="LITEROUTER_SEARCH_URL",
    )
    LITEROUTER_SEARCH_DIRECTIVE: str = Field(
        default="",
        validation_alias="LITEROUTER_SEARCH_DIRECTIVE",
    )
    LITEROUTER_SEARCH_TIMEOUT_SECONDS: float = Field(
        default=15.0,
        ge=1.0,
        le=60.0,
        validation_alias="LITEROUTER_SEARCH_TIMEOUT_SECONDS",
    )
    ANTIGRAVITY_MANAGER_URL: str = Field(
        default="http://localhost:8045/v1",
        validation_alias="ANTIGRAVITY_MANAGER_URL",
    )
    ANTIGRAVITY_MANAGER_KEY: str = Field(
        default="",
        validation_alias="ANTIGRAVITY_MANAGER_KEY",
    )

    # Model Allocations per Persona & Tool
    MODEL_CREATOR: str = "gemini-3.8-flash-low"
    MODEL_CONTRARIAN: str = "gemini-3.8-flash-low"
    MODEL_SYNTHESIZER: str = "gemini-3.8-flash-low"
    MODEL_WEB_SEARCH: str = "gemini-3.8-flash-low"

    # Logfire Observability
    LOGFIRE_TOKEN: str = Field(
        default="",
        validation_alias="LOGFIRE_TOKEN",
    )
    LOGFIRE_SERVICE_NAME: str = "pydantic-telegram-council"
    LOGFIRE_SEND_TO_LOGFIRE: bool = True

    @field_validator("ALLOWED_CHAT_IDS", mode="before")
    @classmethod
    def parse_allowed_chat_ids(cls, v: object) -> list[int]:
        """Parse ALLOWED_CHAT_IDS from a comma-separated string, int list, or single int."""
        return _parse_allowed_chat_ids(v)


class PersonaConfig(BaseModel):
    """Configuration contract for a Council persona."""

    model_config = ConfigDict(extra="forbid")

    name: str
    role: str
    model_alias: str
    system_instruction: str
    tools: list[str] = Field(default_factory=list)
    include_reasoning: bool = False


def _resolve_persona_path(path: str | Path) -> Path:
    """Resolve persona configuration file path, falling back to project root."""
    p = Path(path)
    if p.is_absolute() or p.exists():
        return p
    repo_root = Path(__file__).resolve().parent.parent
    candidate = repo_root / path
    if candidate.exists():
        return candidate
    return p


def _read_yaml_payload(path: Path) -> dict[str, object]:
    """Read and safely parse YAML mapping from file path."""
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if isinstance(data, dict):
        return data
    return {}


def _validate_persona_entry(val: object) -> PersonaConfig:
    """Validate a raw persona entry into a PersonaConfig instance."""
    return PersonaConfig.model_validate(val)


def _extract_personas_map(data: dict[str, object]) -> dict[str, PersonaConfig]:
    """Extract and validate persona mapping from raw YAML data."""
    raw = data.get("personas", data)
    if not isinstance(raw, dict):
        return {}
    return {str(key): _validate_persona_entry(val) for key, val in raw.items()}


def load_personas_config(path: str | Path = "personas.yaml") -> dict[str, PersonaConfig]:
    """Load persona definitions from YAML file.

    Falls back to searching relative to project root if relative path is given.
    """
    resolved_path = _resolve_persona_path(path)
    data = _read_yaml_payload(resolved_path)
    return _extract_personas_map(data)


# Singleton settings instance
settings = Settings()
