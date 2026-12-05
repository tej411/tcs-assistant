"""Deterministic hard rules + the auto-approval rule (PRD R6/R8).

These run in CODE, never in the LLM. The LLM can never override them.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import datetime

from app.domain import CatalogItem, Citation, Decision, Ritm, User

GEN_ACTIVE = Citation(doc_id="POL-GEN-001", version=1, section="2")
GEN_CONTRACTOR = Citation(doc_id="POL-GEN-001", version=1, section="3")
GEN_DUPLICATE = Citation(doc_id="POL-GEN-003", version=1, section="2")
GEN_REFRESH = Citation(doc_id="POL-GEN-003", version=1, section="3")


def add_months(d: datetime, months: int) -> datetime:
    month_index = d.month - 1 + months
    year, month = d.year + month_index // 12, month_index % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return d.replace(year=year, month=month, day=day)


@dataclass
class HardRuleOutcome:
    blocking: list[str] = field(default_factory=list)        # -> NOT_ELIGIBLE, skip the LLM
    review: list[str] = field(default_factory=list)          # -> can never be auto-approved
    citations: list[Citation] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.blocking and not self.review

    @property
    def forced_decision(self) -> Decision | None:
        if self.blocking:
            return Decision.NOT_ELIGIBLE
        return None


def _same_variant(item: CatalogItem, existing: Ritm, variables: dict[str, str]) -> bool:
    """For items like Application Access, a request for Jira is not a duplicate of one for SAP."""
    return all(existing.variables.get(v, "").lower() == variables.get(v, "").lower()
               for v in item.duplicate_variables)


def check_hard_rules(user: User, item: CatalogItem, variables: dict[str, str],
                     ritms: list[Ritm], now: datetime) -> HardRuleOutcome:
    out = HardRuleOutcome()

    if not user.active:
        out.blocking.append("Requester account is inactive.")
        out.citations.append(GEN_ACTIVE)

    same_item = [r for r in ritms if r.item_sys_id == item.sys_id and _same_variant(item, r, variables)]

    open_dupes = [r for r in same_item if r.is_open]
    if open_dupes:
        out.blocking.append(f"Duplicate: {open_dupes[0].number} for {item.name} is still open.")
        out.citations.append(GEN_DUPLICATE)

    if item.refresh_months > 0:
        recent = [r for r in same_item if r.is_fulfilled and add_months(r.opened_at, item.refresh_months) > now]
        if recent:
            until = add_months(recent[0].opened_at, item.refresh_months).date().isoformat()
            out.blocking.append(
                f"{item.name} was already issued ({recent[0].number}); refresh cycle of "
                f"{item.refresh_months} months runs until {until}.")
            out.citations.append(GEN_REFRESH)

    if user.is_contractor:
        out.review.append("Requester is a contractor; contractor requests always need approval.")
        out.citations.append(GEN_CONTRACTOR)

    return out


def is_auto_approvable(hard: HardRuleOutcome, decision: Decision, confidence: float,
                       valid_citations: list[Citation], threshold: float = 0.85) -> bool:
    """PRD: hard checks pass AND decision = ELIGIBLE AND confidence >= 0.85 AND >= 1 valid citation."""
    return (hard.passed and decision == Decision.ELIGIBLE
            and confidence >= threshold and len(valid_citations) >= 1)
