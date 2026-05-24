"""Initial schema.

Revision ID: 0001_initial
Revises:
Create Date: 2026-01-01 00:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

# revision identifiers, used by Alembic.
revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "oauth_tokens",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_email", sa.String(length=320), nullable=False, unique=True),
        sa.Column("access_token", sa.Text(), nullable=False),
        sa.Column("refresh_token", sa.Text(), nullable=True),
        sa.Column("token_uri", sa.Text(), nullable=False),
        sa.Column("client_id", sa.Text(), nullable=False),
        sa.Column("client_secret", sa.Text(), nullable=False),
        sa.Column("scopes", sa.Text(), nullable=False),
        sa.Column("expiry", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_oauth_tokens_user_email", "oauth_tokens", ["user_email"])

    op.create_table(
        "gmail_state",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_email", sa.String(length=320), nullable=False, unique=True),
        sa.Column("history_id", sa.String(length=64), nullable=True),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_gmail_state_user_email", "gmail_state", ["user_email"])

    op.create_table(
        "email_log",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_email", sa.String(length=320), nullable=False),
        sa.Column("gmail_message_id", sa.String(length=64), nullable=False),
        sa.Column("gmail_thread_id", sa.String(length=64), nullable=False),
        sa.Column("from_addr", sa.String(length=320), nullable=True),
        sa.Column("to_addr", sa.String(length=2048), nullable=True),
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("snippet", sa.Text(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("category", sa.String(length=32), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("classification_reason", sa.Text(), nullable=True),
        sa.Column("draft_id", sa.String(length=64), nullable=True),
        sa.Column("draft_subject", sa.Text(), nullable=True),
        sa.Column("draft_body", sa.Text(), nullable=True),
        sa.Column("owner_notes", sa.Text(), nullable=True),
        sa.Column("action_taken", sa.String(length=64), nullable=True),
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_email_log_user_email", "email_log", ["user_email"])
    op.create_index("ix_email_log_gmail_message_id", "email_log", ["gmail_message_id"])
    op.create_index("ix_email_log_gmail_thread_id", "email_log", ["gmail_thread_id"])
    op.create_index("ix_email_log_category", "email_log", ["category"])

    op.create_table(
        "llm_calls",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_email", sa.String(length=320), nullable=True),
        sa.Column("purpose", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("response", sa.Text(), nullable=True),
        sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("completion_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("extra", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_llm_calls_user_email", "llm_calls", ["user_email"])

    op.create_table(
        "briefing_log",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_email", sa.String(length=320), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("html", sa.Text(), nullable=False),
        sa.Column("emails_attention", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("emails_handled", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("calendar_events", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("provider_message_id", sa.String(length=128), nullable=True),
    )
    op.create_index("ix_briefing_log_user_email", "briefing_log", ["user_email"])


def downgrade() -> None:
    op.drop_index("ix_briefing_log_user_email", table_name="briefing_log")
    op.drop_table("briefing_log")
    op.drop_index("ix_llm_calls_user_email", table_name="llm_calls")
    op.drop_table("llm_calls")
    op.drop_index("ix_email_log_category", table_name="email_log")
    op.drop_index("ix_email_log_gmail_thread_id", table_name="email_log")
    op.drop_index("ix_email_log_gmail_message_id", table_name="email_log")
    op.drop_index("ix_email_log_user_email", table_name="email_log")
    op.drop_table("email_log")
    op.drop_index("ix_gmail_state_user_email", table_name="gmail_state")
    op.drop_table("gmail_state")
    op.drop_index("ix_oauth_tokens_user_email", table_name="oauth_tokens")
    op.drop_table("oauth_tokens")
