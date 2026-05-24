"""Gmail push notification handler.

Gmail pushes Pub/Sub messages with a base64-encoded JSON payload that contains
the user's email and the new historyId. We trigger a pipeline run for that user.

To enable push you must:
  1. Create a Pub/Sub topic and grant gmail-api-push@system.gserviceaccount.com
     the `roles/pubsub.publisher` role.
  2. Create a push subscription that POSTs to /webhook/google/gmail.
  3. Call `users.watch` on Gmail (not done automatically here — see README).
"""
from __future__ import annotations

import base64
import json
import logging
from typing import Any, Dict

from sqlalchemy.orm import Session

from app.pipeline.router import process_inbox_for_user

log = logging.getLogger("app.webhook.google")


def handle_gmail_push(payload: Dict[str, Any], db: Session) -> Dict[str, Any]:
    """Decode a Pub/Sub push and trigger inbox processing for the user."""
    message = payload.get("message") or {}
    data_b64 = message.get("data")
    if not data_b64:
        log.warning("Gmail push without data field: %s", payload)
        return {"status": "ignored", "reason": "no data"}

    try:
        decoded = base64.b64decode(data_b64).decode("utf-8")
        data = json.loads(decoded)
    except Exception as exc:  # noqa: BLE001
        log.exception("Failed to decode Gmail push payload")
        return {"status": "error", "reason": str(exc)}

    email_address = data.get("emailAddress")
    history_id = data.get("historyId")
    log.info("Gmail push: user=%s historyId=%s", email_address, history_id)

    if not email_address:
        return {"status": "ignored", "reason": "no emailAddress"}

    summary = process_inbox_for_user(db, email_address)
    return {"status": "ok", "summary": summary}
