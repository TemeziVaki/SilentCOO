"""Thin litellm wrapper that logs every call to the LLMCall table."""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, List, Optional

import litellm
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import LLMCall

log = logging.getLogger("app.pipeline.llm")


def _ensure_api_keys() -> None:
    s = get_settings()
    if s.openai_api_key:
        litellm.openai_key = s.openai_api_key
    if s.anthropic_api_key:
        litellm.anthropic_key = s.anthropic_api_key


def call_llm(
    *,
    db: Session,
    purpose: str,
    model: str,
    messages: List[Dict[str, str]],
    user_email: Optional[str] = None,
    json_mode: bool = False,
    temperature: float = 0.2,
    max_tokens: int = 1500,
    extra: Optional[Dict[str, Any]] = None,
) -> str:
    """Call an LLM via litellm. Returns the text content and logs the call."""
    _ensure_api_keys()
    started = time.monotonic()
    prompt_text = json.dumps(messages, ensure_ascii=False)
    response_text: str = ""
    error: Optional[str] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None

    kwargs: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    try:
        resp = litellm.completion(**kwargs)
        choice = resp["choices"][0]
        response_text = choice["message"]["content"] or ""
        usage = resp.get("usage") or {}
        prompt_tokens = usage.get("prompt_tokens")
        completion_tokens = usage.get("completion_tokens")
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
        log.exception("LLM call failed (purpose=%s model=%s)", purpose, model)
        raise
    finally:
        latency_ms = int((time.monotonic() - started) * 1000)
        try:
            db.add(
                LLMCall(
                    user_email=user_email,
                    purpose=purpose,
                    model=model,
                    prompt=prompt_text,
                    response=response_text,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_ms=latency_ms,
                    error=error,
                    extra=extra,
                )
            )
            db.commit()
        except Exception:  # noqa: BLE001
            log.exception("Failed to log LLM call")
            db.rollback()

    return response_text


def parse_json_strict(text: str) -> Dict[str, Any]:
    """Parse a JSON object; tolerate ```json fences."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        # remove possible "json" prefix
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
        cleaned = cleaned.strip()
    return json.loads(cleaned)
