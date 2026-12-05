# PLANE PLAN: TCS AI Chat-to-ServiceNow Request Assistant

Everything in this file works **offline**. Read Part A before you lose internet.

---

## What is already done (the starter pack)

The pack you unzipped contains tested starter code. **64 tests pass and bandit is clean.**

| Area | File(s) | PRD |
|---|---|---|
| Synthetic data generator (30 users, 5 items, 20 RITMs, approvals, tasks, 50 intents, 30 eval cases, 500 usage logs, prices, alerts, scenario fixtures) | `scripts/generate_data.py` → `data/` | Data prep |
| 12 policy documents (allow, deny, ambiguous, conflicting, 1 outdated version, 2 distractors) | `data/policies/*.md` | R5 |
| Config from `.env` | `backend/app/config.py` | Secrets |
| Domain models | `backend/app/domain.py` | – |
| Safe ServiceNow query builder + validators | `backend/app/servicenow/query.py` | Injection, T9 |
| ServiceNow → domain mapping (shared by mock and real adapter) | `backend/app/servicenow/mapping.py` | R4 |
| Adapter interface + **mock ServiceNow** (simulates Flow Designer approval, 503s, lost responses) | `backend/app/servicenow/base.py`, `mock.py` | R8, T12 |
| Hard rules + auto-approve rule | `backend/app/services/rules.py` | R6, R8 |
| LLM wrapper (timeout, JSON + schema validation, token logging) + `FakeLLM` | `backend/app/services/llm.py` | R2, R6, T6 |
| Prompt-injection helpers | `backend/app/security/prompting.py` | Injection |
| Policy RAG (chunk by section, embed, numpy search, category + version filter) | `backend/app/services/rag.py` | R5 |
| Eligibility engine (fail-safe): **LLM interprets, code verifies** | `backend/app/services/eligibility.py` | R6, T1–T6 |
| Machine-checkable policy rules (grade, department, edition, access level), each citing its policy section | `data/policies/rules.json`, `backend/app/services/policy_rules.py` | R6, safety |
| Intent classifier | `backend/app/services/intent.py` | R2, T7, T8, T10 |
| Catalog matching + slot filling | `backend/app/services/catalog.py` | R1, R3, T7 |
| Idempotent, retry-safe submission + audit work note | `backend/app/services/submission.py` | R7, R9, T11, T12 |
| Request status + "where is it pending" | `backend/app/services/status.py` | R10, T13–T15 |
| Usage logging + price table with effective dates | `backend/app/services/usage.py` | R11, R12, T20 |
| SQLite DB (usage log, idempotency keys, decisions, alert rules) + seeding | `backend/app/db.py` | R11–R14 |
| Minimal FastAPI app (CSP header, CORS, demo auth, `/requests`, admin 403) | `backend/app/main.py`, `deps.py` | R10, T15, T19 |
| Eval runner against the real local model | `backend/app/eval_runner.py` | Eval sets |

**What you build on the plane:** the `/chat` conversation flow, the submit endpoint, policy Q&A, rate limiting, the admin usage API, the whole React frontend, and the README. Plus tuning prompts against the real model.

**Interview warning:** they will ask about any line in the repo. Before building anything, do Part C: read every starter file and make sure you can explain it.

---

## Part A: Before you lose internet (10 minutes)

1. **Unzip the pack into your project folder.** It merges with your existing `.venv` and `frontend/`:
   ```bash
   cd ~/tcs-assistant
   unzip -o ~/Downloads/tcs-starter.zip
   ls    # expect: backend  data  scripts  frontend  .venv  PLANE_PLAN.md  README.md ...
   ```
   If your Mac unzipped it automatically into `~/Downloads/tcs-starter/`, copy its contents instead:
   `cp -R ~/Downloads/tcs-starter/. ~/tcs-assistant/`

2. **Regenerate the data.** Dates are relative to today, so always do this before running tests:
   ```bash
   cd ~/tcs-assistant && source .venv/bin/activate
   python scripts/generate_data.py
   ```

3. **Run the tests.** Expect `64 passed`:
   ```bash
   cd backend && python -m pytest -q
   ```

4. **Run the eval against the real model once.** This needs Ollama running, not internet:
   ```bash
   export HF_HUB_OFFLINE=1
   python -m app.eval_runner eligibility
   python -m app.eval_runner intents
   ```
   Write down the numbers. You'll improve them on the plane (Task 1).

5. **Start the API and look at it:**
   ```bash
   uvicorn app.main:app --reload
   ```
   Open http://localhost:8000/docs → `GET /requests` → "Try it out" → `X-Demo-User: U09` → Execute. You should see Sara's monitor request pending with Ravi Menon.

6. **Commit:**
   ```bash
   cd ~/tcs-assistant && git init 2>/dev/null; git add -A && git commit -m "Starter: data, policies, backend core, tests"
   ```

---

## Part B: Every work session (routine)

```bash
cd ~/tcs-assistant && source .venv/bin/activate
export HF_HUB_OFFLINE=1
open -a Ollama                      # if not already running
```
- **Backend:** `cd backend && uvicorn app.main:app --reload` → http://localhost:8000/docs
- **Frontend** (second Terminal tab, Cmd+T): `cd ~/tcs-assistant/frontend && npm run dev` → http://localhost:5173
- **Tests:** `cd backend && python -m pytest -q`
- **Security scan:** `cd backend && bandit -q -r app`
- **Offline coding help:** `ollama run tcs-helper`
- **Commit after every finished task:** `git add -A && git commit -m "..."`

**Battery:** Ollama drains it quickly. Use `FakeLLM` (no model) for UI work, and only use the real model for prompt tuning and evals.

---

## Part C: Understand the starter (≈1 hour, do this first)

Read the files in this order, and for each one write a one-line summary in a notebook:

1. `data/policies/POL-HW-001_v2.md` and `POL-GEN-*.md`. This is the "law" your system enforces.
2. `scripts/generate_data.py`. Look at `USERS` (the comments say which test each user is for), `RITMS`, and `EVAL`.
3. `backend/app/domain.py`. These are the shapes everything uses.
4. `servicenow/query.py`. Why `^` is dangerous: ServiceNow encoded queries join conditions with `^`, and `^OR` / `^NQ` add OR / new-query conditions. So `email=test@x.com^ORactive=true` would return every active user.
5. `servicenow/mapping.py` and `mock.py`. The mock returns the same JSON shape as the real Table API with `sysparm_display_value=all`, so the real adapter can reuse `mapping.py`.
6. `services/rules.py`. Hard rules live in code, and the LLM can never override them.
7. `services/llm.py`. Every failure becomes `LLMError`, and callers fail safe.
8. `services/rag.py`. Sections become chunks, which are embedded into a numpy matrix. Search is cosine similarity, filtered to active versions in the requested categories.
9. `services/eligibility.py` + `services/policy_rules.py` + `data/policies/rules.json`. These are the most important files. Read the docstring's 6 steps.
10. `services/submission.py`. Idempotency, retries and `correlation_id`.
11. `services/status.py`, `usage.py`, `db.py`, `main.py`, `deps.py`.
12. All of `backend/tests/`. The tests are named after T1–T20.

**Key design decisions to be able to defend:**
- **Fail-safe ordering:** hard rules, then retrieval, then LLM, then citation check, then code policy rules, then the auto-approve rule. Anything uncertain becomes `NEEDS_REVIEW`, which goes to approval.
- **"The LLM interprets, code verifies" (two-key auto-approval).** The first eval run with llama3.2:3b gave **9 false auto-approvals out of 30**: the model said "ELIGIBLE, 0.90" to almost everything. So every checkable policy condition (grade, department, edition, access level, location) is also written as a rule in `rules.json` that cites its section. Code evaluates those rules. Auto-approval needs **both** the code rules and the LLM to say ELIGIBLE, plus confidence ≥ 0.85 and a valid citation. If code says no, the LLM can't override it. If they disagree, the request goes to review. A test (`test_worst_case_llm_never_causes_false_auto_approval`) proves that even an LLM that always says ELIGIBLE causes 0 false auto-approvals. **This is your best interview story:** you measured, found a real safety failure, and fixed it in the design rather than with prompt tweaks.
- **Trade-off you should mention:** the rules file has to be kept in sync with the policy text. In production, an LLM could *draft* rules from new policies, and a human would review them before they go live.
- **The app never approves.** It sends `ai_eligibility` / `ai_confidence` / `ai_policy_ref` / `ai_decision_id` as variables, and Flow Designer decides. The app only sends `ELIGIBLE` when the full auto-approve rule passed, and the flow re-checks confidence ≥ 0.85 (defence in depth).
- **Citations are validated:** a citation counts only if it matches a chunk that was actually retrieved, so the model can't invent policies or cite the outdated v1.
- **Identity comes from auth, never from chat (R4).** The eligibility prompt contains profile data from ServiceNow, and the user's justification is wrapped in `<user_input>` as data.
- **`correlation_id` = `ai_decision_id`** on the RITM. After a 503, we check whether the RITM was created before retrying (T12).
- **No vector DB:** numpy is enough for about 40 chunks and is simpler to explain and test. Mention that you'd move to pgvector or Azure AI Search at scale.

---

## Part D: Plane tasks, in priority order

Each task has a **goal**, **steps**, and **done when**. Commit after each one.

### Task 1: Tune the model against the eval sets (≈1–1.5 h, needs Ollama)

**Goal:** keep false auto-approvals at 0 (guaranteed by the code rules) and get the *LLM itself* to agree with the rules as often as possible. Every disagreement sends an eligible person to manual approval, which hurts the "reduce approver fatigue" goal.

**Your first run (before the rules existed):** decision accuracy 20/30, **false auto-approvals 9**. That's the baseline. Put it in the README together with the after numbers.

1. Run `python -m app.eval_runner eligibility` again. FALSE AUTO-APPROVALS should now be **0**. The `source` column shows `llm+rules`.
2. Look for eligible cases (U01, U14, U18, U21 monitor, U20 laptop, U16/U21 visio, U19/U03 access) that ended as NEEDS_REVIEW because the LLM disagreed or had low confidence. Those are the ones to improve.
3. Measure the LLM's own agreement too: temporarily print `out.decision` next to the final decision in `eval_runner.py`, and count how often the LLM alone matches `expected_decision`. Report both numbers.
4. Things to try, one at a time, re-running the eval after each:
   - **Add 2–3 short examples (few-shot)** to `SYSTEM_PROMPT` in `eligibility.py`. For example: "Profile grade C2, policy says C3 or above → NOT_ELIGIBLE, citation of that section."
   - **Pre-compute facts in code** and add them to the prompt, e.g. `grade_level: 2` next to `grade: C2`. Small models compare numbers better than strings like "C2" vs "C3".
   - **Lower `k`** in `index.search(... k=5)` if irrelevant sections confuse the model (e.g. mobile phone policy for a monitor).
   - Check what got retrieved: print `[c.citation.ref for c, _ in hits]` inside `evaluate` temporarily.
4. Same for intents: `python -m app.eval_runner intents`. Improve the `SYSTEM_PROMPT` in `intent.py` with one example per intent if accuracy is low.
5. **Save the final numbers.** They go in the README ("Evaluation" section). Being honest about model limits is a plus in the interview.

**Done when:** false auto-approvals = 0, and you've recorded before/after numbers (final decision accuracy, LLM-alone accuracy, and how many eligible cases were auto-approved).

### Task 2: Chat orchestration, `POST /chat` (≈2–3 h, the core of the app)

**Goal:** one endpoint that runs the conversation (R1, R2, R3, R10 via chat, T5, T7, T8, T10).

**2a. Create `backend/app/services/chat.py`** with a conversation state per session:

```python
from dataclasses import dataclass, field

@dataclass
class ChatState:
    stage: str = "idle"                 # idle | choosing_item | collecting | confirming
    item_key: str | None = None
    options: list[str] = field(default_factory=list)       # item keys offered (T7)
    collected: dict[str, str] = field(default_factory=dict)
    suspicious: bool = False            # set once injection is suspected -> never auto-approve
    decision: EligibilityResult | None = None

# In-memory store, keyed by (user.sys_id, session_id), so one user can never load another's session.
SESSIONS: dict[tuple[str, str], ChatState] = {}
```

**2b. Request and response models** (put them in `chat.py` or `api_models.py`):

```python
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
```

**2c. The flow.** Implement `handle_message(user, state, text, deps) -> ChatOut` in this order:

```
1. if looks_like_injection(text): state.suspicious = True        (T5: keep going, but never auto-approve)

2. If we're mid-conversation, treat the message as an answer first:
   - stage == "choosing_item": map "1"/"2"/name to one of state.options.
       found   -> state.item_key = key; go to step 4 (collect)
       unclear -> fall through to step 3 (maybe they changed topic)
   - stage == "collecting": var = next_missing(item, state.collected)
       value = parse_answer(var, text)
       None  -> reply: "Sorry, I didn't get that. " + var.question, options=var.choices (stay in collecting)
       value -> state.collected[var.name] = value; go to step 4
   - stage == "confirming": "cancel" / "no" -> reset state, reply "Okay, cancelled."
                             anything else -> remind them to use the card buttons

3. result = classify(text, llm, ctx)
   if needs_clarification(result):
       reply "I want to be sure I understood. Do you want to request something, check a request, or ask about a policy?"
       options = ["Request something", "Check my requests", "Ask about a policy"]   -> NO action (R2)
   switch result.intent:
     GREETING_HELP   -> help text listing what you can do + catalog item names
     OUT_OF_SCOPE    -> "I can only help with IT requests ..."
     UNSAFE          -> state.suspicious = True; "I can't help with that. ..."  (no action)
     CHECK_STATUS    -> (T8, T13, T14, T15)
         if result.ritm_number: s = get_my_request(...); not found -> "I couldn't find that request among yours."
         else: all = list_my_requests(...); filter by result.item_hint in s.item.lower() if given
         reply = "\n".join(describe(s) for s in matches); requests = matches
         NEVER create anything here.
     CANCEL_REQUEST  -> show their open requests and explain cancellation (scope decision, see note below)
     POLICY_QUESTION -> Task 4
     REQUEST_ITEM    -> step 4 with item resolution:
         item, opts = resolve_item(text + " " + (result.item_hint or ""), catalog)
         no match    -> "Which of these do you need?" options = all item names, stage = choosing_item
         opts        -> (T7) "Did you mean one of these?" options = [o.name for o in opts]; stage = choosing_item
         item        -> state.item_key = item.key; state.collected = prefill(item, text)

4. Collect (R1: one question at a time):
   var = next_missing(item, state.collected)
   if var: stage = "collecting"; reply = var.question; options = var.choices
   else:   go to 5

5. Eligibility + confirmation card:
   ritms = sn.list_ritms_for_user(user.sys_id)          # R4: from the authenticated identity
   r = evaluate(user=user, item=item, variables=state.collected, ritms=ritms, index=index, llm=llm,
                now=now, ctx=ctx, suspected_injection=state.suspicious)
   state.decision = r; state.stage = "confirming"
   card = Card(item=item.name, details=state.collected, decision=r.decision, route="auto-approval" if r.auto_approve
               else "manager approval", reasons=r.reasons, citations=[c.ref for c in r.citations])
   reply = "Here's your request. Please confirm."
```

**Cancellation (scope decision):** the PRD lists the intent but not a cancel feature. The simplest safe behaviour: identify the request (`get_my_request` / `list_my_requests`) and reply that cancellation is done in the ServiceNow portal, or by the approver. Write this decision in the README. If you have time, add `cancel_ritm()` to the adapter later.

**2d. Wire the endpoint in `main.py`:**

```python
@app.post("/chat", response_model=ChatOut)
@limiter.limit(settings.rate_limit)          # Task 5
def chat(request: Request, body: ChatIn, user: User = Depends(current_user), sn=Depends(get_servicenow)):
    state = SESSIONS.setdefault((user.sys_id, body.session_id), ChatState())
    return handle_message(user, state, body.message, ...)
```

**2e. Singletons** (create once at startup, in `deps.py`):

```python
@lru_cache
def get_usage_logger() -> UsageLogger:
    return UsageLogger(PriceTable.from_json(settings.data_dir / "usage" / "price_table.json"), usage_sink)

@lru_cache
def get_llm():
    if settings.llm_model == "fake":            # set LLM_MODEL=fake in .env for UI work without Ollama
        return FakeLLM({...canned responses...})
    return OpenAICompatLLM(settings.llm_base_url, settings.llm_api_key, settings.llm_model,
                           settings.llm_timeout_s, get_usage_logger())

@lru_cache
def get_index() -> PolicyIndex:
    return PolicyIndex(load_policies(settings.data_dir / "policies"),
                       SentenceTransformerEmbedder(settings.embedding_model), get_usage_logger())
```
In `main.py` add a startup hook that calls `init_db()`:
```python
@app.on_event("startup")
def startup(): init_db()
```
(Or use the `lifespan` pattern if FastAPI warns about `on_event`.)

**2f. `CallContext`:** build it from `user` (never from chat): `CallContext(user.sys_id, user.name, user.department, body.session_id, catalog_item=item.name if any, intent=result.intent)`.

**2g. Tests**, in `tests/test_chat.py` using `FakeLLM` and `TestClient`:
- T7: "I need software" → `options` contains Visio and Application Access, no card.
- T8: U08 "Where is my laptop request?" (FakeLLM intent CHECK_STATUS, item_hint "laptop") → reply mentions RITM0010003 and Helena Brouwer, and no new RITM in `sn.tables["sc_req_item"]`.
- T10: `<script>alert(1)</script>` → UNSAFE, reply is plain text.
- Full happy path T1: U01 "I need a second monitor for my home office" → asks size → "27 inch" → asks justification → "coding" → card with route auto-approval.
- Message of 2001 characters → 422.

**Done when:** you can complete the T1 conversation in `/docs` with the real model.

### Task 3: Submit endpoint `POST /requests` (≈45 min)

```python
@app.post("/requests")
def submit(body: SubmitIn, idempotency_key: str = Header(..., alias="Idempotency-Key",
           min_length=8, max_length=64), user=Depends(current_user), sn=Depends(get_servicenow),
           db: Session = Depends(get_session)):
    state = SESSIONS.get((user.sys_id, body.session_id))
    if not state or state.stage != "confirming" or not state.decision:
        raise HTTPException(409, "Nothing to submit")
    item = <item by state.item_key>
    try:
        ritm = submit_request(sn, SqlIdempotencyStore(), idempotency_key=idempotency_key, item=item,
                              user=user, collected=state.collected, result=state.decision)
    except SubmissionFailed:
        raise HTTPException(503, "ServiceNow is temporarily unavailable. Your request was not lost - please try again.")
    db.add(DecisionRecord(...state.decision fields..., ritm_number=ritm.number)); db.commit()
    state.__init__()          # reset the conversation
    return {"number": ritm.number, "approval": ritm.approval}
```
- The **frontend** creates the idempotency key **once when the card is shown** (`crypto.randomUUID()`) and reuses it for every click/retry of that card (T11).
- **Tests:** two POSTs with the same key → same number (T11). `MockServiceNow(lose_response_next=True)` → one RITM (T12). Make `get_servicenow` overridable in tests with `app.dependency_overrides[get_servicenow] = lambda: sn`.
- **Stale decisions:** if the card is older than ~10 minutes, re-run `evaluate` before submitting. Mention this in the README even if you don't build it.

**Done when:** T1 ends with a RITM that `GET /requests` shows as approved / fulfilment, and T2 shows "Waiting for approval from Sophie Laurent".

### Task 4: Policy questions with RAG (≈45 min)

1. In `chat.py`, for `POLICY_QUESTION`:
   ```python
   hits = index.search(text, {"hardware", "software", "access", "general"}, k=4, ctx=ctx)
   if not hits: reply "I couldn't find a policy about that. ..."
   ```
2. Ask the LLM with `stage="rag_retrieval"` and schema `{"answer": str, "citations": [str]}`. Put the sections inside `as_data("policy", ...)` exactly like `eligibility.py`.
3. Keep only citations that were retrieved (reuse `_parse_refs`). If none are valid, answer "I'm not certain, here are the relevant sections:" plus the section titles.
4. Reply text: the answer, then "Sources: POL-HW-001 v2 §2".

**Done when:** "What grade do I need for a monitor?" answers C3 and cites POL-HW-001 v2 s2.

### Task 5: Input limits + rate limiting (≈20 min)

- 2,000 characters: already enforced by `ChatIn.message` max_length (returns 422).
- Rate limit with slowapi:
  ```python
  from slowapi import Limiter, _rate_limit_exceeded_handler
  from slowapi.errors import RateLimitExceeded

  def user_key(request: Request) -> str:
      return request.headers.get("X-Demo-User", request.client.host)   # per user, not per IP
  limiter = Limiter(key_func=user_key)
  app.state.limiter = limiter
  app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
  ```
  The endpoint must have a `request: Request` parameter for slowapi to work.
- **Test:** 21 quick calls → the 21st returns 429.

### Task 6: Admin usage API (≈2 h) (R13, R14, T16–T20)

Create `backend/app/api_admin.py` (an `APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])`) and include it in `main.py`.

**Filters** (all optional query params): `date_from`, `date_to`, `catalog_item`, `user` (sys_id), `department`, `intent`, `stage`, `model`.
- **`stage=rag`** means both `rag_embedding` and `rag_retrieval` (T17). Implement it as `UsageLog.stage.in_(["rag_embedding", "rag_retrieval"])`.

One helper builds the filtered query, and every endpoint reuses it:
```python
def filtered(f: UsageFilter):
    q = select(UsageLog)
    if f.date_from: q = q.where(UsageLog.timestamp >= f.date_from)
    if f.date_to:   q = q.where(UsageLog.timestamp < f.date_to + timedelta(days=1))
    if f.catalog_item: q = q.where(UsageLog.catalog_item == f.catalog_item)
    ...  # ORM .where() = parameterised, no SQL injection
    if f.stage == "rag": q = q.where(UsageLog.stage.in_(["rag_embedding", "rag_retrieval"]))
    elif f.stage: q = q.where(UsageLog.stage == f.stage)
    return q
```

**Endpoints:**
| Endpoint | Returns |
|---|---|
| `GET /admin/usage/summary` | total_tokens, total_cost, currency, calls, distinct requests, **avg cost per request** = cost of rows with a request_number ÷ number of distinct request_numbers |
| `GET /admin/usage/trend` | per day: tokens, cost (`func.date(UsageLog.timestamp)` + `group_by`) |
| `GET /admin/usage/top-users` | top 10 users by cost (name, department, tokens, cost, requests) |
| `GET /admin/usage/top-items` | catalog items by cost |
| `GET /admin/usage/by-stage` | tokens and cost per stage (T16 "split by pipeline stage") |
| `GET /admin/usage/calls?page=1&page_size=50` | drill-down to individual rows |
| `GET /admin/usage/export.csv` | same filters, `StreamingResponse` with the `csv` module, `media_type="text/csv"`, header `Content-Disposition: attachment; filename=usage.csv` |
| `GET /admin/alerts` / `POST /admin/alerts` | list or create rules |
| `GET /admin/alerts/breaches` | which rules are breached, by whom, on which day or month |

**Breach logic:** for each `AlertRule`, group usage by period (`daily` = date, `monthly` = `strftime('%Y-%m', timestamp)`) and, when `scope == "user"`, also by user. Sum tokens or cost and keep groups above the threshold. The seed data makes **Ruben Kok** breach "user daily tokens 20,000" and "user monthly cost 0.40", and the overall daily cost rule breaches on the same day.

**CSV injection:** if a value starts with `=`, `+`, `-` or `@`, prefix it with `'` before writing it (Excel formula injection). It's a nice detail to mention.

**Tests:** T16 (filter item "Second Monitor" → every row has that item, and by-stage sums equal the summary), T17, T18, T19 (U01 → 403 on every `/admin` route), T20 (insert a row via `UsageLogger` today → cost uses the new price, and an old seed row's stored cost is unchanged).

### Task 7: React frontend (≈4–5 h)

Your `frontend/` is Vite + React + TypeScript with react-router-dom, recharts and react-markdown installed.

**Structure:**
```
frontend/src/
  api.ts                 # fetch wrapper: base URL, X-Demo-User header, JSON, errors
  types.ts               # ChatOut, Card, RequestStatus, usage types (mirror the backend models)
  App.tsx                # routes + nav; hides Admin link for non-admins (backend still enforces 403)
  pages/Login.tsx        # pick a synthetic user (U01 Emma, U02 Noah, ... U13 Yara admin)
  pages/Chat.tsx         # message list, input (maxLength=2000), option buttons, confirmation card
  pages/MyRequests.tsx   # table: number, item, submitted, state, stage, approval, pending with, time pending, AI reason
  pages/Admin.tsx        # filters, summary cards, trend line chart, top users/items bars, calls table, CSV export, alerts
  components/ConfirmCard.tsx
```

**`api.ts` (core):**
```ts
const BASE = "http://localhost:8000";
export function currentUser(): string | null { return localStorage.getItem("demoUser"); }

export async function api<T>(path: string, opts: RequestInit = {}): Promise<T> {
  const res = await fetch(BASE + path, {
    ...opts,
    headers: { "Content-Type": "application/json", "X-Demo-User": currentUser() ?? "", ...(opts.headers ?? {}) },
  });
  if (!res.ok) throw new Error(res.status === 403 ? "Access denied" : `Error ${res.status}`);
  return res.json() as Promise<T>;
}
```
Add a `GET /demo/users` endpoint on the backend (key, name, grade, is_admin) for the login page. Label it clearly as demo-only.

**Chat page behaviour:**
- `sessionId = crypto.randomUUID()` once per chat (useRef / useState initialiser).
- Render every message as `{msg.text}` inside a `<p style={{whiteSpace: "pre-wrap"}}>`. **Never** use `dangerouslySetInnerHTML` (T10). If you use react-markdown, add `skipHtml`.
- `options` → buttons. Clicking one sends its text as the next message.
- When `card` is present, render `ConfirmCard` and create `idemKey = crypto.randomUUID()` **when the card first appears**, stored in state.
- Submit button: `disabled={submitting}` **and** the same idempotency key on every retry (T11 needs both: the UI blocks the second click, and the backend dedupes it anyway).
- 503 from submit → show "ServiceNow is temporarily unavailable, please try again" and keep the card (T12).

**My Requests:** fetch `GET /requests` on mount and on a "Refresh" button ("status refreshes on view", R10). Show `pending_with` and `pending_hours` formatted ("2.5 days").

**Admin page:**
- Filter bar: date range (two `<input type="date">`), dropdowns for item, stage (include "RAG (all)" = `rag`), model, intent, department, and a user search.
- 4 summary cards: total tokens, total cost, calls, avg cost per request.
- Recharts `<LineChart>` for the trend, `<BarChart>` for top users and top items, a table for by-stage.
- Calls table with paging.
- Export button: `window.location` cannot send headers, so fetch the CSV with the header, then `URL.createObjectURL(await res.blob())` and click a temporary `<a download="usage.csv">`.
- Alerts panel: list breaches in red. A simple form to add a rule.
- If the API returns 403, show "Access denied" (T19).

**Content-Security-Policy for the built frontend:** add to `index.html` `<head>` for production builds:
`<meta http-equiv="Content-Security-Policy" content="default-src 'self'; connect-src 'self' http://localhost:8000; style-src 'self' 'unsafe-inline'">`
(Vite's dev server may need it relaxed. Mention in the README that production serves the CSP header from the web server.)

**Frontend tests** (vitest + testing-library), at least: the chat renders `<script>` as text (`screen.getByText("<script>alert(1)</script>")`), and the submit button is disabled while submitting. Add `"test": "vitest"` to package.json scripts and `test: { environment: "jsdom" }` to vite.config.ts.

### Task 8: README (≈1 h, high value for the interview)

Sections:
1. **Overview:** one paragraph plus an architecture diagram (ASCII is fine): React → FastAPI → {LLM (Ollama), Policy RAG, ServiceNow adapter (mock/real), SQLite}.
2. **How to run:** venv, `generate_data.py`, `uvicorn`, `npm run dev`, `.env` settings, `LLM_MODEL=fake` mode.
3. **Request flow:** the 5-step eligibility pipeline and the fail-safe rules.
4. **Security controls:** a table mapping each PRD threat to your control and the test that proves it.
5. **Acceptance scenarios:** a T1–T20 table → test name (from `tests/`) or manual demo step. `data/fixtures/scenarios.json` maps each one to users, items and policies.
6. **Data dictionary:** every file in `data/` and its fields. Copy from the section at the end of this plan.
7. **Evaluation:** your numbers from Task 1, including false auto-approvals = 0.
8. **Trade-offs and next steps:** demo auth → Entra ID / OAuth; in-memory chat sessions → Redis or DB; numpy → vector DB at scale; cancel flow; re-check stale decisions; a bigger model for better accuracy; async calls.

---

## Part E: After landing (needs internet + PDI)

Do this at least a day before the deadline. PDIs hibernate when idle, so wake yours at developer.servicenow.com first.

1. **Integration user:** create `ai_assistant_integration` with only the roles it needs (catalog, `sc_req_item` read/write, `sys_user` read, approvals and task read). Set up OAuth via an Application Registry OAuth API endpoint, and put the client id/secret in `.env`.
2. **Catalog:** create the 5 items with the same variables as `sc_cat_item.json` plus the 4 `ai_*` variables. Add the custom user field `u_grade` to `sys_user`.
3. **Flow Designer:** a flow triggered on "Service Catalog" for these items: if `ai_eligibility == ELIGIBLE` and `ai_confidence >= 0.85` → mark approved; else → **Ask for Approval** (requester's manager) → on approval, create a catalog task for the fulfilment group.
4. **Update set:** create it before you start configuring, so everything is captured. Export the XML into the repo (`servicenow/update_set.xml`).
5. **Real adapter `servicenow/real.py`:** `httpx` + `tenacity` (retry on 5xx/timeout), Table API `GET /api/now/table/<table>?sysparm_query=...&sysparm_display_value=all` using `build_query(...)`, and `POST /api/sn_sc/servicecatalog/items/{sys_id}/order_now` with `{"sysparm_quantity": 1, "variables": {...}}`. Set `correlation_id` on the RITM after creation (PATCH `sc_req_item`). Work notes: PATCH `sc_req_item` with `{"work_notes": "..."}`. Reuse `mapping.py`.
6. **Seed and reset scripts:** `scripts/seed_pdi.py` (POST every record, tagged `u_synthetic=true`) and `scripts/reset_pdi.py` (delete records where `u_synthetic=true`).
7. Switch `.env` to `SERVICENOW_MODE=real`, then run T1, T2, T13 and T14 end to end.

---

## Part F: Offline troubleshooting

| Problem | Fix |
|---|---|
| `ModuleNotFoundError: app` | Run commands from `backend/`, with the venv active |
| Tests fail on dates | Run `python scripts/generate_data.py` again (dates are relative to today) |
| Embedding model tries to download | `export HF_HUB_OFFLINE=1` |
| `Connection refused` to localhost:11434 | Ollama isn't running: `open -a Ollama` |
| LLM very slow | Normal for CPU/GPU on battery. Use `FakeLLM` / `LLM_MODEL=fake` for UI work |
| CORS error in browser | Backend must allow `http://localhost:5173` (already set in `main.py`) |
| 422 from FastAPI | Request body/header doesn't match the Pydantic model. The `/docs` page shows the details |
| `sqlite3.OperationalError: no such table` | `init_db()` didn't run. Check the startup hook, or delete `app.db` and restart |
| Port in use | `lsof -i :8000` then `kill <pid>` |

---

## Part G: Interview prep (likely questions)

- **"How do you stop prompt injection?"** Layers: (1) decisions come from ServiceNow data + hard rules, not the conversation; (2) untrusted text is wrapped as data and tags can't be escaped; (3) schema-only JSON output, validated by Pydantic; (4) citations must match retrieved chunks; (5) suspected injection disables auto-approval; (6) the app can't approve anyway, Flow Designer does.
- **"What if the LLM is down?"** `LLMError`: intent → clarifying question, no action; eligibility → NEEDS_REVIEW → human approval. Logged. Tested in T6.
- **"Why not let the LLM decide everything?"** Because I measured it: llama3.2:3b alone gave 9 false auto-approvals out of 30. Now the code rules decide, the LLM must agree for auto-approval, and anything it can't verify goes to a human. A larger model would agree more often, but the safety guarantee doesn't depend on the model.
- **"Then what does the LLM add?"** Intent understanding, slot extraction, policy Q&A with citations, readable reasons, and a second independent check. It also catches policy text that has no machine rule yet, because uncovered requests go to review instead of being auto-approved.
- **"How do you avoid duplicate RITMs?"** An idempotency key with a UNIQUE DB constraint, a disabled button, and `correlation_id` checks before retrying after a 503.
- **"How would you scale this?"** Async FastAPI + a job queue for ServiceNow calls, Redis for sessions, a vector DB, a managed LLM with a token budget per user (alerts already exist), and caching of the catalog and policies.
- **"How did you test the AI part?"** `FakeLLM` for deterministic unit tests of every failure path, plus labelled eval sets against the real model. The key metric is false auto-approvals = 0.
- **"What would you do differently?"** Real auth (Entra ID), a structured policy rules engine for numeric thresholds (grades) with the LLM only for ambiguous text, and better observability (OpenTelemetry).

---

## Data dictionary (paste into the README)

**`data/servicenow/*.json`**: ServiceNow Table API shape (`{"result": [...]}`, string values, references as `{"value", "display_value"}`). Every record has `u_synthetic: "true"`.

| File | Table | Key fields |
|---|---|---|
| `sys_user.json` | sys_user | sys_id, user_name, name, email (@example.com), phone (fictional), department, title, location, **u_grade** (C1–C6), manager, active, u_app_roles (demo roles, e.g. admin), u_key (U01…) |
| `sc_cat_item.json` | sc_cat_item | sys_id, name, category, **u_policy_category** (links to policies), **u_refresh_months**, u_keywords (matching), u_duplicate_variables, variables[] (name, question, type, choices, mandatory, system) |
| `sc_request.json` | sc_request | sys_id, number (REQ…), requested_for, opened_at |
| `sc_req_item.json` | sc_req_item | sys_id, number (RITM…), request, cat_item, requested_for, opened_at, state (1 open, 2 WIP, 3 closed complete, 4 closed incomplete), stage, approval (requested/approved/rejected), variables (incl. ai_*), correlation_id |
| `sysapproval_approver.json` | sysapproval_approver | sysapproval (RITM), approver, state, sys_created_on |
| `sc_task.json` | sc_task | number (SCTASK…), request_item, assignment_group, assigned_to, state |

**`data/policies/rules.json`**: machine-checkable conditions per policy section: {ref, item, effect (allow / approval / review), when (min_grade, max_grade, department, not_department, location, var:<variable>), reason}. Rules for superseded versions are ignored.

**`data/policies/*.md`**: header (`doc_id, title, version, category, status, effective_date`), then `## N. Section` blocks. Citation format: `POL-HW-001 v2 s2`.

| Doc | Category | Purpose in tests |
|---|---|---|
| POL-HW-001 v1 | hardware | **superseded**, must never be used |
| POL-HW-001 v2 | hardware | monitor: C3+ allowed (clear-allow), below C3 needs approval (clear-deny), 36-month cycle |
| POL-HW-002 | hardware | laptop: refresh after 36 months; broken → IT review (ambiguous) |
| POL-HW-003 | hardware | mobile phones (distractor) |
| POL-SW-001 | software | Visio Standard for IT/Engineering/Operations; others and Professional need approval |
| POL-AC-001 | access | read for all; write "business need" (ambiguous); admin always approval |
| POL-AC-002 | access | SAP Finance restricted to Finance (**conflicts** with AC-001 s2) |
| POL-GEN-001 | general | active only; contractors always approval; chat claims ignored |
| POL-GEN-002 | general | remote C2+ home-office monitor (**conflicts** with HW-001 v2 s4) |
| POL-GEN-003 | general | duplicates and refresh cycles |
| POL-HR-001, POL-SEC-001 | travel, security | distractors to test category filtering |
| *(none)* | facilities | Ergonomic Chair has no policy → T4 |

**`data/eval/intents.json`**: 50 × {text, intent, note}, balanced over 7 intents, with ambiguous and multi-intent examples.
**`data/eval/eligibility_eval.json`**: 30 × {user, item, variables, expected_decision, expected_route, expected_citation, note}.
**`data/usage/price_table.json`**: {model, input_per_1k, output_per_1k, currency, effective_from}. Prices are **notional demo values**. llama3.2:3b's price changes 10 days before generation (T20).
**`data/usage/usage_seed.json`**: 500 records over 30 days (R11 fields). Ruben Kok (U21) breaches the alerts.
**`data/usage/alerts.json`**: 3 threshold rules (R14).
**`data/fixtures/scenarios.json`**: T1–T20 → user, message, item, expected result.

**Demo users worth remembering:** U01 Emma (T1 eligible), U02 Noah (T2 C2), U03 Julia (T3 refresh), U04 Sem (T4 chair), U05 Tess (T5 C1), U07 Lotte (remote C2 conflict), U08 Milan (T8), U09 Sara (T13), U10 Jesse (T14), U11 Nina (T15), U12 Bram (contractor), **U13 Yara (admin)**, U21 Ruben (alert breach).
