"""Application configuration loaded from environment variables."""

import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_core import InitErrorDetails
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]
ROOT_ENV_FILE = PROJECT_ROOT / ".env"

_HEX_RE = re.compile(r"^[0-9a-fA-F]+$")
_PLACEHOLDER_MARKERS = (
    "change_me",
    "changeme",
    "replace_with",
    "placeholder",
    "your_secret",
    "example",
    "dummy",
)
_WEAK_EXACT_VALUES = frozenset(
    {"secret", "password", "admin", "test", "development", "dev", "jwt_secret"}
)

SECRET_GENERATION_GUIDANCE = (
    "Generate a cryptographically random secret with: "
    '`python -c "import secrets; print(secrets.token_hex(32))"` '
    "or "
    '`python -c "import secrets; print(secrets.token_urlsafe(32))"`.'
)


def _validate_jwt_secret_value(raw: str, field_name: str) -> str:
    """Validate format and minimum size for a JWT signing secret without leaking its value.

    Note: Length and character-diversity checks reject obvious placeholders and
    undersized values; they cannot prove cryptographic randomness. Operators
    must generate secrets using `secrets.token_hex(32)` (>= 64 hex chars) or
    `secrets.token_urlsafe(32)` (>= 43 chars).
    """
    if not raw or not raw.strip():
        raise ValueError(
            f"{field_name} must not be empty or whitespace-only. {SECRET_GENERATION_GUIDANCE}"
        )
    if raw != raw.strip():
        raise ValueError(f"{field_name} must not have leading or trailing whitespace.")

    lowered = raw.lower()
    if lowered in _WEAK_EXACT_VALUES or any(
        marker in lowered for marker in _PLACEHOLDER_MARKERS
    ):
        raise ValueError(
            f"{field_name} must not use a placeholder or weak default value. "
            f"{SECRET_GENERATION_GUIDANCE}"
        )

    if _HEX_RE.fullmatch(raw):
        if len(raw) < 64:
            raise ValueError(
                f"{field_name} hex secrets must be at least 64 hexadecimal characters. "
                f"{SECRET_GENERATION_GUIDANCE}"
            )
        if len(set(lowered)) < 10:
            raise ValueError(
                f"{field_name} hex secret has insufficient character variation. "
                f"{SECRET_GENERATION_GUIDANCE}"
            )
    else:
        if len(raw) < 43:
            raise ValueError(
                f"{field_name} must be at least 43 characters (e.g. secrets.token_urlsafe(32)) "
                f"or at least 64 hexadecimal characters. {SECRET_GENERATION_GUIDANCE}"
            )
        if len(set(raw)) < 16:
            raise ValueError(
                f"{field_name} has insufficient character variation. "
                f"{SECRET_GENERATION_GUIDANCE}"
            )

    return raw


class Settings(BaseSettings):
    """Typed application settings backed by environment variables and root `.env`."""

    model_config = SettingsConfigDict(
        env_file=(str(ROOT_ENV_FILE), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        hide_input_in_errors=True,
    )

    def __init__(self, **values: Any) -> None:
        """Initialize Settings and redact raw inputs from any ValidationError."""
        try:
            super().__init__(**values)
        except ValidationError as exc:
            sanitized_errors: list[InitErrorDetails] = []
            for err in exc.errors(include_input=False):
                detail: dict[str, Any] = {
                    "type": err["type"],
                    "loc": err["loc"],
                    "input": "[REDACTED]",
                }
                if "ctx" in err and err["ctx"]:
                    ctx = dict(err["ctx"])
                    if "error" in ctx:
                        ctx["error"] = str(ctx["error"])
                    detail["ctx"] = ctx
                sanitized_errors.append(detail)  # type: ignore[arg-type]
            raise ValidationError.from_exception_data(
                self.__class__.__name__,
                sanitized_errors,
                hide_input=True,
            ) from None

    app_env: str = Field(default="development", alias="APP_ENV")
    app_name: str = Field(default="Utility Connect", alias="APP_NAME")
    database_url: SecretStr = Field(
        default=SecretStr(""),
        alias="DATABASE_URL",
    )

    jwt_secret: SecretStr = Field(
        default=SecretStr(""),
        alias="JWT_SECRET",
    )
    jwt_secret_previous: SecretStr | None = Field(
        default=None,
        alias="JWT_SECRET_PREVIOUS",
    )
    jwt_algorithm: str = Field(default="HS256", alias="JWT_ALGORITHM")
    jwt_issuer: str = Field(default="utility-connect-api", alias="JWT_ISSUER")
    jwt_audience: str = Field(
        default="utility-connect-dashboard",
        alias="JWT_AUDIENCE",
    )
    access_token_expire_minutes: int = Field(
        default=15,
        alias="ACCESS_TOKEN_EXPIRE_MINUTES",
        ge=1,
        le=60,
    )
    refresh_token_expire_days: int = Field(
        default=7,
        alias="REFRESH_TOKEN_EXPIRE_DAYS",
        ge=1,
    )

    cookie_secure: bool | None = Field(default=None, alias="COOKIE_SECURE")
    cookie_samesite: Literal["lax", "strict", "none"] = Field(
        default="lax",
        alias="COOKIE_SAMESITE",
    )
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173"],
        alias="CORS_ORIGINS",
    )

    whatsapp_transport: Literal["mock", "cloud"] = Field(
        default="mock",
        alias="WHATSAPP_TRANSPORT",
    )
    allow_live_whatsapp: bool = Field(
        default=False,
        alias="ALLOW_LIVE_WHATSAPP",
    )
    whatsapp_verify_token: SecretStr = Field(
        default=SecretStr(""),
        alias="WHATSAPP_VERIFY_TOKEN",
    )
    whatsapp_app_secret: SecretStr = Field(
        default=SecretStr(""),
        alias="WHATSAPP_APP_SECRET",
    )
    whatsapp_phone_number_id: str = Field(
        default="",
        alias="WHATSAPP_PHONE_NUMBER_ID",
    )
    whatsapp_access_token: SecretStr = Field(
        default=SecretStr(""),
        alias="WHATSAPP_ACCESS_TOKEN",
    )
    whatsapp_session_ttl_minutes: int = Field(
        default=30,
        alias="WHATSAPP_SESSION_TTL_MINUTES",
        ge=1,
        le=1440,
    )
    media_root: str = Field(
        default="./media",
        alias="MEDIA_ROOT",
    )
    max_upload_mb: int = Field(
        default=5,
        alias="MAX_UPLOAD_MB",
        ge=1,
        le=25,
    )

    @field_validator("jwt_secret", mode="after")
    @classmethod
    def validate_jwt_secret(cls, value: SecretStr) -> SecretStr:
        """Enforce non-placeholder, minimum-size JWT_SECRET without exposing value."""
        _validate_jwt_secret_value(value.get_secret_value(), "JWT_SECRET")
        return value

    @field_validator("jwt_secret_previous", mode="after")
    @classmethod
    def validate_jwt_secret_previous(cls, value: SecretStr | None) -> SecretStr | None:
        """Validate optional rotation secret when non-empty."""
        if value is None:
            return None
        raw = value.get_secret_value()
        if not raw:
            return None
        _validate_jwt_secret_value(raw, "JWT_SECRET_PREVIOUS")
        return value

    @field_validator("jwt_algorithm", mode="before")
    @classmethod
    def validate_jwt_algorithm(cls, value: Any) -> str:
        """Restrict JWT signing algorithm strictly to HS256."""
        alg = str(value).strip().upper()
        if alg != "HS256":
            raise ValueError("JWT_ALGORITHM must be 'HS256'.")
        return alg

    @field_validator("jwt_issuer", "jwt_audience", mode="after")
    @classmethod
    def validate_non_empty_jwt_claims(cls, value: str) -> str:
        """Ensure issuer and audience claims are non-empty."""
        stripped = value.strip()
        if not stripped:
            raise ValueError("JWT issuer and audience must not be empty.")
        return stripped

    @field_validator("cookie_samesite", mode="before")
    @classmethod
    def normalize_cookie_samesite(cls, value: Any) -> str:
        """Normalize SameSite cookie attribute to lowercase."""
        if isinstance(value, str):
            return value.strip().lower()
        return str(value)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: Any) -> list[str]:
        """Accept either a JSON/list of origins or a comma-separated string."""
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        if isinstance(value, list):
            return [str(origin).strip() for origin in value if str(origin).strip()]
        raise ValueError("CORS_ORIGINS must be a list or comma-separated string.")

    @field_validator("whatsapp_transport", mode="before")
    @classmethod
    def normalize_whatsapp_transport(cls, value: Any) -> str:
        """Normalize WHATSAPP_TRANSPORT to lowercase."""
        if isinstance(value, str):
            return value.strip().lower()
        return str(value)

    @model_validator(mode="after")
    def validate_cookie_security(self) -> "Settings":
        """Apply explicit dev/prod Cookie Secure defaults and enforce SameSite=None + Secure."""
        if self.cookie_secure is None:
            is_non_prod = self.app_env.strip().lower() in {"development", "dev", "test"}
            self.cookie_secure = not is_non_prod

        if self.cookie_samesite == "none" and not self.cookie_secure:
            raise ValueError("COOKIE_SECURE must be True when COOKIE_SAMESITE is 'none'.")

        if self.whatsapp_transport == "cloud" and not self.allow_live_whatsapp:
            raise ValueError(
                "WHATSAPP_TRANSPORT='cloud' requires ALLOW_LIVE_WHATSAPP=true."
            )

        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
