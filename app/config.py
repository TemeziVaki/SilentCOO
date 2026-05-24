"""Application configuration (pydantic-settings).

All settings are loaded from environment variables, with .env support
for local development.
"""
from __future__ import annotations

import logging
from functools import lru_cache
from typing import List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- App ---
    app_env: str = "dev"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    app_base_url: str = "http://localhost:8000"
    log_level: str = "INFO"
    timezone: str = "Europe/Helsinki"

    # --- Postgres ---
    database_url: str = "postgresql+psycopg://coo:coo_pass@postgres:5432/invisible_coo"

    # --- Redis ---
    redis_url: str = "redis://redis:6379/0"

    # --- Google OAuth ---
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/auth/google/callback"
    google_scopes: List[str] = Field(
        default_factory=lambda: [
            "https://www.googleapis.com/auth/gmail.modify",
            "https://www.googleapis.com/auth/calendar.readonly",
            "openid",
            "email",
            "profile",
        ]
    )

    @field_validator("google_scopes", mode="before")
    @classmethod
    def _split_scopes(cls, v: object) -> object:
        if isinstance(v, str):
            return [s.strip() for s in v.split(",") if s.strip()]
        return v

    # --- LLM providers ---
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    classifier_model: str = "openai/gpt-4o-mini"
    drafter_model: str = "anthropic/claude-3-5-sonnet-latest"

    # --- Email sending (briefing) ---
    resend_api_key: str = ""
    briefing_from_email: str = "coo@example.com"
    briefing_from_name: str = "Invisible COO"

    # --- Business owner ---
    owner_email: str = "owner@example.com"
    owner_name: str = "Yrittäjä"
    business_context: str = (
        "Olen suomalainen pienyrittäjä. "
        "Vastaan asiakkaille ammattimaisesti mutta lämpimästi."
    )

    # --- Safety toggles ---
    allow_archive_routine: bool = False
    allow_mark_read_routine: bool = False

    # --- Briefing schedule ---
    briefing_hour: int = 7
    briefing_minute: int = 30

    # --- Token storage path (mounted volume in docker-compose) ---
    token_storage_path: str = "/srv/data/google_token.json"

    # --- Gmail label names (created automatically if missing) ---
    label_important: str = "COO/Tärkeä"
    label_handled: str = "COO/Hoidettu"
    label_routine: str = "COO/Rutiini"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def configure_logging() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s [%(name)s] %(message)s",
    )
