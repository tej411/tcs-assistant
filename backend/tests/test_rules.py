from app.domain import Citation, Decision
from app.services.rules import add_months, check_hard_rules, is_auto_approvable


def _check(sn, user, item, now, ukey, ikey, variables=None):
    u, i = user(ukey), item(ikey)
    return check_hard_rules(u, i, variables or {}, sn.list_ritms_for_user(u.sys_id), now)


def test_t1_user_outside_refresh_cycle_passes(sn, user, item, now):
    assert _check(sn, user, item, now, "U01", "monitor").passed


def test_t3_refresh_cycle_blocks(sn, user, item, now):
    out = _check(sn, user, item, now, "U03", "monitor")
    assert out.forced_decision == Decision.NOT_ELIGIBLE
    assert any(c.doc_id == "POL-GEN-003" and c.section == "3" for c in out.citations)


def test_open_duplicate_blocks(sn, user, item, now):
    out = _check(sn, user, item, now, "U08", "laptop")
    assert out.forced_decision == Decision.NOT_ELIGIBLE
    assert "Duplicate" in out.blocking[0]


def test_inactive_user_blocks(sn, user, item, now):
    assert _check(sn, user, item, now, "U06", "monitor").forced_decision == Decision.NOT_ELIGIBLE


def test_contractor_needs_review(sn, user, item, now):
    out = _check(sn, user, item, now, "U12", "visio")
    assert not out.passed and not out.blocking and out.review


def test_app_access_for_other_application_is_not_duplicate(sn, user, item, now):
    # U17 has an open Jira request; a Power BI request is a different variant
    assert _check(sn, user, item, now, "U17", "app_access", {"application": "Power BI"}).passed
    assert not _check(sn, user, item, now, "U17", "app_access", {"application": "Jira"}).passed


def test_auto_approve_rule_truth_table(sn, user, item, now):
    ok = _check(sn, user, item, now, "U01", "monitor")
    cite = [Citation(doc_id="POL-HW-001", version=2, section="2")]
    assert is_auto_approvable(ok, Decision.ELIGIBLE, 0.90, cite)
    assert not is_auto_approvable(ok, Decision.ELIGIBLE, 0.84, cite)      # low confidence
    assert not is_auto_approvable(ok, Decision.ELIGIBLE, 0.95, [])        # no citation
    assert not is_auto_approvable(ok, Decision.NEEDS_REVIEW, 0.99, cite)  # not eligible
    bad = _check(sn, user, item, now, "U03", "monitor")
    assert not is_auto_approvable(bad, Decision.ELIGIBLE, 0.99, cite)     # hard rule failed


def test_add_months_end_of_month():
    from datetime import datetime
    assert add_months(datetime(2024, 1, 31), 1).day == 29
