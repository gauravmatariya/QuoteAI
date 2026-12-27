"""Typed application configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for QuoteAI."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="development", alias="APP_ENV")
    app_base_url: str = Field(default="http://localhost:5173", alias="APP_BASE_URL")
    api_prefix: str = Field(default="/api/v1", alias="API_PREFIX")

    mongodb_uri: str = Field(
        default="mongodb://127.0.0.1:27017/quoteai?replicaSet=rs0",
        alias="MONGODB_URI",
    )
    mongodb_db_name: str = Field(default="quoteai", alias="MONGODB_DB_NAME")

    jwt_secret: str = Field(
        default="dev-only-insecure-secret-change-in-production-64bytes-minimum-key",
        alias="JWT_SECRET",
    )
    jwt_access_ttl_seconds: int = Field(default=900, alias="JWT_ACCESS_TTL_SECONDS")
    jwt_refresh_ttl_seconds: int = Field(default=2592000, alias="JWT_REFRESH_TTL_SECONDS")
    csrf_secret: str = Field(
        default="dev-only-csrf-secret-change-in-production-64bytes",
        alias="CSRF_SECRET",
    )
    cookie_secure: bool = Field(default=False, alias="COOKIE_SECURE")

    storage_backend: str = Field(default="local", alias="STORAGE_BACKEND")
    local_storage_dir: str = Field(default=".local_data/storage", alias="LOCAL_STORAGE_DIR")
    blob_read_write_token: str = Field(default="", alias="BLOB_READ_WRITE_TOKEN")

    resend_api_key: str = Field(default="", alias="RESEND_API_KEY")
    email_from: str = Field(default="QuoteAI <noreply@example.com>", alias="EMAIL_FROM")

    erpnext_base_url: str = Field(default="", alias="ERPNEXT_BASE_URL")
    erpnext_api_key: str = Field(default="", alias="ERPNEXT_API_KEY")
    erpnext_api_secret: str = Field(default="", alias="ERPNEXT_API_SECRET")

    enable_optional_llm: bool = Field(default=False, alias="ENABLE_OPTIONAL_LLM")
    groq_api_key: str = Field(default="", alias="GROQ_API_KEY")

    max_upload_bytes: int = Field(default=4 * 1024 * 1024, alias="MAX_UPLOAD_BYTES")
    default_timezone: str = Field(default="Asia/Kolkata", alias="DEFAULT_TIMEZONE")
    default_currency: str = Field(default="INR", alias="DEFAULT_CURRENCY")

    @property
    def database_configured(self) -> bool:
        return not self.is_production or "mongodb_uri" in self.model_fields_set

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings."""
    return Settings()
