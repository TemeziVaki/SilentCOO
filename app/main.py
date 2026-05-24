"""FastAPI entrypoint for Invisible COO."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any, Dict

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.briefing.generator import generate_and_send_briefing
from app.config import configure_logging, get_settings
from app.db import get_db, init_db
from app.gmail.client import GmailClient, GoogleAuthHelper
from app.pipeline.router import process_inbox_for_user
from app.webhook.google import handle_gmail_push

log = logging.getLogger("app.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    log.info("Starting Invisible COO …")
    init_db()
    yield
    log.info("Shutting down Invisible COO.")


app = FastAPI(
    title="Invisible COO",
    description="AI inbox triage for Finnish small business owners.",
    version="0.1.0",
    lifespan=lifespan,
)


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Google OAuth
# ---------------------------------------------------------------------------


@app.get("/auth/google")
def auth_google_start() -> RedirectResponse:
    """Begin Google OAuth flow."""
    helper = GoogleAuthHelper()
    url, _state = helper.authorization_url()
    return RedirectResponse(url)


@app.get("/auth/google/callback", response_class=HTMLResponse)
def auth_google_callback(
    code: str = Query(...),
    state: str | None = Query(None),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    helper = GoogleAuthHelper()
    try:
        email = helper.complete_flow(code=code, db=db)
    except Exception as exc:  # noqa: BLE001
        log.exception("OAuth callback failed")
        raise HTTPException(status_code=400, detail=f"OAuth failed: {exc}")

    html = (
        f"<h1>Yhteys onnistui ✅</h1>"
        f"<p>Tili <code>{email}</code> on nyt yhdistetty Invisible COO:hon.</p>"
        f"<p>Voit sulkea tämän välilehden.</p>"
    )
    return HTMLResponse(html)


# ---------------------------------------------------------------------------
# Manual triggers (cron / dev)
# ---------------------------------------------------------------------------


@app.post("/trigger/process-inbox")
def trigger_process_inbox(
    user_email: str | None = Query(None),
    db: Session = Depends(get_db),
) -> JSONResponse:
    settings = get_settings()
    target = user_email or settings.owner_email
    summary = process_inbox_for_user(db, target)
    return JSONResponse(summary)


@app.post("/trigger/daily-briefing")
def trigger_daily_briefing(
    user_email: str | None = Query(None),
    db: Session = Depends(get_db),
) -> JSONResponse:
    settings = get_settings()
    target = user_email or settings.owner_email
    result = generate_and_send_briefing(db, target)
    return JSONResponse(result)


@app.get("/me/labels")
def list_labels(
    user_email: str | None = Query(None),
    db: Session = Depends(get_db),
) -> JSONResponse:
    settings = get_settings()
    target = user_email or settings.owner_email
    client = GmailClient.for_user(db, target)
    labels = client.list_labels()
    return JSONResponse({"labels": labels})


# ---------------------------------------------------------------------------
# Gmail push webhook
# ---------------------------------------------------------------------------


@app.post("/webhook/google/gmail")
async def gmail_webhook(request: Request, db: Session = Depends(get_db)) -> Dict[str, Any]:
    payload = await request.json()
    return handle_gmail_push(payload, db)
