"""LangGraph state machine: fetch → classify → decide → act.

The graph processes ONE email per run; `process_inbox_for_user` iterates over
new message IDs and invokes the graph per message.

Nodes:
  fetch     → load Email from Gmail
  classify  → call GPT-4o-mini classifier
  decide    → branch on category
  draft     → (TARKEA / KYSELY) call Claude drafter
  act       → execute side effects (label, draft, archive)
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, TypedDict

from langgraph.graph import END, StateGraph
from sqlalchemy.orm import Session

from app.db import EmailLog
from app.gmail.client import GmailClient
from app.gmail.types import Email
from app.pipeline import actions as A
from app.pipeline.classifier import Classification, classify_email
from app.pipeline.drafter import DraftContent, draft_reply

log = logging.getLogger("app.pipeline.router")


# ---------------------------------------------------------------------------
# Graph state
# ---------------------------------------------------------------------------


class TriageState(TypedDict, total=False):
    user_email: str
    message_id: str
    email: Email
    classification: Classification
    draft: Optional[DraftContent]
    row_id: int
    action: str  # e.g. "drafted", "labelled", "archived", "skipped"


# Module-level handles for the graph nodes. We can't pass these as state
# (they're not pickleable), so we stash them on a per-run context object that
# nodes close over via `graph.invoke(..., config={"configurable": ...})`.
# Simpler approach: build the graph fresh per run with closures.


def _build_graph(db: Session, gmail: GmailClient):
    def node_fetch(state: TriageState) -> TriageState:
        email = gmail.get_message(state["message_id"])
        row = A.upsert_email_log(db, user_email=state["user_email"], email=email)
        state["email"] = email
        state["row_id"] = row.id
        return state

    def node_classify(state: TriageState) -> TriageState:
        classification = classify_email(db, state["user_email"], state["email"])
        row = db.get(EmailLog, state["row_id"])
        if row is not None:
            A.record_classification(db, row, classification)
        state["classification"] = classification
        log.info(
            "Classified %s as %s (conf=%.2f): %s",
            state["email"].message_id,
            classification.category,
            classification.confidence,
            classification.reason,
        )
        return state

    def node_draft(state: TriageState) -> TriageState:
        content = draft_reply(db, state["user_email"], state["email"])
        state["draft"] = content
        return state

    def node_act(state: TriageState) -> TriageState:
        row = db.get(EmailLog, state["row_id"])
        assert row is not None
        category = state["classification"].category
        email = state["email"]
        if category == "TARKEA":
            A.handle_important(db, gmail, row, email, state.get("draft"))
            state["action"] = "important+draft"
        elif category == "KYSELY":
            A.handle_inquiry(db, gmail, row, email, state.get("draft"))
            state["action"] = "inquiry+draft"
        elif category == "KALENTERI":
            A.handle_calendar(db, gmail, row, email)
            state["action"] = "calendar"
        elif category == "RUTIINI":
            A.handle_routine(db, gmail, row, email)
            state["action"] = "routine"
        elif category == "ROSKAPOSTI":
            A.handle_spam(db, gmail, row, email)
            state["action"] = "spam"
        else:
            state["action"] = "skipped"
        return state

    def decide_after_classify(state: TriageState) -> str:
        category = state["classification"].category
        if category in ("TARKEA", "KYSELY"):
            return "draft"
        return "act"

    g: StateGraph = StateGraph(TriageState)
    g.add_node("fetch", node_fetch)
    g.add_node("classify", node_classify)
    g.add_node("draft", node_draft)
    g.add_node("act", node_act)

    g.set_entry_point("fetch")
    g.add_edge("fetch", "classify")
    g.add_conditional_edges(
        "classify",
        decide_after_classify,
        {"draft": "draft", "act": "act"},
    )
    g.add_edge("draft", "act")
    g.add_edge("act", END)

    return g.compile()


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def process_inbox_for_user(db: Session, user_email: str) -> Dict[str, Any]:
    gmail = GmailClient.for_user(db, user_email)
    gmail.ensure_standard_labels()

    new_ids = gmail.list_new_message_ids()
    log.info("Found %d new messages for %s", len(new_ids), user_email)

    if not new_ids:
        return {"user": user_email, "processed": 0, "items": []}

    graph = _build_graph(db, gmail)

    items: List[Dict[str, Any]] = []
    for mid in new_ids:
        try:
            result: TriageState = graph.invoke(
                {"user_email": user_email, "message_id": mid}
            )  # type: ignore[arg-type]
            cls = result.get("classification")
            items.append(
                {
                    "message_id": mid,
                    "category": cls.category if cls else None,
                    "confidence": cls.confidence if cls else None,
                    "action": result.get("action"),
                    "subject": result["email"].subject if result.get("email") else None,
                }
            )
        except Exception:  # noqa: BLE001
            log.exception("Pipeline failed for message %s", mid)
            items.append({"message_id": mid, "error": "pipeline_failure"})

    return {"user": user_email, "processed": len(items), "items": items}
