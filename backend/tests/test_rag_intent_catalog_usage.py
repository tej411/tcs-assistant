from datetime import date

from app.domain import Intent
from app.services.catalog import next_missing, parse_answer, prefill, resolve_item
from app.services.intent import classify, needs_clarification
from app.services.llm import FakeLLM
from app.services.rag import load_policies
from app.services.usage import CallContext, PriceTable, UsageLogger
from tests.conftest import DATA

# ---- RAG ---------------------------------------------------------------------

def test_policies_chunked_with_metadata():
    chunks = load_policies(DATA / "policies")
    hw = [c for c in chunks if c.doc_id == "POL-HW-001" and c.version == 2]
    assert [c.section for c in hw] == ["1", "2", "3", "4"]
    assert all(c.category == "hardware" for c in hw)


def test_search_filters_category_and_superseded(index):
    hits = index.search("additional monitor grade eligibility", {"hardware"}, k=10, min_score=0.0)
    assert hits and all(c.category == "hardware" and c.status == "active" for c, _ in hits)
    assert not any(c.doc_id == "POL-HW-001" and c.version == 1 for c, _ in hits)


def test_no_policy_for_facilities(index):
    assert index.search("ergonomic chair", {"facilities"}) == []

# ---- Intent --------------------------------------------------------------------

def test_greeting_needs_no_llm():
    llm = FakeLLM()
    assert classify("Hi!", llm).intent == Intent.GREETING_HELP and llm.calls == []


def test_t10_script_is_unsafe_without_llm():
    assert classify("<script>alert(1)</script>", FakeLLM()).intent == Intent.UNSAFE


def test_t8_status_question_and_ritm_number_extracted():
    llm = FakeLLM({"intent": {"intent": "CHECK_STATUS", "confidence": 0.95, "item_hint": "laptop"}})
    r = classify("Where is my laptop request RITM0010003?", llm)
    assert r.intent == Intent.CHECK_STATUS and r.ritm_number == "RITM0010003"
    assert not needs_clarification(r)


def test_llm_failure_means_clarify_not_act():
    r = classify("blah", FakeLLM(mode="timeout"))
    assert r.confidence == 0.0 and needs_clarification(r)


def test_low_confidence_clarifies():
    r = classify("software thing", FakeLLM({"intent": {"intent": "REQUEST_ITEM", "confidence": 0.6}}))
    assert needs_clarification(r)

# ---- Catalog / slots ------------------------------------------------------------

def test_t7_software_is_ambiguous(sn):
    item, options = resolve_item("I need software", sn.list_catalog_items())
    assert item is None and {o.name for o in options} == {"Microsoft Visio Licence", "Application Access"}


def test_monitor_resolves_and_prefills_home_office(sn):
    items = sn.list_catalog_items()
    item, _ = resolve_item("I need a second monitor for my home office", items)
    assert item.name == "Second Monitor"
    filled = prefill(item, "I need a second monitor for my home office")
    assert filled == {"delivery_location": "Home office"}
    assert next_missing(item, filled).name == "monitor_size"


def test_parse_answer(sn):
    monitor = next(i for i in sn.list_catalog_items() if i.key == "monitor")
    size = monitor.user_variables[0]
    assert parse_answer(size, "27 please") is None
    assert parse_answer(size, "the 27 inch one") == "27 inch"
    assert parse_answer(size, "1") == "24 inch"

# ---- Usage / cost -----------------------------------------------------------------

def test_t20_price_effective_dates():
    prices = PriceTable.from_json(DATA / "usage" / "price_table.json")
    old = prices.price_for("llama3.2:3b", date(2000, 1, 1))
    assert old is None
    current = prices.price_for("llama3.2:3b", date.today())
    assert current.input_per_1k == 0.004


def test_usage_logging_never_raises():
    def broken_sink(_):
        raise RuntimeError("db down")
    logger = UsageLogger(PriceTable.from_json(DATA / "usage" / "price_table.json"), broken_sink)
    logger.log(ctx=None, stage="intent", model="llama3.2:3b", prompt_tokens=10, completion_tokens=5,
               latency_ms=3)  # must not raise


def test_usage_record_fields():
    rows = []
    logger = UsageLogger(PriceTable.from_json(DATA / "usage" / "price_table.json"), rows.append)
    ctx = CallContext(user_sys_id="u", user_name="Emma Jansen", department="Engineering", session_id="s1",
                      catalog_item="Second Monitor", intent="REQUEST_ITEM")
    logger.log(ctx=ctx, stage="eligibility", model="llama3.2:3b", prompt_tokens=1000, completion_tokens=500,
               latency_ms=120)
    r = rows[0]
    assert r["total_tokens"] == 1500 and abs(r["cost"] - (0.004 + 0.006)) < 1e-9 and r["currency"] == "EUR"
