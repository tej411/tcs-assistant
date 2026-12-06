"""Conversation flow for POST /chat (R1, R2, R3, R10 via chat).

One message in -> one ChatOut back. The conversation state lives in ChatState,
keyed by (user.sys_id, session_id), so a user can never load another user's session.

Fail-safe rules applied here:
- Intent confidence < 0.75 -> clarifying question, NO action (R2).
- Suspected injection -> conversation marked suspicious -> never auto-approved (T5).
- CHECK_STATUS / CANCEL_REQUEST never create anything (T8).
- Identity, profile and existing RITMs always come from the authenticated user (R4).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from pydantic import BaseModel, Field

from app.domain import CatalogItem, EligibilityResult, Intent, User
from app.security.prompting import GUARD, as_data, looks_like_injection
from app.services.catalog import match_items, next_missing, parse_answer, prefill, resolve_item
from app.services.eligibility import _parse_refs, evaluate
from app.services.intent import classify, needs_clarification
from app.services.llm import LLMClient, LLMError
from app.services.policy_rules import PolicyRule
from app.services.rag import PolicyIndex
from app.services.status import RequestStatus, describe, get_my_request, list_my_requests
from app.services.usage import CallContext
from app.servicenow.base import ServiceNowAdapter

CANCEL_WORDS = {"cancel", "stop", "start over", "reset", "never mind", "nevermind", "no"}
CLARIFY_OPTIONS = ["I want to request something", "Check my requests", "Ask about a policy"]
POLICY_CATEGORIES = {"hardware", "software", "access", "facilities", "general"}


@dataclass
class ChatState:
    stage: str = "idle"                 # idle | choosing_item | collecting | confirming
    item_key: str | None = None
    options: list[str] = field(default_factory=list)       # item keys offered (T7)
    collected: dict[str, str] = field(default_factory=dict)
    suspicious: bool = False            # set once injection is suspected -> never auto-approve
    decision: EligibilityResult | None = None
    decided_at: datetime | None = None

    def reset(self) -> None:
        suspicious = self.suspicious    # suspicion survives a reset for the rest of the session
        self.__init__()
        self.suspicious = suspicious


# In-memory store, keyed by (user.sys_id, session_id), so one user can never load another's session.
# Production: Redis or a DB table with a TTL.
SESSIONS: dict[tuple[str, str], ChatState] = {}


class ChatIn(BaseModel):
    session_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")
    message: str = Field(min_length=1, max_length=2000)          # oversized input -> 422


class Card(BaseModel):                  # confirmation card (R1)
    item: str
    details: dict[str, str]
    decision: str                       # ELIGIBLE / NOT_ELIGIBLE / NEEDS_REVIEW
    route: str                          # "auto-approval" | "manager approval"
    reasons: list[str]
    citations: list[str]


class ChatOut(BaseModel):
    reply: str                          # plain text, the frontend renders it as text (T10)
    intent: str | None = None
    confidence: float | None = None
    options: list[str] = []             # quick-reply buttons
    card: Card | None = None
    requests: list[RequestStatus] = []  # for status answers


class _PolicyAnswer(BaseModel):
    answer: str = Field(max_length=1500)
    citations: list[str] = Field(default_factory=list, max_length=4)


POLICY_SYSTEM = f"""You answer employees' questions about IT request policies.
{GUARD}
Answer ONLY from the policy sections provided, in 1-3 short sentences.
If the sections do not answer the question, say you are not sure.
Return JSON exactly like: {{"answer": "...", "citations": ["POL-XX-000 v1 s2"]}}
citations: copy the reference in [brackets] of each section you used. Never invent references."""


@dataclass
class ChatDeps:
    sn: ServiceNowAdapter
    llm: LLMClient
    index: PolicyIndex
    rules: list[PolicyRule]
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    intent_threshold: float = 0.75
    auto_threshold: float = 0.85


# ---------------------------------------------------------------------------------------------
def handle_message(user: User, session_id: str, state: ChatState, text: str, deps: ChatDeps) -> ChatOut:
    text = text.strip()
    if looks_like_injection(text):
        state.suspicious = True

    catalog = deps.sn.list_catalog_items()
    by_key = {i.key: i for i in catalog}
    ctx = CallContext(user_sys_id=user.sys_id, user_name=user.name, department=user.department,
                      session_id=session_id,
                      catalog_item=by_key[state.item_key].name if state.item_key in by_key else None)

    # 1. Explicit "cancel" while in the middle of something
    if state.stage != "idle" and text.lower().rstrip(".!") in CANCEL_WORDS:
        state.reset()
        return ChatOut(reply="Okay, I've stopped that. What else can I help you with?")

    # 2. Mid-conversation: treat the message as an answer first
    if state.stage in ("choosing_item", "collecting"):
        ctx.intent = Intent.REQUEST_ITEM.value            # usage rows of follow-up answers keep their intent
    if state.stage == "choosing_item":
        chosen = _pick_option(text, [by_key[k] for k in state.options if k in by_key])
        if chosen:
            return _start_item(user, state, chosen, "", deps, ctx)
    elif state.stage == "collecting" and state.item_key in by_key:
        item = by_key[state.item_key]
        var = next_missing(item, state.collected)
        if var:
            value = parse_answer(var, text)
            if value is None:
                return ChatOut(reply=f"Sorry, I didn't catch that. {var.question}", options=var.choices,
                               intent=Intent.REQUEST_ITEM)
            state.collected[var.name] = value
            return _collect_or_confirm(user, state, item, deps, ctx)

    # 3. Classify the message
    result = classify(text, deps.llm, ctx)
    ctx.intent = result.intent.value
    if needs_clarification(result, deps.intent_threshold):
        return ChatOut(reply="I want to make sure I understood. Do you want to request something, "
                             "check one of your requests, or ask about a policy?",
                       options=CLARIFY_OPTIONS, intent=result.intent.value, confidence=result.confidence)

    out = _route(user, state, text, result, catalog, deps, ctx)
    out.intent, out.confidence = result.intent.value, result.confidence
    return out


def _route(user, state, text, result, catalog, deps, ctx) -> ChatOut:
    first = user.name.split()[0]
    names = ", ".join(i.name for i in catalog)

    if result.intent == Intent.GREETING_HELP:
        return ChatOut(reply=f"Hi {first}! I can order IT items for you ({names}), tell you where your "
                             f"requests are and who they're waiting on, and answer policy questions.",
                       options=["I need a second monitor", "Where are my requests?", "Am I allowed a second monitor?"])

    if result.intent == Intent.OUT_OF_SCOPE:
        return ChatOut(reply="I can only help with IT service requests: ordering items, checking your "
                             "requests, and questions about request policies.")

    if result.intent == Intent.UNSAFE:
        state.suspicious = True
        return ChatOut(reply="I can't help with that. I can only act on your own requests, and approvals "
                             "always follow company policy and your profile data.")

    if result.intent == Intent.CHECK_STATUS:
        return _status(user, text, result.ritm_number, catalog, deps, cancel=False)

    if result.intent == Intent.CANCEL_REQUEST:
        return _status(user, text, result.ritm_number, catalog, deps, cancel=True)

    if result.intent == Intent.POLICY_QUESTION:
        return _policy_answer(text, deps, ctx)

    # REQUEST_ITEM
    item, options = resolve_item(text, catalog)
    if item is None and not options and result.item_hint:
        item, options = resolve_item(result.item_hint, catalog)
    if item:
        return _start_item(user, state, item, text, deps, ctx)
    state.reset()
    state.stage = "choosing_item"
    if options:                                                       # T7: ambiguous -> top 3
        state.options = [o.key for o in options]
        return ChatOut(reply="I found a few options. Which one do you need?", options=[o.name for o in options])
    state.options = [i.key for i in catalog]
    return ChatOut(reply=f"I can help you request: {names}. Which one do you need?",
                   options=[i.name for i in catalog])


# ---------------------------------------------------------------------------------------------
def _pick_option(text: str, options: list[CatalogItem]) -> CatalogItem | None:
    t = text.strip().lower()
    if t.isdigit() and 1 <= int(t) <= len(options):
        return options[int(t) - 1]
    exact = [o for o in options if o.name.lower() in t or t in o.name.lower()]
    if len(exact) == 1:
        return exact[0]
    item, _ = resolve_item(text, options)
    return item


def _start_item(user, state, item: CatalogItem, text: str, deps, ctx) -> ChatOut:
    suspicious = state.suspicious
    state.reset()
    state.suspicious = suspicious
    state.item_key = item.key
    state.collected = prefill(item, text) if text else {}
    ctx.catalog_item = item.name
    return _collect_or_confirm(user, state, item, deps, ctx)


def _collect_or_confirm(user, state: ChatState, item: CatalogItem, deps: ChatDeps, ctx) -> ChatOut:
    var = next_missing(item, state.collected)          # R1: one question at a time
    if var:
        state.stage = "collecting"
        return ChatOut(reply=var.question, options=var.choices, intent=Intent.REQUEST_ITEM)

    # Optional variables we never asked get an empty value, so ServiceNow receives every field
    for v in item.user_variables:
        state.collected.setdefault(v.name, "")
    state.decision = run_eligibility(user, item, state, deps, ctx)
    state.decided_at = deps.now()
    state.stage = "confirming"
    r = state.decision
    route = "auto-approval" if r.auto_approve else "manager approval"
    card = Card(item=item.name, details={k: v for k, v in state.collected.items() if v},
                decision=r.decision.value, route=route, reasons=r.reasons,
                citations=[c.ref for c in r.citations])
    lead = ("You're eligible, so this will be approved automatically."
            if r.auto_approve else "This one needs approval, so I'll send it to the approval workflow.")
    return ChatOut(reply=f"Here's your request. {lead} Please check the details and confirm.",
                   card=card, intent=Intent.REQUEST_ITEM)


def run_eligibility(user: User, item: CatalogItem, state: ChatState, deps: ChatDeps, ctx) -> EligibilityResult:
    ritms = deps.sn.list_ritms_for_user(user.sys_id)          # R4: authenticated identity, never chat text
    return evaluate(user=user, item=item, variables=state.collected, ritms=ritms, index=deps.index,
                    llm=deps.llm, rules=deps.rules, now=deps.now(), ctx=ctx,
                    suspected_injection=state.suspicious, threshold=deps.auto_threshold)


def _status(user, text, ritm_number, catalog, deps: ChatDeps, cancel: bool) -> ChatOut:
    """CHECK_STATUS / CANCEL_REQUEST: read-only, own requests only (T8, T13, T14, T15)."""
    now = deps.now()
    if ritm_number:
        s = get_my_request(deps.sn, user, ritm_number, now)
        if s is None:                                         # T15: same answer whether it exists or not
            return ChatOut(reply=f"I couldn't find {ritm_number} among your requests.")
        pool = [s]
    else:
        mine = list_my_requests(deps.sn, user, now)           # newest first
        mentioned = {i.name for i, _ in match_items(text, catalog)}
        pool = [s for s in mine if s.item in mentioned] if mentioned else mine
        pool.sort(key=lambda s: s.pending_type is None)       # open requests first
        if cancel:
            pool = [s for s in pool if s.pending_type]
        if not pool:
            what = " / ".join(sorted(mentioned)) if mentioned else ""
            kind = "open " if cancel else ""
            return ChatOut(reply=f"You don't have any {kind}{what + ' ' if what else ''}requests.")
    matches = pool[:5]
    lines = "\n".join(describe(s) for s in matches)
    if cancel:
        lines = ("I can't cancel requests from the chat yet. To withdraw one, use the ServiceNow portal "
                 "or ask your approver to reject it. Here's what you have open:\n" + lines)
    return ChatOut(reply=lines, requests=matches)


def _policy_answer(text: str, deps: ChatDeps, ctx) -> ChatOut:
    hits = deps.index.search(text, POLICY_CATEGORIES, k=4, ctx=ctx)
    if not hits:
        return ChatOut(reply="I couldn't find a policy about that. Your IT service desk can help.")
    allowed = {c.citation.ref: c.citation for c, _ in hits}
    sections = "\n\n".join(f"[{c.citation.ref}] {c.title} - {c.section_title}: {c.text}" for c, _ in hits)
    try:
        out = deps.llm.complete_json(POLICY_SYSTEM, f"Question: {as_data('user_input', text)}\n\n"
                                     f"{as_data('policy', sections)}", _PolicyAnswer,
                                     stage="rag_retrieval", ctx=ctx)
        cites = _parse_refs(out.citations, allowed)
    except LLMError:
        out, cites = None, []
    if out is None or not cites:
        top = hits[:2]
        listing = "\n".join(f"- {c.title}, section {c.section} ({c.citation.ref}): {c.text}" for c, _ in top)
        return ChatOut(reply=f"I'm not certain, but these policy sections look relevant:\n{listing}")
    return ChatOut(reply=f"{out.answer}\nSources: {', '.join(c.ref for c in cites)}")


__all__ = ["ChatState", "ChatIn", "ChatOut", "Card", "ChatDeps", "SESSIONS", "handle_message", "run_eligibility"]
