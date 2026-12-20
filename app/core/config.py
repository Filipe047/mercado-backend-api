from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import AliasChoices, Field

class Settings(BaseSettings):
    app_name: str = "SmartBuy API"
    api_prefix: str = "/api/v1"
    database_url: str = "sqlite:///./mercado.db"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    secret_key: str = ""
    access_token_minutes: int = 480
    admin_email: str = ""
    admin_password: str = ""
    seed_on_startup: bool = False

    ai_provider: str = "rules"
    ai_model: str = ""
    ai_api_key: str | None = None
    ai_base_url: str | None = None
    ai_timeout_seconds: int = Field(default=30, ge=1, le=120)
    ai_max_tokens: int = Field(default=1200, ge=64, le=8192)
    ai_max_tool_rounds: int = Field(default=4, ge=1, le=5)
    ai_max_tool_calls: int = Field(default=8, ge=1, le=12)
    assistant_web_search_enabled: bool = False
    tavily_api_key: str | None = None
    tavily_base_url: str = "https://api.tavily.com/search"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = Field(default="", validation_alias=AliasChoices("SMTP_USER", "SMTP_USERNAME"))
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_timeout_seconds: int = Field(default=20, ge=1, le=120)
    marketing_worker_enabled: bool = False
    marketing_default_interval_seconds: int = Field(default=60, ge=1, le=3600)
    marketing_worker_poll_seconds: int = Field(default=2, ge=1, le=60)
    marketing_max_attempts: int = Field(default=3, ge=1, le=10)
    anthropic_version: str = "2026-10-21"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_port and self.smtp_username and self.smtp_password)

    @property
    def security_configured(self) -> bool:
        email = self.admin_email.strip().lower()
        password = self.admin_password.strip().lower()
        secret = self.secret_key.strip().lower()
        placeholder_fragments = ("change-this", "replace-me", "your-secret", "your-password")
        return (
            len(self.secret_key) >= 32
            and "@" in email
            and "." in email.rsplit("@", 1)[-1]
            and len(self.admin_password) >= 12
            and not any(marker in secret or marker in password for marker in placeholder_fragments)
        )

@lru_cache
def get_settings() -> Settings:
    return Settings()

settings = get_settings()
