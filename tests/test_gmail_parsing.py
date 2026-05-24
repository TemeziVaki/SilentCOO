"""Tests for the Gmail message parser."""
from __future__ import annotations

import base64

from app.gmail.client import _parse_message


def _b64(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode("utf-8")).decode("ascii")


def test_parse_simple_plain_message() -> None:
    raw = {
        "id": "m1",
        "threadId": "t1",
        "snippet": "Lyhyt esikatselu",
        "internalDate": "1716440400000",
        "labelIds": ["INBOX", "UNREAD"],
        "payload": {
            "headers": [
                {"name": "From", "value": "Asiakas <asiakas@example.com>"},
                {"name": "To", "value": "yritys@example.com"},
                {"name": "Subject", "value": "Tarjouspyyntö"},
            ],
            "mimeType": "text/plain",
            "body": {"data": _b64("Hei, voisitteko tehdä tarjouksen?")},
        },
    }
    email = _parse_message(raw)
    assert email.message_id == "m1"
    assert email.thread_id == "t1"
    assert email.from_addr == "Asiakas <asiakas@example.com>"
    assert email.to_addrs == ["yritys@example.com"]
    assert email.subject == "Tarjouspyyntö"
    assert "tarjouksen" in email.body_text
    assert "INBOX" in email.label_ids


def test_parse_multipart_message_prefers_text_plain() -> None:
    raw = {
        "id": "m2",
        "threadId": "t2",
        "snippet": "...",
        "labelIds": [],
        "payload": {
            "headers": [
                {"name": "From", "value": "a@b.com"},
                {"name": "To", "value": "c@d.com"},
                {"name": "Subject", "value": "Multipart"},
            ],
            "mimeType": "multipart/alternative",
            "parts": [
                {
                    "mimeType": "text/plain",
                    "body": {"data": _b64("Plain body text")},
                },
                {
                    "mimeType": "text/html",
                    "body": {"data": _b64("<p>HTML body</p>")},
                },
            ],
        },
    }
    email = _parse_message(raw)
    assert "Plain body text" in email.body_text
    assert email.body_html and "HTML body" in email.body_html
