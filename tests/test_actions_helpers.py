"""Unit tests for pure helpers in actions.py."""
from __future__ import annotations

from app.pipeline.actions import _extract_reply_address


def test_extract_reply_address_from_named_header() -> None:
    assert _extract_reply_address("Matti Meikäläinen <matti@example.com>") == "matti@example.com"


def test_extract_reply_address_from_bare_email() -> None:
    assert _extract_reply_address("matti@example.com") == "matti@example.com"


def test_extract_reply_address_strips_whitespace() -> None:
    assert _extract_reply_address("  matti@example.com  ") == "matti@example.com"
