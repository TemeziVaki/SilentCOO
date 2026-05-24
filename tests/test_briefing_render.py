"""Smoke test: the briefing template renders with empty data."""
from __future__ import annotations

from app.briefing.generator import render_briefing_html


def test_render_briefing_with_minimal_context() -> None:
    ctx = {
        "owner_name": "Maija",
        "date_str": "2026-05-23",
        "date_long": "lauantai 23. toukokuuta 2026",
        "events": [],
        "attention": [],
        "handled": [],
        "new_important": [],
        "dashboard_url": "http://localhost:8000/dashboard",
    }
    html = render_briefing_html(ctx)
    assert "Huomenta, Maija" in html
    assert "Tämän päivän kalenteri" in html
    assert "Vaatii huomiosi" in html
    assert "Hoidettu automaattisesti" in html
    assert "Uudet tärkeät viestit" in html


def test_render_briefing_with_data() -> None:
    ctx = {
        "owner_name": "Pekka",
        "date_str": "2026-05-23",
        "date_long": "lauantai 23. toukokuuta 2026",
        "events": [
            {
                "summary": "Asiakaspalaveri Korpi Oy",
                "time_range": "10:00–11:00",
                "location": "Teams",
                "attendees": ["matti@korpi.fi"],
            }
        ],
        "attention": [
            {
                "subject": "Lasku #4421 erääntyy 28.5.",
                "from_addr": "lasku@toimittaja.fi",
                "received_str": "08:14 · 23.05.",
                "category": "TARKEA",
                "classification_reason": "Lasku, vaatii maksun.",
                "owner_notes": "Tarkista, että toimitus on saatu.",
                "draft_id": "draft-1",
            }
        ],
        "handled": [
            {
                "subject": "Tilausvahvistus #99",
                "from_addr": "no-reply@verkkokauppa.fi",
                "received_str": "07:00 · 23.05.",
                "category": "RUTIINI",
                "classification_reason": "",
                "owner_notes": "",
                "draft_id": "",
            }
        ],
        "new_important": [],
        "dashboard_url": "http://localhost:8000/dashboard",
    }
    html = render_briefing_html(ctx)
    assert "Asiakaspalaveri Korpi Oy" in html
    assert "Lasku #4421" in html
    assert "Avaa luonnos Gmailissa" in html
    assert "Tilausvahvistus #99" in html
