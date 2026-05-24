"""Gmail API wrapper.

Capabilities:
  - OAuth 2.0 with refresh tokens (tokens stored in Postgres)
  - List new messages incrementally via history.list
  - Fetch full message bodies
  - Create drafts (never send)
  - Manage labels: ensure standard COO/* labels exist, add/remove on messages
  - Archive / mark-read (only if enabled by config)
  - Exponential backoff on 429 / 5xx
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import logging
import random
import time
from email.mime.text import MIMEText
from typing import Any, Dict, List, Optional, Tuple

from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import GmailState, OAuthToken
from app.gmail.types import DraftSpec, Email

log = logging.getLogger("app.gmail")

# ---------------------------------------------------------------------------
# OAuth helper
# ---------------------------------------------------------------------------


class GoogleAuthHelper:
    """Wraps the OAuth 2.0 installed-app / web flow."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def _client_config(self) -> Dict[str, Any]:
        return {
            "web": {
                "client_id": self.settings.google_client_id,
                "client_secret": self.settings.google_client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [self.settings.google_redirect_uri],
            }
        }

    def _flow(self) -> Flow:
        flow = Flow.from_client_config(
            self._client_config(),
            scopes=self.settings.google_scopes,
        )
        flow.redirect_uri = self.settings.google_redirect_uri
        return flow

    def authorization_url(self) -> Tuple[str, str]:
        flow = self._flow()
        url, state = flow.authorization_url(
            access_type="offline",
            include_granted_scopes="true",
            prompt="consent",
        )
        return url, state

    def complete_flow(self, code: str, db: Session) -> str:
        flow = self._flow()
        flow.fetch_token(code=code)
        creds: Credentials = flow.credentials

        # Get user email
        oauth_service = build("oauth2", "v2", credentials=creds, cache_discovery=False)
        userinfo = oauth_service.userinfo().get().execute()
        email = userinfo["email"]

        save_credentials(db, email, creds)
        log.info("OAuth complete for %s", email)
        return email


# ---------------------------------------------------------------------------
# Token persistence
# ---------------------------------------------------------------------------


def save_credentials(db: Session, user_email: str, creds: Credentials) -> None:
    row = db.query(OAuthToken).filter(OAuthToken.user_email == user_email).one_or_none()
    expiry = creds.expiry
    if expiry is not None and expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=dt.timezone.utc)
    if row is None:
        row = OAuthToken(user_email=user_email)
        db.add(row)
    row.access_token = creds.token or ""
    row.refresh_token = creds.refresh_token or row.refresh_token
    row.token_uri = creds.token_uri or "https://oauth2.googleapis.com/token"
    row.client_id = creds.client_id or get_settings().google_client_id
    row.client_secret = creds.client_secret or get_settings().google_client_secret
    row.scopes = ",".join(creds.scopes or get_settings().google_scopes)
    row.expiry = expiry
    db.commit()


def load_credentials(db: Session, user_email: str) -> Credentials:
    row = db.query(OAuthToken).filter(OAuthToken.user_email == user_email).one_or_none()
    if row is None:
        raise RuntimeError(f"No OAuth token stored for {user_email}. Visit /auth/google first.")
    creds = Credentials(
        token=row.access_token,
        refresh_token=row.refresh_token,
        token_uri=row.token_uri,
        client_id=row.client_id,
        client_secret=row.client_secret,
        scopes=row.scopes.split(","),
    )
    if row.expiry:
        creds.expiry = row.expiry.replace(tzinfo=None)
    if not creds.valid and creds.refresh_token:
        try:
            creds.refresh(GoogleRequest())
            save_credentials(db, user_email, creds)
        except Exception:  # noqa: BLE001
            log.exception("Failed to refresh credentials for %s", user_email)
            raise
    return creds


# ---------------------------------------------------------------------------
# Retry wrapper
# ---------------------------------------------------------------------------


def _with_backoff(fn, *, max_retries: int = 5, base: float = 1.0):
    """Call `fn` with exponential backoff on 429/5xx."""
    for attempt in range(max_retries):
        try:
            return fn()
        except HttpError as exc:
            status = getattr(exc, "status_code", None) or (
                exc.resp.status if getattr(exc, "resp", None) else None
            )
            if status in (429, 500, 502, 503, 504) and attempt < max_retries - 1:
                wait = base * (2 ** attempt) + random.uniform(0, 0.5)
                log.warning("Gmail HTTP %s — retrying in %.1fs", status, wait)
                time.sleep(wait)
                continue
            raise


# ---------------------------------------------------------------------------
# Gmail client
# ---------------------------------------------------------------------------


class GmailClient:
    def __init__(self, db: Session, user_email: str, creds: Credentials) -> None:
        self.db = db
        self.user_email = user_email
        self.service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        self.settings = get_settings()
        self._label_cache: Dict[str, str] = {}

    @classmethod
    def for_user(cls, db: Session, user_email: str) -> "GmailClient":
        creds = load_credentials(db, user_email)
        return cls(db=db, user_email=user_email, creds=creds)

    # --- Labels ---------------------------------------------------------

    def list_labels(self) -> List[Dict[str, str]]:
        resp = _with_backoff(lambda: self.service.users().labels().list(userId="me").execute())
        return [{"id": l["id"], "name": l["name"]} for l in resp.get("labels", [])]

    def ensure_label(self, name: str) -> str:
        if name in self._label_cache:
            return self._label_cache[name]
        for label in self.list_labels():
            if label["name"] == name:
                self._label_cache[name] = label["id"]
                return label["id"]
        body = {
            "name": name,
            "labelListVisibility": "labelShow",
            "messageListVisibility": "show",
        }
        created = _with_backoff(
            lambda: self.service.users().labels().create(userId="me", body=body).execute()
        )
        self._label_cache[name] = created["id"]
        log.info("Created Gmail label %s", name)
        return created["id"]

    def ensure_standard_labels(self) -> Dict[str, str]:
        return {
            "important": self.ensure_label(self.settings.label_important),
            "handled": self.ensure_label(self.settings.label_handled),
            "routine": self.ensure_label(self.settings.label_routine),
        }

    def add_label(self, message_id: str, label_name: str) -> None:
        label_id = self.ensure_label(label_name)
        _with_backoff(
            lambda: self.service.users()
            .messages()
            .modify(userId="me", id=message_id, body={"addLabelIds": [label_id]})
            .execute()
        )

    def remove_label(self, message_id: str, label_name: str) -> None:
        label_id = self.ensure_label(label_name)
        _with_backoff(
            lambda: self.service.users()
            .messages()
            .modify(userId="me", id=message_id, body={"removeLabelIds": [label_id]})
            .execute()
        )

    # --- Archive / mark read -------------------------------------------

    def archive(self, message_id: str) -> None:
        if not self.settings.allow_archive_routine:
            log.info("Archive disabled by config; skipping for %s", message_id)
            return
        _with_backoff(
            lambda: self.service.users()
            .messages()
            .modify(userId="me", id=message_id, body={"removeLabelIds": ["INBOX"]})
            .execute()
        )

    def mark_read(self, message_id: str) -> None:
        if not self.settings.allow_mark_read_routine:
            log.info("Mark-read disabled by config; skipping for %s", message_id)
            return
        _with_backoff(
            lambda: self.service.users()
            .messages()
            .modify(userId="me", id=message_id, body={"removeLabelIds": ["UNREAD"]})
            .execute()
        )

    # --- Reading messages ----------------------------------------------

    def _state(self) -> GmailState:
        row = (
            self.db.query(GmailState)
            .filter(GmailState.user_email == self.user_email)
            .one_or_none()
        )
        if row is None:
            row = GmailState(user_email=self.user_email)
            self.db.add(row)
            self.db.commit()
        return row

    def current_history_id(self) -> Optional[str]:
        return self._state().history_id

    def set_history_id(self, history_id: str) -> None:
        row = self._state()
        row.history_id = history_id
        row.last_sync_at = dt.datetime.now(dt.timezone.utc)
        self.db.commit()

    def _profile(self) -> Dict[str, Any]:
        return _with_backoff(
            lambda: self.service.users().getProfile(userId="me").execute()
        )

    def list_recent_message_ids(self, max_results: int = 25) -> List[str]:
        """Fallback when we have no historyId yet — list newest INBOX msgs."""
        resp = _with_backoff(
            lambda: self.service.users()
            .messages()
            .list(userId="me", labelIds=["INBOX"], maxResults=max_results)
            .execute()
        )
        return [m["id"] for m in resp.get("messages", [])]

    def list_new_message_ids(self) -> List[str]:
        """Return message IDs that arrived since the last stored history_id.

        If no history_id is stored yet (first run), we fall back to the most
        recent INBOX messages and then store the current historyId.
        """
        state = self._state()
        if not state.history_id:
            ids = self.list_recent_message_ids()
            profile = self._profile()
            self.set_history_id(profile["historyId"])
            return ids

        try:
            resp = _with_backoff(
                lambda: self.service.users()
                .history()
                .list(
                    userId="me",
                    startHistoryId=state.history_id,
                    historyTypes=["messageAdded"],
                    labelId="INBOX",
                )
                .execute()
            )
        except HttpError as exc:
            # historyId expired (404 / 410) — reset to a safe baseline.
            log.warning("history.list failed (%s); resetting baseline.", exc)
            profile = self._profile()
            self.set_history_id(profile["historyId"])
            return []

        ids: List[str] = []
        seen: set[str] = set()
        for h in resp.get("history", []):
            for m in h.get("messagesAdded", []):
                msg = m.get("message", {})
                mid = msg.get("id")
                if mid and mid not in seen:
                    ids.append(mid)
                    seen.add(mid)

        new_history_id = resp.get("historyId") or state.history_id
        if new_history_id:
            self.set_history_id(new_history_id)
        return ids

    def get_message(self, message_id: str) -> Email:
        msg = _with_backoff(
            lambda: self.service.users()
            .messages()
            .get(userId="me", id=message_id, format="full")
            .execute()
        )
        return _parse_message(msg)

    # --- Drafts ---------------------------------------------------------

    def create_draft(self, spec: DraftSpec) -> str:
        """Insert a draft (never send). Returns draft id."""
        mime = MIMEText(spec.body, _subtype="plain", _charset="utf-8")
        mime["To"] = spec.to
        mime["Subject"] = spec.subject
        if spec.in_reply_to:
            mime["In-Reply-To"] = spec.in_reply_to
        if spec.references:
            mime["References"] = spec.references

        raw = base64.urlsafe_b64encode(mime.as_bytes()).decode("ascii")
        body: Dict[str, Any] = {"message": {"raw": raw}}
        if spec.thread_id:
            body["message"]["threadId"] = spec.thread_id

        created = _with_backoff(
            lambda: self.service.users().drafts().create(userId="me", body=body).execute()
        )
        draft_id = created.get("id", "")
        log.info("Created draft %s for thread=%s", draft_id, spec.thread_id)
        return draft_id


# ---------------------------------------------------------------------------
# Message parsing
# ---------------------------------------------------------------------------


def _header(headers: List[Dict[str, str]], name: str) -> Optional[str]:
    name_l = name.lower()
    for h in headers:
        if h.get("name", "").lower() == name_l:
            return h.get("value")
    return None


def _decode_body(data: Optional[str]) -> str:
    if not data:
        return ""
    try:
        return base64.urlsafe_b64decode(data.encode("ascii")).decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return ""


def _extract_parts(payload: Dict[str, Any]) -> Tuple[str, str]:
    """Walk the MIME tree, returning (text_body, html_body)."""
    text_parts: List[str] = []
    html_parts: List[str] = []

    def walk(part: Dict[str, Any]) -> None:
        mime_type = part.get("mimeType", "")
        body = part.get("body", {})
        data = body.get("data")
        if mime_type == "text/plain" and data:
            text_parts.append(_decode_body(data))
        elif mime_type == "text/html" and data:
            html_parts.append(_decode_body(data))
        for sub in part.get("parts", []) or []:
            walk(sub)

    walk(payload)
    return "\n".join(text_parts).strip(), "\n".join(html_parts).strip()


def _parse_message(msg: Dict[str, Any]) -> Email:
    payload = msg.get("payload", {})
    headers = payload.get("headers", [])
    text_body, html_body = _extract_parts(payload)

    received_at: Optional[dt.datetime] = None
    internal_date = msg.get("internalDate")
    if internal_date:
        try:
            received_at = dt.datetime.fromtimestamp(int(internal_date) / 1000.0, tz=dt.timezone.utc)
        except (TypeError, ValueError):
            received_at = None

    to_header = _header(headers, "To") or ""
    to_addrs = [a.strip() for a in to_header.split(",") if a.strip()]

    return Email(
        message_id=msg["id"],
        thread_id=msg["threadId"],
        from_addr=_header(headers, "From") or "",
        to_addrs=to_addrs,
        subject=_header(headers, "Subject") or "(ei aihetta)",
        snippet=msg.get("snippet", ""),
        body_text=text_body,
        body_html=html_body or None,
        received_at=received_at,
        label_ids=msg.get("labelIds", []) or [],
        history_id=msg.get("historyId"),
    )
