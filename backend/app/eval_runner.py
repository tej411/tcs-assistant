"""Run the labelled evaluation sets against the REAL local model.

From backend/ (venv active, Ollama running, HF_HUB_OFFLINE=1):
    python -m app.eval_runner eligibility
    python -m app.eval_runner intents

The most important number is FALSE AUTO-APPROVALS: it must be 0.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime, timezone

from app.config import settings
from app.services.eligibility import evaluate
from app.services.intent import classify, needs_clarification
from app.services.llm import OpenAICompatLLM
from app.services.policy_rules import load_rules
from app.services.rag import PolicyIndex, SentenceTransformerEmbedder, load_policies
from app.servicenow.mock import MockServiceNow


def _llm():
    return OpenAICompatLLM(settings.llm_base_url, settings.llm_api_key, settings.llm_model, settings.llm_timeout_s)


def run_eligibility() -> None:
    sn = MockServiceNow(settings.data_dir)
    items = {i.key: i for i in sn.list_catalog_items()}
    chunks = load_policies(settings.data_dir / "policies")
    index = PolicyIndex(chunks, SentenceTransformerEmbedder(settings.embedding_model))
    rules = load_rules(settings.data_dir / "policies" / "rules.json", chunks)
    llm, now = _llm(), datetime.now(timezone.utc)
    cases = json.loads((settings.data_dir / "eval" / "eligibility_eval.json").read_text())
    exact = route_ok = false_auto = 0
    for c in cases:
        u = sn.get_user_by_key(c["user"])
        r = evaluate(user=u, item=items[c["item"]], variables=c["variables"], ritms=sn.list_ritms_for_user(u.sys_id),
                     index=index, llm=llm, rules=rules, now=now)
        route = "auto" if r.auto_approve else "approval"
        exact += r.decision.value == c["expected_decision"]
        route_ok += route == c["expected_route"]
        false_auto += route == "auto" and c["expected_route"] != "auto"
        flag = "OK " if r.decision.value == c["expected_decision"] else "XX "
        print(f"{flag}{c['user']:<4}{c['item']:<11} expected {c['expected_decision']:<13} got {r.decision.value:<13}"
              f"conf {r.confidence:.2f}  {r.source:<9} {r.policy_refs}")
    n = len(cases)
    print(f"\nDecision accuracy: {exact}/{n}   Route accuracy: {route_ok}/{n}   FALSE AUTO-APPROVALS: {false_auto}")


def run_intents() -> None:
    cases = json.loads((settings.data_dir / "eval" / "intents.json").read_text())
    llm, ok, clarified = _llm(), 0, 0
    confusion = Counter()
    for c in cases:
        r = classify(c["text"], llm)
        hit = r.intent.value == c["intent"]
        ok += hit
        clarified += needs_clarification(r)
        if not hit:
            confusion[(c["intent"], r.intent.value)] += 1
        print(f"{'OK' if hit else 'XX'}  {c['intent']:<16} got {r.intent.value:<16} {r.confidence:.2f}  {c['text'][:60]}")
    print(f"\nIntent accuracy: {ok}/{len(cases)}  (below threshold -> clarifying question: {clarified})")
    for (exp, got), n in confusion.most_common():
        print(f"  {exp} -> {got}: {n}")


if __name__ == "__main__":
    {"eligibility": run_eligibility, "intents": run_intents}[sys.argv[1] if len(sys.argv) > 1 else "eligibility"]()
