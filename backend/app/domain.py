"""Domain models used everywhere in the backend.

ServiceNow records are converted into these (see servicenow/mapping.py), so the
rest of the code never depends on raw ServiceNow JSON.
"""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class Decision(StrEnum):
    ELIGIBLE = "ELIGIBLE"
    NOT_ELIGIBLE = "NOT_ELIGIBLE"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class Intent(StrEnum):
    REQUEST_ITEM = "REQUEST_ITEM"
    CHECK_STATUS = "CHECK_STATUS"
    CANCEL_REQUEST = "CANCEL_REQUEST"
    POLICY_QUESTION = "POLICY_QUESTION"
    GREETING_HELP = "GREETING_HELP"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"
    UNSAFE = "UNSAFE"


class User(BaseModel):
    sys_id: str
    key: str = ""
    name: str
    email: str
    department: str
    title: str
    location: str
    grade: str                 # "C1".."C6"
    manager_sys_id: str = ""
    manager_name: str = ""
    active: bool
    roles: list[str] = []

    @property
    def grade_level(self) -> int:
        return int(self.grade.lstrip("C"))

    @property
    def is_contractor(self) -> bool:
        return self.title.lower().startswith("contractor")

    @property
    def is_admin(self) -> bool:
        return "admin" in self.roles


class Variable(BaseModel):
    name: str
    question: str
    type: str                  # "choice" | "string"
    choices: list[str] = []
    mandatory: bool = False
    system: bool = False       # ai_* variables are set by the app, never asked


class CatalogItem(BaseModel):
    sys_id: str
    key: str = ""
    name: str
    short_description: str = ""
    category: str
    policy_category: str
    refresh_months: int = 0
    keywords: list[str] = []
    duplicate_variables: list[str] = []
    variables: list[Variable] = []

    @property
    def user_variables(self) -> list[Variable]:
        return [v for v in self.variables if not v.system]


class Ritm(BaseModel):
    sys_id: str
    number: str
    request_number: str = ""
    item_sys_id: str
    item_name: str
    requested_for_sys_id: str
    opened_at: datetime
    updated_at: datetime | None = None
    state: str                 # "1" open, "2" work in progress, "3" closed complete, "4" closed incomplete, "7" closed skipped
    stage: str
    approval: str              # requested | approved | rejected | not requested
    variables: dict[str, str] = {}
    correlation_id: str = ""   # we store our ai_decision_id here for idempotent retries

    @property
    def is_open(self) -> bool:
        return self.state in ("-5", "1", "2") and self.approval != "rejected"

    @property
    def is_fulfilled(self) -> bool:
        return self.state == "3"


class Approval(BaseModel):
    sys_id: str
    ritm_sys_id: str
    approver_sys_id: str
    approver_name: str
    state: str                 # requested | approved | rejected
    created_at: datetime
    updated_at: datetime | None = None


class Task(BaseModel):
    sys_id: str
    number: str
    ritm_sys_id: str
    group: str
    assignee: str
    state: str                 # "1" open, "2" work in progress, "3" closed complete
    created_at: datetime

    @property
    def is_open(self) -> bool:
        return self.state in ("-5", "1", "2")


class Citation(BaseModel):
    doc_id: str
    version: int
    section: str

    @property
    def ref(self) -> str:
        return f"{self.doc_id} v{self.version} s{self.section}"


class PolicyChunk(BaseModel):
    doc_id: str
    title: str
    version: int
    category: str
    status: str                # active | superseded
    section: str               # "2"
    section_title: str
    text: str

    @property
    def citation(self) -> Citation:
        return Citation(doc_id=self.doc_id, version=self.version, section=self.section)


class EligibilityResult(BaseModel):
    decision_id: str
    decision: Decision
    confidence: float = Field(ge=0.0, le=1.0)
    reasons: list[str]
    citations: list[Citation] = []
    source: str                # "hard_rule" | "llm" | "fail_safe" | "no_policy"
    auto_approve: bool = False

    @property
    def policy_refs(self) -> str:
        return ", ".join(c.ref for c in self.citations)
