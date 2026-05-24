"""Action executor: applies labels, creates drafts, archives, records to DB."""
from __future__ import annotations

import datetime as dt
import logging
import re
from typing import Optional

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import EmailLog
from app.gmail.client import GmailClient
from app.gmail.types import DraftSpec, Email
from app.pipeline.classifier import Classification
from app.pipeline.drafter import DraftContent

log = logging.getLogger("app.pipeline.actions")


def _extract_reply_address(from_header: str) -> str:
    """Pull the bare email address from a `Name <addr@x>` header."""
    m = re.search(r"<([^>]+)>", from_header)
    if m:
        return m.group(1).strip()
    return from_header.strip()


def upsert_email_log(
    db: Session,
    *,
    user_email: str,
    email: Email,
) -> EmailLog:
    row = (
        db.query(EmailLog)
        .filter(
            EmailLog.user_email == user_email,
            EmailLog.gmail_message_id == email.message_id,
        )
        .one_or_none()
    )
    if row is None:
        row = EmailLog(
            user_email=user_email,
            gmail_message_id=email.message_id,
            gmail_thread_id=email.thread_id,
            from_addr=email.from_addr,
            to_addr=", ".join(email.to_addrs),
            subject=email.subject,
            snippet=email.snippet,
            received_at=email.received_at,
        )
        db.add(row)
        db.flush()
    return row


def record_classification(
    db: Session, row: EmailLog, classification: Classification
) -> None:
    row.category = classification.category
    row.confidence = classification.confidence
    row.classification_reason = classification.reason
    db.commit()


def record_draft(db: Session, row: EmailLog, draft_id: str, content: DraftContent) -> None:
    row.draft_id = draft_id
    row.draft_subject = content.subject
    row.draft_body = content.body
    row.owner_notes = content.owner_notes
    db.commit()


def record_action(db: Session, row: EmailLog, action: str) -> None:
    row.action_taken = action
    row.handled_at = dt.datetime.now(dt.timezone.utc)
    db.commit()


# ---------------------------------------------------------------------------
# Per-category handlers
# ---------------------------------------------------------------------------


def handle_important(
    db: Session,
    gmail: GmailClient,
    row: EmailLog,
    email: Email,
    draft: Optional[DraftContent],
) -> None:
    settings = get_settings()
    gmail.add_label(email.message_id, settings.label_important)
    actions = ["label:important"]
    if draft is not None:
        reply_to = _extract_reply_address(email.from_addr)
        spec = DraftSpec(
            to=reply_to,
            subject=draft.subject,
            body=draft.body,
            thread_id=email.thread_id,
        )
        draft_id = gmail.create_draft(spec)
        record_draft(db, row, draft_id, draft)
        actions.append(f"draft:{draft_id}")
    record_action(db, row, ",".join(actions))


def handle_inquiry(
    db: Session,
    gmail: GmailClient,
    row: EmailLog,
    email: Email,
    draft: Optional[DraftContent],
) -> None:
    settings = get_settings()
    gmail.add_label(email.message_id, settings.label_important)
    actions = ["label:important"]
    if draft is not None:
        reply_to = _extract_reply_address(email.from_addr)
        spec = DraftSpec(
            to=reply_to,
            subject=draft.subject,
            body=draft.body,
            thread_id=email.thread_id,
        )
        draft_id = gmail.create_draft(spec)
        record_draft(db, row, draft_id, draft)
        actions.append(f"draft:{draft_id}")
    record_action(db, row, ",".join(actions))


def handle_calendar(db: Session, gmail: GmailClient, row: EmailLog, email: Email) -> None:
    """Calendar-related: surface in briefing, don't draft automatically."""
    settings = get_settings()
    gmail.add_label(email.message_id, settings.label_important)
    record_action(db, row, "label:important,reason:calendar")


def handle_routine(db: Session, gmail: GmailClient, row: EmailLog, email: Email) -> None:
    settings = get_settings()
    gmail.add_label(email.message_id, settings.label_routine)
    gmail.add_label(email.message_id, settings.label_handled)
    actions = ["label:routine", "label:handled"]
    # Opt-in archive / mark-read (no-ops if disabled by config)
    gmail.archive(email.message_id)
    gmail.mark_read(email.message_id)
    if settings.allow_archive_routine:
        actions.append("archive")
    if settings.allow_mark_read_routine:
        actions.append("mark_read")
    record_action(db, row, ",".join(actions))


def handle_spam(db: Session, gmail: GmailClient, row: EmailLog, email: Email) -> None:
    settings = get_settings()
    gmail.add_label(email.message_id, settings.label_routine)
    record_action(db, row, "label:routine,reason:spam")
