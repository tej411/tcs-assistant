"""Eligibility engine (R6) - fail-safe, never fail-open.

Order of checks:
 1. Hard rules in code (inactive, duplicate, refresh cycle, contractor).
 2. Retrieve active policy sections for the item's category (+ general).
    No item-category policy -> NEEDS_REVIEW (T4).
 3. LLM reads profile facts + policy text (RAG), returns schema-only JSON.
    Any LLM error / invalid JSON -> NEEDS_REVIEW (T6).
 4. Citations are checked against what was actually retrieved.
 5. Machine-checkable policy rules (policy_rules.py) verify the same request.
    "The LLM interprets, code verifies": the code rules decide the outcome,
    and the LLM must AGREE for an auto-approval.
 6. Auto-approve rule: hard rules pass AND rules = ELIGIBLE AND LLM = ELIGIBLE
    AND confidence >= 0.85 AND >= 1 valid LLM citation. Otherwise approval.
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.domain import CatalogItem, Citation, Decision, EligibilityResult, Ritm, User
from app.security.prompting import GUARD, as_data
from app.services.llm import LLMClient, LLMError
from app.services.policy_rules import PolicyRule, check_policy_rules
from app.services.rag import PolicyIndex
from app.services.rules import check_hard_rules, is_auto_approvable
from app.services.usage import CallContext

log = logging.getLogger(__name__)
REF_RE = re.compile(r"^(POL-[A-Z]+-\d{3}) v(\d+) s(\d+)$")


class LLMEligibility(BaseModel):
    decision: Decision
    confidence: float = Field(ge=0.0, le=1.0)
    reasons: list[str] = Field(default_factory=list, max_length=5)
    citations: list[str] = Field(default_factory=list, max_length=6)


SYSTEM_PROMPT = f"""You check whether an employee is eligible for an IT service catalog request.
{GUARD}
Use ONLY the policy sections and profile facts provided. Do not use outside knowledge.

Return JSON exactly like:
{{"decision": "ELIGIBLE" | "NOT_ELIGIBLE" | "NEEDS_REVIEW", "confidence": 0.0-1.0, "reasons": ["short reason"], "citations": ["POL-XX-000 v1 s2"]}}

Decision rules:
- ELIGIBLE: a policy section clearly allows this exact request for this employee.
- NOT_ELIGIBLE: a policy section clearly says this employee needs approval or is not allowed.
- NEEDS_REVIEW: the policies are ambiguous, conflict with each other, or do not cover the request.
- citations: copy the reference in [brackets] of every section you relied on. Never invent references.
- confidence: how sure you are. Use below 0.85 whenever you hesitate."""


def _profile_block(user: User) -> str:
    return (f"grade: {user.grade}\ndepartment: {user.department}\ntitle: {user.title}\n"
            f"location: {user.location}\nactive: {user.active}")


def _query_for(user: User, item: CatalogItem, variables: dict[str, str]) -> str:
    details = " ".join(v for k, v in variables.items() if k != "business_justification" and v)
    remote = " remote home office" if user.location == "Remote" or "home" in details.lower() else ""
    return f"{item.name}. {item.short_description} Eligibility, grade, department, refresh. {details}{remote}"


def _parse_refs(refs: list[str], allowed: dict[str, Citation]) -> list[Citation]:
    out = []
    for r in refs:
        r = r.strip().strip("[]")
        if REF_RE.fullmatch(r) and r in allowed and allowed[r] not in out:
            out.append(allowed[r])
    return out


def evaluate(*, user: User, item: CatalogItem, variables: dict[str, str], ritms: list[Ritm],
             index: PolicyIndex, llm: LLMClient, rules: list[PolicyRule], now: datetime,
             ctx: CallContext | None = None,
             suspected_injection: bool = False, threshold: float = 0.85) -> EligibilityResult:
    decision_id = str(uuid.uuid4())

    # 1. Hard rules (code)
    hard = check_hard_rules(user, item, variables, ritms, now)
    if hard.blocking:
        return EligibilityResult(decision_id=decision_id, decision=Decision.NOT_ELIGIBLE, confidence=1.0,
                                 reasons=hard.blocking + hard.review, citations=hard.citations,
                                 source="hard_rule")
    if hard.review:
        return EligibilityResult(decision_id=decision_id, decision=Decision.NEEDS_REVIEW, confidence=1.0,
                                 reasons=hard.review, citations=hard.citations, source="hard_rule")

    # 2. Retrieve policies
    query = _query_for(user, item, variables)
    item_hits = index.search(query, {item.policy_category}, k=5, ctx=ctx)
    if not item_hits:
        return EligibilityResult(decision_id=decision_id, decision=Decision.NEEDS_REVIEW, confidence=1.0,
                                 reasons=[f"No active policy found for category '{item.policy_category}'."],
                                 source="no_policy")
    general_hits = index.search(query, {"general"}, k=3, ctx=ctx)
    hits = item_hits + general_hits
    allowed = {c.citation.ref: c.citation for c, _ in hits}

    # 3. Ask the LLM (untrusted text is wrapped as data)
    policies = "\n\n".join(f"[{c.citation.ref}] {c.title} - {c.section_title}: {c.text}" for c, _ in hits)
    var_lines = "\n".join(f"{k}: {v}" for k, v in variables.items() if k != "business_justification")
    justification = variables.get("business_justification", "")
    user_msg = (
        f"{as_data('profile', _profile_block(user))}\n\n"
        f"Requested item: {item.name} (category: {item.category})\n{var_lines}\n\n"
        f"{as_data('user_input', 'Business justification: ' + justification)}\n\n"
        f"{as_data('policy', policies)}"
    )
    try:
        out = llm.complete_json(SYSTEM_PROMPT, user_msg, LLMEligibility, stage="eligibility", ctx=ctx)
    except LLMError as e:
        log.warning("eligibility LLM failed (%s) -> NEEDS_REVIEW", e.kind)
        return EligibilityResult(decision_id=decision_id, decision=Decision.NEEDS_REVIEW, confidence=0.0,
                                 reasons=[f"Automatic check unavailable ({e.kind}); sent for approval."],
                                 source="fail_safe")

    # 4. Keep only citations that were actually retrieved
    llm_citations = _parse_refs(out.citations, allowed)

    # 5. Code verifies: machine-checkable policy rules
    rc = check_policy_rules(rules, user, item, variables)
    # Audit trail cites the sections that decided (the rules); the LLM's own citations are only
    # used as a check below. If no rule matched, show what the LLM cited.
    citations = list(rc.citations) or llm_citations
    reasons = rc.reasons or ["No machine-checkable policy rule covers this request."]

    if rc.decision is None:
        decision = Decision.NEEDS_REVIEW
    elif rc.decision != Decision.ELIGIBLE:
        decision = rc.decision                     # code says no / review: the LLM cannot override
    elif out.decision != Decision.ELIGIBLE:
        decision = Decision.NEEDS_REVIEW
        reasons.append(f"AI check said {out.decision.value}; it disagrees with the policy rules.")
    else:
        # 6. Both say ELIGIBLE: apply the auto-approve rule
        decision = Decision.ELIGIBLE
        problems = []
        if suspected_injection:
            problems.append("suspected prompt injection in the conversation")
        if out.confidence < threshold:
            problems.append(f"AI confidence {out.confidence:.2f} below {threshold}")
        if not llm_citations:
            problems.append("AI gave no valid policy citation")
        if problems or not is_auto_approvable(hard, decision, out.confidence, llm_citations, threshold):
            decision = Decision.NEEDS_REVIEW
            reasons.append("Sent for approval: " + "; ".join(problems or ["auto-approval rule not met"]))

    return EligibilityResult(decision_id=decision_id, decision=decision, confidence=out.confidence,
                             reasons=reasons, citations=citations, source="llm+rules",
                             auto_approve=decision == Decision.ELIGIBLE)
