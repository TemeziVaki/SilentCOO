"""Send the morning briefing via Resend."""
from __future__ import annotations

import logging
from typing import Optional

import resend

from app.config import get_settings

log = logging.getLogger("app.briefing.sender")


def send_briefing_email(
    *, to_email: str, subject: str, html: str
) -> Optional[str]:
    """Send the briefing email. Returns provider message id (or None on failure)."""
    settings = get_settings()
    if not settings.resend_api_key:
        log.warning("RESEND_API_KEY not configured — briefing not sent.")
        return None

    resend.api_key = settings.resend_api_key
    from_str = f"{settings.briefing_from_name} <{settings.briefing_from_email}>"
    try:
        resp = resend.Emails.send(
            {
                "from": from_str,
                "to": [to_email],
                "subject": subject,
                "html": html,
            }
        )
        msg_id = resp.get("id") if isinstance(resp, dict) else None
        log.info("Briefing sent to %s (resend_id=%s)", to_email, msg_id)
        return msg_id
    except Exception:  # noqa: BLE001
        log.exception("Failed to send briefing email to %s", to_email)
        return None
