"""Email intent classifier (GPT-4o-mini via litellm)."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict

from sqlalchemy.orm import Session

from app.config import get_settings
from app.gmail.types import Email
from app.pipeline.llm import call_llm, parse_json_strict

log = logging.getLogger("app.pipeline.classifier")


CATEGORIES = {"TARKEA", "KALENTERI", "RUTIINI", "KYSELY", "ROSKAPOSTI"}


CLASSIFY_PROMPT = """\
Analyze this email and classify it into EXACTLY ONE category:

- TARKEA: requires business owner's personal attention (client issues, invoices, legal, contracts, urgent)
- KALENTERI: meeting invites, reschedule requests, availability questions
- RUTIINI: newsletters, receipts, confirmations, automated notifications
- KYSELY: new business inquiries, questions from potential clients
- ROSKAPOSTI: actual spam, unwanted marketing

Email from: {from_addr}
Email subject: {subject}
Email body (truncated):
{body}

Respond with JSON only (no prose, no markdown):
{{"category": "TARKEA|KALENTERI|RUTIINI|KYSELY|ROSKAPOSTI", "confidence": 0.0-1.0, "reason": "yksi lause suomeksi"}}
"""


@dataclass
class Classification:
    category: str
    confidence: float
    reason: str

    @classmethod
    def fallback(cls, reason: str = "Luokittelu epäonnistui — käsitellään tärkeänä varmuuden vuoksi.") -> "Classification":
        return cls(category="TARKEA", confidence=0.0, reason=reason)


def classify_email(db: Session, user_email: str, email: Email) -> Classification:
    settings = get_settings()
    prompt = CLASSIFY_PROMPT.format(
        from_addr=email.from_addr,
        subject=email.subject,
        body=email.truncated_body,
    )

    try:
        text = call_llm(
            db=db,
            user_email=user_email,
            purpose="classify",
            model=settings.classifier_model,
            messages=[
                {
                    "role": "system",
                    "content": "You are an email triage classifier for a Finnish small business owner. Output strictly valid JSON.",
                },
                {"role": "user", "content": prompt},
            ],
            json_mode=True,
            temperature=0.0,
            max_tokens=200,
        )
        data: Dict[str, object] = parse_json_strict(text)
        category = str(data.get("category", "")).strip().upper()
        if category not in CATEGORIES:
            log.warning("Unknown category %r — defaulting to TARKEA", category)
            return Classification.fallback(f"Tuntematon kategoria: {category!r}")
        confidence = float(data.get("confidence", 0.5))
        reason = str(data.get("reason", "")).strip() or "Ei perustelua."
        return Classification(category=category, confidence=confidence, reason=reason)
    except Exception as exc:  # noqa: BLE001
        log.exception("Classification failed for message %s", email.message_id)
        return Classification.fallback(f"Virhe luokittelussa: {exc}")
