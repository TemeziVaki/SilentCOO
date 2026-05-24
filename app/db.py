"""Database connection + ORM models.

Models:
  - OAuthToken: stores latest Google OAuth credentials.
  - GmailState:  per-user history_id checkpoint for incremental sync.
  - EmailLog:    every email seen, with classification + draft references.
  - LLMCall:     audit log of every LLM call (safety + cost tracking).
  - BriefingLog: record of every briefing email sent.
"""
from __future__ import annotations

import datetime as dt
from typing import Generator, Optional

from sqlalchemy import (
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Session, relationship, sessionmaker

from app.config import get_settings


settings = get_settings()


def _build_engine(url: str):
    """Build an Engine with backend-appropriate kwargs.

    SQLite (used in tests) uses SingletonThreadPool and does not accept
    pool_size / max_overflow. Postgres production uses QueuePool.
    """
    kwargs: dict = {"pool_pre_ping": True, "future": True}
    if not url.startswith("sqlite"):
        kwargs["pool_size"] = 5
        kwargs["max_overflow"] = 10
    return create_engine(url, **kwargs)


engine = _build_engine(settings.database_url)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
    future=True,
)


class Base(DeclarativeBase):
    pass


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class OAuthToken(Base):
    __tablename__ = "oauth_tokens"

    id = Column(Integer, primary_key=True)
    user_email = Column(String(320), unique=True, index=True, nullable=False)
    access_token = Column(Text, nullable=False)
    refresh_token = Column(Text, nullable=True)
    token_uri = Column(Text, nullable=False)
    client_id = Column(Text, nullable=False)
    client_secret = Column(Text, nullable=False)
    scopes = Column(Text, nullable=False)  # comma-separated
    expiry = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at = Column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class GmailState(Base):
    __tablename__ = "gmail_state"

    id = Column(Integer, primary_key=True)
    user_email = Column(String(320), unique=True, index=True, nullable=False)
    history_id = Column(String(64), nullable=True)
    last_sync_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class EmailLog(Base):
    __tablename__ = "email_log"

    id = Column(Integer, primary_key=True)
    user_email = Column(String(320), index=True, nullable=False)
    gmail_message_id = Column(String(64), index=True, nullable=False)
    gmail_thread_id = Column(String(64), index=True, nullable=False)
    from_addr = Column(String(320), nullable=True)
    to_addr = Column(String(2048), nullable=True)
    subject = Column(Text, nullable=True)
    snippet = Column(Text, nullable=True)
    received_at = Column(DateTime(timezone=True), nullable=True)

    category = Column(String(32), index=True, nullable=True)
    confidence = Column(Float, nullable=True)
    classification_reason = Column(Text, nullable=True)

    draft_id = Column(String(64), nullable=True)
    draft_subject = Column(Text, nullable=True)
    draft_body = Column(Text, nullable=True)
    owner_notes = Column(Text, nullable=True)

    action_taken = Column(String(64), nullable=True)
    handled_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), default=_utcnow, nullable=False)


class LLMCall(Base):
    __tablename__ = "llm_calls"

    id = Column(Integer, primary_key=True)
    user_email = Column(String(320), index=True, nullable=True)
    purpose = Column(String(64), nullable=False)  # classify | draft | briefing
    model = Column(String(128), nullable=False)
    prompt = Column(Text, nullable=False)
    response = Column(Text, nullable=True)
    prompt_tokens = Column(Integer, nullable=True)
    completion_tokens = Column(Integer, nullable=True)
    latency_ms = Column(Integer, nullable=True)
    error = Column(Text, nullable=True)
    extra = Column(JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_utcnow, nullable=False)


class BriefingLog(Base):
    __tablename__ = "briefing_log"

    id = Column(Integer, primary_key=True)
    user_email = Column(String(320), index=True, nullable=False)
    sent_at = Column(DateTime(timezone=True), default=_utcnow, nullable=False)
    subject = Column(Text, nullable=False)
    html = Column(Text, nullable=False)
    emails_attention = Column(Integer, default=0, nullable=False)
    emails_handled = Column(Integer, default=0, nullable=False)
    calendar_events = Column(Integer, default=0, nullable=False)
    provider_message_id = Column(String(128), nullable=True)


# ---------------------------------------------------------------------------
# Session dependency
# ---------------------------------------------------------------------------


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create tables (idempotent). Alembic owns real migrations."""
    Base.metadata.create_all(bind=engine)
