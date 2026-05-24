"""Finnish-language email response drafter (Claude via litellm)."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict

from sqlalchemy.orm import Session

from app.config import get_settings
from app.gmail.types import Email
from app.pipeline.llm import call_llm, parse_json_strict

log = logging.getLogger("app.pipeline.drafter")


DRAFT_PROMPT = """\
You are an AI assistant drafting an email response for a Finnish small business owner.
The owner WILL REVIEW your draft and press Send themselves. NEVER fabricate facts,
prices, timelines, or commitments. When in doubt, flag it with [OMISTAJAN TARKISTUS: ...].

Owner's business context:
{business_context}

Owner's name (use as signature): {owner_name}

Original email:
- From: {from_addr}
- Subject: {subject}
- Body:
{body}

Draft a Finnish-language response that:
1. Is professional but warm — not corporate, not robotic.
2. Acknowledges what was asked.
3. Answers what can be answered safely from the available context.
4. Uses [OMISTAJAN TARKISTUS: ...] inline placeholders for anything the owner must confirm
   (price, schedule, scope, personal commitments).
5. Ends with the owner's name as a signature.
6. Is ready to send after a quick review.

Respond with JSON only (no prose, no markdown fences):
{{
  "subject": "Vastauksen aihe (yleensä RE: alkuperäinen)",
  "body": "Sähköpostin koko teksti suomeksi, allekirjoitus mukaan luettuna",
  "owner_notes": "Lyhyt huomio omistajalle ennen lähettämistä (tai tyhjä jos ei tarpeen)"
}}
"""


@dataclass
class DraftContent:
    subject: str
    body: str
    owner_notes: str


def draft_reply(db: Session, user_email: str, email: Email) -> DraftContent:
    settings = get_settings()
    prompt = DRAFT_PROMPT.format(
        business_context=settings.business_context,
        owner_name=settings.owner_name,
        from_addr=email.from_addr,
        subject=email.subject,
        body=email.truncated_body,
    )

    text = call_llm(
        db=db,
        user_email=user_email,
        purpose="draft",
        model=settings.drafter_model,
        messages=[
            {
                "role": "system",
                "content": (
                    "Olet huolellinen suomenkielinen sähköpostiavustaja "
                    "suomalaiselle pienyrittäjälle. Vastaat aina pätevällä JSON-muodolla."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        json_mode=False,  # Claude doesn't accept response_format via litellm uniformly
        temperature=0.4,
        max_tokens=1200,
    )

    try:
        data: Dict[str, object] = parse_json_strict(text)
    except Exception as exc:  # noqa: BLE001
        log.exception("Drafter JSON parse failed; falling back to raw text. err=%s", exc)
        return DraftContent(
            subject=f"RE: {email.subject}",
            body=text.strip() or "Hei,\n\n(Luonnos ei valmistunut — tarkista ennen lähettämistä.)\n\n" + settings.owner_name,
            owner_notes="Luonnos ei valmistunut puhtaaksi — tarkista ja muokkaa.",
        )

    subject = str(data.get("subject") or f"RE: {email.subject}").strip()
    body = str(data.get("body") or "").strip()
    owner_notes = str(data.get("owner_notes") or "").strip()
    if not body:
        body = "Hei,\n\n[OMISTAJAN TARKISTUS: Lisää vastauksen sisältö.]\n\nYstävällisin terveisin,\n" + settings.owner_name

    return DraftContent(subject=subject, body=body, owner_notes=owner_notes)
