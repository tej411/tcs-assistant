import pytest

from app.domain import Decision, EligibilityResult, Citation
from app.services.status import describe, get_my_request, list_my_requests
from app.services.submission import InMemoryIdempotencyStore, SubmissionFailed, submit_request
from app.servicenow.base import ServiceNowUnavailable
from app.servicenow.mock import MockServiceNow
from tests.conftest import DATA


def _result(decision=Decision.ELIGIBLE, auto=True, did="dec-1"):
    return EligibilityResult(decision_id=did, decision=decision, confidence=0.93, reasons=["ok"],
                             citations=[Citation(doc_id="POL-HW-001", version=2, section="2")],
                             source="llm", auto_approve=auto)


VARS = {"monitor_size": "27 inch", "delivery_location": "Office", "business_justification": "x"}


def test_t13_pending_approver(sn, user, now):
    s = get_my_request(sn, user("U09"), "RITM0010004", now)
    assert s.pending_type == "approval" and s.pending_with == ["Ravi Menon"]
    assert s.pending_hours > 0 and "Ravi Menon" in describe(s)


def test_t14_fulfilment_group_and_assignee(sn, user, now):
    s = get_my_request(sn, user("U10"), "RITM0010005", now)
    assert s.pending_type == "fulfilment"
    assert s.pending_with == ["IT Hardware Fulfilment / Thijs Prins"]


def test_t15_other_users_ritm_not_returned(sn, user, now):
    assert get_my_request(sn, user("U11"), "RITM0010005", now) is None
    assert all(s.number != "RITM0010005" for s in list_my_requests(sn, user("U11"), now))


def test_t1_eligible_request_is_auto_approved_by_flow(sn, user, item):
    store = InMemoryIdempotencyStore()
    ritm = submit_request(sn, store, idempotency_key="k1", item=item("monitor"), user=user("U01"),
                          collected=VARS, result=_result())
    assert ritm.approval == "approved"
    assert ritm.variables["ai_eligibility"] == "ELIGIBLE"
    assert "POL-HW-001 v2 s2" in sn.work_notes[ritm.sys_id][0]          # R9 audit note


def test_t2_not_eligible_goes_to_manager_approval(sn, user, item, now):
    ritm = submit_request(sn, InMemoryIdempotencyStore(), idempotency_key="k2", item=item("monitor"),
                          user=user("U02"), collected=VARS,
                          result=_result(Decision.NOT_ELIGIBLE, auto=False))
    assert ritm.approval == "requested"
    s = get_my_request(sn, user("U02"), ritm.number, now)
    assert s.pending_with == ["Sophie Laurent"]


def test_t11_double_click_creates_one_ritm(sn, user, item):
    store = InMemoryIdempotencyStore()
    kw = dict(idempotency_key="same-key", item=item("monitor"), user=user("U01"), collected=VARS)
    a = submit_request(sn, store, result=_result(did="dec-a"), **kw)
    b = submit_request(sn, store, result=_result(did="dec-b"), **kw)   # second click, new decision id
    assert a.number == b.number
    assert len([r for r in sn.tables["sc_req_item"] if r.get("correlation_id")]) == 1


def test_t12_503_is_retried_without_duplicate(user, item):
    sn = MockServiceNow(DATA, lose_response_next=True)        # creates the RITM, then "503"
    ritm = submit_request(sn, InMemoryIdempotencyStore(), idempotency_key="k3", item=item_from(sn),
                          user=sn.get_user_by_key("U01"), collected=VARS, result=_result(), sleep=lambda s: None)
    assert ritm.number
    assert len([r for r in sn.tables["sc_req_item"] if r.get("correlation_id")]) == 1


def test_t12_persistent_outage_gives_friendly_error():
    sn = MockServiceNow(DATA)
    u, i = sn.get_user_by_key("U01"), item_from(sn)
    sn.fail_next = 100
    with pytest.raises(SubmissionFailed):
        submit_request(sn, InMemoryIdempotencyStore(), idempotency_key="k4", item=i, user=u,
                       collected=VARS, result=_result(), sleep=lambda s: None)


def item_from(sn):
    return next(i for i in sn.list_catalog_items() if i.key == "monitor")
