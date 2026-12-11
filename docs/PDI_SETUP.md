# ServiceNow PDI setup

How to connect the assistant to a real ServiceNow Personal Developer Instance (PDI). Verified end to end
on a Zurich-family PDI (T1, T2, T13, T14 pass, see "Verified on the PDI" in the README).

Data and custom fields are scripted (`pdi_seed.py`), so the PDI can be rebuilt after a reset. Security
configuration (integration user, role, ACLs, OAuth client, system property) and the Flow Designer flow are
done once in the UI and captured in the update set `servicenow/update_set.xml`.

> PDIs hibernate after a period of inactivity. Wake yours at https://developer.servicenow.com first.

## 0. Update set (do this first)
System Update Sets → Local Update Sets → **New**: `AI Request Assistant`, then **Make current**.
Every UI change below is captured in it. When finished: open the update set → **Complete** →
**Export to XML** → save as `servicenow/update_set.xml` in this repo.

Records created by the seed script (data, custom fields, UI policies) are not in the update set: rerun the
seed on a new instance instead.

## 1. Setup account for the scripts (local only)
The PDI blocks basic-auth API calls for interactive users (`SNCRestrictBasicAuthUserAuthenticationGate`
in the system log), so the mentor's `admin` login cannot run the scripts. Create a separate account:

User Administration → Users → New: `setup.script`, **Identity type = Machine**, role `admin`, set a password.
Keep `admin` for the UI. Deactivate `setup.script` after the demo.

```
PDI_URL=https://devXXXXX.service-now.com
PDI_ADMIN_USER=setup.script
PDI_ADMIN_PASSWORD=...
```

## 2. Seed the instance (scripted)
```bash
python scripts/pdi_seed.py --dry-run     # see the plan (~230 records)
python scripts/pdi_seed.py               # custom fields, users, groups, catalog items + variables, requests, approvals, tasks
```
Re-running is safe (records are matched by sys_id and updated). `scripts/pdi_reset.py --yes` removes all
synthetic data again (custom fields are kept).

What the seed takes care of, and why:
- **Custom fields**, including `sc_cat_item.u_key` (`monitor`, `laptop`, ...). The chat keeps this key in its
  state; without it all items had the same empty key and the chat swapped items. The adapter now refuses
  to start if a key is missing or repeated.
- **Group memberships** for every task assignee: a business rule on `sc_task` aborts the insert when the
  assignee is not a member of the assignment group.
- **`ai_*` catalog variables are "visible standalone"**: the catalog engine silently drops values of
  variables that are not, so the AI decision never reached the flow. They are hidden on the order form by a
  catalog UI policy ("Hide AI decision variables") and stay visible on the RITM for fulfillers.

Also create the group **Identity and Access Management** (User Administration → Groups → New): the flow
assigns Application Access tasks to it and no historical task uses it.

Check in the UI: RITM0010004 (Sara Hendriks) waits for approver Ravi Menon; RITM0010005 (Jesse Dekker) has
an open SCTASK for *IT Hardware Fulfilment* / Thijs Prins.

## 3. Integration user (least privilege)
User Administration → Users → New: `svc.request.assistant` (display name *Request Assistant*),
**Identity type = Machine**, password in `.env` only.

Roles: `itil` + custom role **`request_assistant_integration`** (not elevated). The custom role exists
because `itil` cannot read our custom user fields and the catalog definitions. ACLs (all *Allow If*,
operation *read*, role `request_assistant_integration`, description starts with "Request assistant:"):

| # | ACL | Why |
|---|---|---|
| 1 | `sys_user.u_grade` | eligibility needs the grade |
| 2 | `sys_user.u_key` | demo login maps the key to the user |
| 3 | `sys_user.u_app_roles` | duplicate check for Application Access |
| 4 | `sc_cat_item` | list the catalog |
| 5 | `sc_cat_item.*` | item fields (keywords, policy category, `u_key`) |

Variables and choices are read through the **Service Catalog API**
(`GET /api/sn_sc/servicecatalog/items/{id}`), the API meant for ordering apps. That avoids ACLs on
`item_option_new` / `question_choice` (those tables also enforce field-level query ACLs, which made the
Table API fail even with read ACLs in place).

**Ordering on behalf of the user:** `order_now` silently replaces `sysparm_requested_for` with the caller
unless the caller may "request for" others. On this PDI `glide.sc.req_for.roles` was empty and
`glide.sc.req_for.roles.default` = `deny`, so nobody except admins could. Set
`glide.sc.req_for.roles` = `request_assistant_integration` (System Properties, `sys_properties.list`).
In production, append the role to the existing list instead of replacing it.

The app has **no right to approve**: it never writes `sysapproval_approver`, and ServiceNow's approval ACLs
only let the approver act. Approvals are the flow's job.

Verify with:
```bash
python scripts/pdi_check_access.py      # 8/8: user profile, catalog + keys, variables, own requests, approvals, tasks
```

## 4. OAuth client
System OAuth → Application Registry → New → *[Deprecated UI] Create an OAuth API endpoint for external
clients* (the classic form; the new inbound wizard steers towards other grant types). Name
`AI Request Assistant`, leave the secret blank (generated), **Public client** off,
**Scope restriction = Broadly scoped**: with *Securely scoped* and no auth scopes the token would not work
on the Table / Service Catalog APIs. What the token can do is still limited by the integration user's
roles and ACLs. Then in `.env`:
```
SERVICENOW_MODE=real
SERVICENOW_INSTANCE_URL=https://devXXXXX.service-now.com
SERVICENOW_CLIENT_ID=...
SERVICENOW_CLIENT_SECRET=...
SERVICENOW_USERNAME=svc.request.assistant
SERVICENOW_PASSWORD=...
```
The adapter uses the OAuth password grant, so every call runs as the integration user.
`pdi_check_access.py` prints `(OAuth)` when the client id is set. Without a client id it falls back to basic auth.

## 5. Flow Designer approval flow (R8)
Workflow Studio → New → Flow `AI Request Approval` (Application Global, Run as System user, Protection none).

- **Trigger:** Service Catalog.
- **Flow variables:** `ai_eligibility` (String), `ai_confidence` (Decimal), `ai_policy_ref` (String).
- **1. Set Flow Variables**, each value as a script. *Get Catalog Variables* only reads the variables of one
  template item, so the script reads them by name and works for all five items:
  ```js
  return fd_data.trigger.request_item.variables.ai_eligibility + '';
  return parseFloat(fd_data.trigger.request_item.variables.ai_confidence + '') || 0;
  return fd_data.trigger.request_item.variables.ai_policy_ref + '';
  ```
- **2. If `Auto-approve?`**, all AND:
  `ai_eligibility` is `ELIGIBLE` · `ai_confidence` ≥ `0.85` · `ai_policy_ref` is not empty ·
  **Requested Item → Opened by → User ID is `svc.request.assistant`**.
  The last condition matters: the `ai_*` variables are only hidden on the form, so a requester could fill
  them in through the portal. `opened_by` is set by ServiceNow to the caller and cannot be forged, so only
  requests created by the assistant can be auto-approved. (Compare the User ID, not the reference:
  comparing the reference to the text "Request Assistant" is always false.)
  - **3. then:** Update Record (RITM) → Approval = Approved.
- **4. Else:**
  - **5.** Ask For Approval on the RITM: approval field *Approval*, journal field *Work notes*, rule
    *Approve or reject when anyone approves or rejects*, user = Requested for → Manager.
  - **6.** If `Rejected by manager?` (Approval State is Rejected) → **7.** Update Record: State = Closed
    Incomplete → **8.** End Flow.
- **9. Create Catalog Task** (top level): short description = Item → Name, assignment group by script:
  ```js
  var map = {hardware: 'IT Hardware Fulfilment', software: 'Software Licensing',
             access: 'Identity and Access Management', facilities: 'Facilities'};
  var cat = fd_data.trigger.request_item.cat_item.u_policy_category + '';
  var g = new GlideRecord('sys_user_group');
  return g.get('name', map[cat] || '') ? g.getUniqueValue() : '';
  ```
- **Activate**, then attach the flow to the five items: Service Catalog → Maintain Items
  (`sc_cat_item_list.do?sysparm_query=u_synthetic=true`) → Process Engine → Flow = `AI Request Approval`.

The thresholds are checked in the flow on purpose (defence in depth): the app only sends `ELIGIBLE` when
its full auto-approval rule passed, and it can never approve anything itself.

Debugging tip: Flow ⋯ → *Flow Reporting Settings* → **Full** shows the runtime value of every step in the
execution view (RITM → Related Links → Flow Context). Set it back to **Basic** when done.

## 6. Run against the PDI
```bash
cd backend && uvicorn app.main:app --reload
cd frontend && npm run dev
```
- **T1** Emma Jansen (U01, C4) orders a 27" monitor → RITM *requested for* Emma, approved by the flow (no
  approval record), work note with the AI decision and citation, SCTASK for IT Hardware Fulfilment.
- **T2** Noah Bakker (U02, C2) → NOT_ELIGIBLE → *Ask for Approval* for Sophie Laurent, no task yet.
- **T13** Sara Hendriks: "Where is my monitor request pending?" → Ravi Menon.
- **T14** Jesse Dekker: "Status of my laptop?" → IT Hardware Fulfilment / Thijs Prins.

To remove test requests: cancel the flow context (Open context record → Cancel), then delete the REQ in
`sc_request_list.do`; the RITM, approvals and tasks are deleted with it.

## Known limitations
- Variables of the 20 *historical* RITMs are not seeded (ServiceNow stores them in separate tables), so the
  "same application" duplicate check for Application Access only applies to requests made through the app.
- Demo login (`u_key`) replaces SSO. In production, map the SSO identity's email to `sys_user`.
- The `ai_*` variables are hidden by a client-side UI policy; the flow's opened-by check is what makes
  them safe, not the hiding.
