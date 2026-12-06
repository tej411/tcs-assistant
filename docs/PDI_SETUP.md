# ServiceNow PDI setup

How to connect the assistant to a real ServiceNow Personal Developer Instance (PDI).
Everything except the Flow Designer flow, the integration user and the OAuth client is scripted,
so the PDI can be rebuilt after hibernation or a reset.

> PDIs hibernate after a period of inactivity. Wake yours at https://developer.servicenow.com first.

## 0. Update set (do this first)
System Update Sets → Local Update Sets → **New**: `AI Request Assistant`, then **Make current**.
Every UI change below is captured in it. When finished: open the update set → **Complete** →
**Export to XML** → save as `servicenow/update_set.xml` in this repo.

## 1. Admin credentials for the setup script (local only)
Add to `.env` (never commit it):
```
PDI_URL=https://devXXXXX.service-now.com
PDI_ADMIN_USER=admin
PDI_ADMIN_PASSWORD=...
```

## 2. Seed the instance (scripted)
```bash
python scripts/generate_data.py          # fresh dates
python scripts/pdi_seed.py --dry-run     # see the plan (≈200 records)
python scripts/pdi_seed.py               # custom fields, users, catalog items + variables, requests, approvals, tasks
```
Re-running is safe (records are matched by sys_id and updated). `scripts/pdi_reset.py --yes` removes
all synthetic data again (custom fields are kept).

Check in the UI: `sc_req_item.list`: RITM0010004 (Sara Hendriks) is *Requested* with approver Ravi Menon,
and RITM0010005 (Jesse Dekker) has an open SCTASK for *IT Hardware Fulfilment*. If a business rule
changed a state or stage on insert, fix it in the list view.

If creating custom fields through `sys_dictionary` is blocked on your instance, add them once via
*System Definition → Tables* (the list is in `CUSTOM_FIELDS` at the top of `pdi_seed.py`).

## 3. Integration user (least privilege)
User Administration → Users → New: `svc.request.assistant`, *Web service access only* ✔, set a password.
Give it only what the app needs, then verify each call works:
- read `sys_user`, `sc_cat_item`, `item_option_new`, `question_choice`, `sc_req_item`, `sysapproval_approver`, `sc_task`
- order catalog items on behalf of others (Service Catalog API `order_now` with `sysparm_requested_for`)
- write `correlation_id` and `work_notes` on `sc_req_item`

Start from the `itil` role and remove access you don't need. Write down the final roles for the README.
The app must **not** have rights to approve (`sysapproval_approver` write): approvals are the flow's job.

## 4. OAuth client
System OAuth → Application Registry → New → *Create an OAuth API endpoint for external clients*.
Name `AI Request Assistant`; copy the client id and secret. Then in `.env`:
```
SERVICENOW_MODE=real
SERVICENOW_INSTANCE_URL=https://devXXXXX.service-now.com
SERVICENOW_CLIENT_ID=...
SERVICENOW_CLIENT_SECRET=...
SERVICENOW_USERNAME=svc.request.assistant
SERVICENOW_PASSWORD=...
```
(Without a client id the adapter falls back to basic auth, which is fine for a quick test only.)

## 5. Flow Designer approval flow (R8)
Flow Designer → New Flow: `AI Request Approval`.
- **Trigger:** Service Catalog (the flow is attached to the 5 synthetic catalog items: on each item, set
  *Process engine → Flow* = `AI Request Approval`).
- **Get Catalog Variables** (the requested item) → select `ai_eligibility`, `ai_confidence`, `ai_policy_ref`, `ai_decision_id`.
- **If** `ai_eligibility` *is* `ELIGIBLE` **and** `ai_confidence` *≥* `0.85` **and** `ai_policy_ref` *is not empty*:
  - Update Requested Item: Approval = *Approved*, Stage = *Fulfillment*
- **Else**:
  - **Ask for Approval** on the Requested Item, approver = *Requested for → Manager*
  - If rejected: Update Requested Item → State *Closed Incomplete*, Stage *Request Cancelled*; end.
- **Create Catalog Task**: assignment group by item category (IT Hardware Fulfilment / Software Licensing /
  Identity and Access Management / Facilities), short description = item name.
- Activate the flow.

The confidence check is repeated in the flow on purpose (defence in depth): the app already only sends
`ELIGIBLE` when the full auto-approval rule passed, and it can never approve anything itself.

## 6. Run against the PDI
```bash
cd backend && uvicorn app.main:app --reload
```
Log in as Emma Jansen (U01) and request a 27" monitor → the RITM appears in ServiceNow, approved by the
flow, with a work note containing the AI decision and policy citations. Then:
- Noah Bakker (U02) monitor → *Ask for Approval* for Sophie Laurent (T2)
- Sara Hendriks (U09): "Where is my monitor request pending?" → Ravi Menon (T13)
- Jesse Dekker (U10): "Status of my laptop?" → IT Hardware Fulfilment / Thijs Prins (T14)

## Known limitations
- Variables of the 20 *historical* RITMs are not seeded (ServiceNow stores them in separate tables), so the
  "same application" duplicate check for Application Access only applies to requests made through the app.
- Demo login (`u_key`) replaces SSO. In production, map the SSO identity's email to `sys_user`.
