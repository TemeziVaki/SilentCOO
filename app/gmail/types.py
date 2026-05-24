"""Dataclasses for Gmail messages and drafts."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class Email:
    message_id: str
    thread_id: str
    from_addr: str
    to_addrs: List[str]
    subject: str
    snippet: str
    body_text: str
    body_html: Optional[str]
    received_at: Optional[dt.datetime]
    label_ids: List[str] = field(default_factory=list)
    history_id: Optional[str] = None

    @property
    def truncated_body(self) -> str:
        """First ~4000 chars of plain-text body, suitable for LLM prompts."""
        return (self.body_text or self.snippet or "")[:4000]


@dataclass
class DraftSpec:
    to: str
    subject: str
    body: str
    thread_id: Optional[str] = None
    in_reply_to: Optional[str] = None
    references: Optional[str] = None
