"""Sanity tests for the classifier prompt + fallback."""
from __future__ import annotations

from app.pipeline.classifier import (
    CATEGORIES,
    CLASSIFY_PROMPT,
    Classification,
)


def test_categories_contain_expected_finnish_codes() -> None:
    assert CATEGORIES == {"TARKEA", "KALENTERI", "RUTIINI", "KYSELY", "ROSKAPOSTI"}


def test_classify_prompt_formats() -> None:
    p = CLASSIFY_PROMPT.format(
        from_addr="asiakas@example.com",
        subject="Lasku #123 erääntyy",
        body="Hei, lasku on erääntynyt.",
    )
    assert "Lasku #123" in p
    assert "TARKEA" in p
    assert "KYSELY" in p


def test_classification_fallback_defaults_to_tarkea() -> None:
    c = Classification.fallback()
    assert c.category == "TARKEA"
    assert c.confidence == 0.0
    assert isinstance(c.reason, str) and c.reason
