"""Machine-checkable policy rules: the "code verifies" half of eligibility.

Small LLMs are unreliable at comparing grades, department lists and options
(our eval showed llama3.2:3b saying ELIGIBLE ~always). So every policy section
with a checkable condition also has a rule in data/policies/rules.json that
cites the section. Auto-approval needs BOTH the LLM and these rules to say
ELIGIBLE; any disagreement goes to human approval.

Combination (most cautious wins):
  any "review"                    -> NEEDS_REVIEW
  "allow" and "approval" together -> NEEDS_REVIEW (conflicting policies)
  only "approval"                 -> NOT_ELIGIBLE (needs approval)
  only "allow"                    -> ELIGIBLE
  no rule matches                 -> None (not covered -> NEEDS_REVIEW)
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from app.domain import CatalogItem, Citation, Decision, PolicyChunk, User

REF_RE = re.compile(r"^(POL-[A-Z]+-\d{3}) v(\d+) s(\d+)$")
KNOWN_CONDITIONS = {"min_grade", "max_grade", "department", "not_department", "location"}


class PolicyRule(BaseModel):
    ref: str
    item: str
    effect: str                  # allow | approval | review
    when: dict
    reason: str

    @property
    def citation(self) -> Citation:
        m = REF_RE.fullmatch(self.ref)
        return Citation(doc_id=m.group(1), version=int(m.group(2)), section=m.group(3))


def load_rules(path: Path, chunks: list[PolicyChunk]) -> list[PolicyRule]:
    """Load rules; drop any whose section is not an ACTIVE policy chunk (e.g. superseded v1)."""
    active = {c.citation.ref for c in chunks if c.status == "active"}
    rules = [PolicyRule(**r) for r in json.loads(path.read_text(encoding="utf-8"))["rules"]]
    for r in rules:
        if r.effect not in ("allow", "approval", "review"):
            raise ValueError(f"Bad effect in rule {r.ref}: {r.effect}")
        unknown = {k for k in r.when if k not in KNOWN_CONDITIONS and not k.startswith("var:")}
        if unknown:
            raise ValueError(f"Unknown condition(s) {unknown} in rule {r.ref}")
    return [r for r in rules if r.ref in active]


def _matches(rule: PolicyRule, user: User, variables: dict[str, str]) -> bool:
    for key, expected in rule.when.items():
        if key == "min_grade" and user.grade_level < expected:
            return False
        if key == "max_grade" and user.grade_level > expected:
            return False
        if key == "department" and user.department not in expected:
            return False
        if key == "not_department" and user.department in expected:
            return False
        if key == "location" and user.location not in expected:
            return False
        if key.startswith("var:") and variables.get(key[4:], "") not in expected:
            return False
    return True


@dataclass
class RuleCheck:
    decision: Decision | None
    matched: list[PolicyRule]

    @property
    def reasons(self) -> list[str]:
        return [f"{r.reason} [{r.ref}]" for r in self.matched]

    @property
    def citations(self) -> list[Citation]:
        return [r.citation for r in self.matched]


def check_policy_rules(rules: list[PolicyRule], user: User, item: CatalogItem,
                       variables: dict[str, str]) -> RuleCheck:
    matched = [r for r in rules if r.item == item.key and _matches(r, user, variables)]
    effects = {r.effect for r in matched}
    if "review" in effects or {"allow", "approval"} <= effects:
        decision = Decision.NEEDS_REVIEW
    elif "approval" in effects:
        decision = Decision.NOT_ELIGIBLE
    elif "allow" in effects:
        decision = Decision.ELIGIBLE
    else:
        decision = None
    return RuleCheck(decision=decision, matched=matched)
