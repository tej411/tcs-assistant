"""Real ServiceNow adapter (PDI) over the Table API and Service Catalog API.

- Auth: OAuth 2.0 password grant (client id/secret + least-privilege integration user),
  falling back to basic auth if no OAuth client is configured. Credentials come from .env only.
- Every query value goes through servicenow/query.py (T9). Reads use sysparm_display_value=all,
  so records have the same shape as the mock data and mapping.py is shared.
- GETs are retried on 5xx/timeouts (tenacity). order_now is NOT retried here: submission.py
  retries it only after checking correlation_id, so a lost response can't create a duplicate (T12).
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.domain import Approval, CatalogItem, Ritm, Task, User, Variable
from app.servicenow import mapping
from app.servicenow.base import ServiceNowAdapter, ServiceNowUnavailable
from app.servicenow.query import build_query, validate_email, validate_sys_id, validate_value

log = logging.getLogger(__name__)
KEY_RE = re.compile(r"^[UM]\d{1,2}$")
CHOICE_TYPES = {"1", "3", "5"}        # yes/no, multiple choice, select box -> "choice"
USER_FIELDS = ("sys_id,user_name,first_name,last_name,name,email,department,title,location,u_grade,manager,"
               "active,u_app_roles,u_key")
RITM_FIELDS = ("sys_id,number,request,cat_item,requested_for,opened_at,sys_created_on,sys_updated_on,state,"
               "stage,approval,correlation_id")


class ServiceNowError(Exception):
    """Non-retryable error (4xx). The message never contains credentials."""


class RealServiceNow(ServiceNowAdapter):
    def __init__(self, instance_url: str, *, username: str, password: str, client_id: str = "",
                 client_secret: str = "", timeout_s: float = 15.0, transport: httpx.BaseTransport | None = None):
        if not instance_url.startswith("https://"):
            raise ValueError("SERVICENOW_INSTANCE_URL must start with https://")
        self.base = instance_url.rstrip("/")
        self._username, self._password = username, password
        self._client_id, self._client_secret = client_id, client_secret
        self._token: str | None = None
        self._token_expiry = 0.0
        self.http = httpx.Client(base_url=self.base, timeout=timeout_s, transport=transport,
                                 headers={"Accept": "application/json"})
        self._catalog_cache: tuple[float, list[CatalogItem]] | None = None

    @classmethod
    def from_settings(cls, s) -> "RealServiceNow":
        return cls(s.servicenow_instance_url, username=s.servicenow_username, password=s.servicenow_password,
                   client_id=s.servicenow_client_id, client_secret=s.servicenow_client_secret)

    # ---- HTTP plumbing -----------------------------------------------------------------------
    def _auth_headers(self) -> dict[str, str]:
        if not self._client_id:
            return {}
        if not self._token or time.time() > self._token_expiry - 60:
            r = self.http.post("/oauth_token.do", data={
                "grant_type": "password", "client_id": self._client_id, "client_secret": self._client_secret,
                "username": self._username, "password": self._password})
            if r.status_code >= 500:
                raise ServiceNowUnavailable(f"OAuth token endpoint returned {r.status_code}")
            if r.status_code != 200:
                raise ServiceNowError(f"OAuth token request failed ({r.status_code})")
            body = r.json()
            self._token = body["access_token"]
            self._token_expiry = time.time() + int(body.get("expires_in", 1800))
        return {"Authorization": f"Bearer {self._token}"}

    def _request(self, method: str, path: str, **kw) -> dict:
        auth = None if self._client_id else (self._username, self._password)
        try:
            r = self.http.request(method, path, headers=self._auth_headers(), auth=auth, **kw)
            if r.status_code == 401 and self._client_id:          # token expired early: refresh once
                self._token = None
                r = self.http.request(method, path, headers=self._auth_headers(), **kw)
        except (httpx.TimeoutException, httpx.TransportError) as e:
            raise ServiceNowUnavailable(f"{method} {path}: {type(e).__name__}") from e
        if r.status_code >= 500 or r.status_code == 429:
            raise ServiceNowUnavailable(f"{method} {path}: HTTP {r.status_code}")
        if r.status_code >= 400:
            detail = ""
            try:
                err = r.json().get("error", {})
                detail = f" ({err.get('message', '')}: {err.get('detail', '')})"[:300]
            except ValueError:
                pass
            raise ServiceNowError(f"{method} {path}: HTTP {r.status_code}{detail}")
        return r.json() if r.content else {}

    @retry(retry=retry_if_exception_type(ServiceNowUnavailable), stop=stop_after_attempt(3),
           wait=wait_exponential(multiplier=0.5, max=4), reraise=True)
    def _get(self, path: str, params: dict[str, Any]) -> dict:
        return self._request("GET", path, params=params)

    def _table(self, table: str, query: str, fields: str | None = None, limit: int = 100) -> list[dict]:
        params = {"sysparm_query": query, "sysparm_display_value": "all", "sysparm_limit": limit,
                  "sysparm_exclude_reference_link": "true"}
        if fields:
            params["sysparm_fields"] = fields
        return self._get(f"/api/now/table/{table}", params).get("result", [])

    # ---- Users -------------------------------------------------------------------------------
    def get_user(self, sys_id: str) -> User | None:
        rows = self._table("sys_user", build_query(("sys_id", "=", validate_sys_id(sys_id))), USER_FIELDS, 1)
        return mapping.to_user(rows[0]) if rows else None

    def get_user_by_email(self, email: str) -> User | None:
        rows = self._table("sys_user", build_query(("email", "=", validate_email(email))), USER_FIELDS, 1)
        return mapping.to_user(rows[0]) if rows else None

    def get_user_by_key(self, key: str) -> User | None:
        """Demo login only (U01...). Real deployments map the SSO identity's email instead."""
        if not KEY_RE.fullmatch(key or ""):
            return None
        rows = self._table("sys_user", build_query(("u_key", "=", key)), USER_FIELDS, 1)
        return mapping.to_user(rows[0]) if rows else None

    def list_demo_users(self) -> list[User]:
        rows = self._table("sys_user", build_query(("u_synthetic", "=", "true"), ("active", "=", "true")),
                           USER_FIELDS, 100)
        return sorted((mapping.to_user(r) for r in rows), key=lambda u: u.key)

    # ---- Catalog ------------------------------------------------------------------------------
    def list_catalog_items(self) -> list[CatalogItem]:
        if self._catalog_cache and time.time() - self._catalog_cache[0] < 300:     # 5-minute cache
            return self._catalog_cache[1]
        items = []
        for r in self._table("sc_cat_item", build_query(("active", "=", "true"), ("u_synthetic", "=", "true"))):
            r = dict(r)
            r["variables"] = [v.model_dump() for v in self._variables(mapping.val(r["sys_id"]))]
            items.append(mapping.to_item(r))
        # The chat keeps the item key in its state: an empty or repeated key would silently swap items
        keys = [i.key for i in items]
        if not all(keys) or len(set(keys)) != len(keys):
            raise ServiceNowError("Catalog items need a unique u_key (run scripts/pdi_seed.py): "
                                  + ", ".join(f"{i.name}={i.key or '<empty>'}" for i in items))
        self._catalog_cache = (time.time(), items)
        return items

    def _variables(self, item_sys_id: str) -> list[Variable]:
        """Questions + choices of a catalog item via the Service Catalog API (the API meant for apps
        that order items): one call per item, no direct queries on item_option_new / question_choice,
        which are locked down for non-catalog roles. Falls back to the Table API if needed."""
        validate_sys_id(item_sys_id)
        try:
            res = self._get(f"/api/sn_sc/servicecatalog/items/{item_sys_id}", {}).get("result", {})
            raw = res.get("variables") or []
            if raw:
                return [self._sc_variable(v) for v in raw if v.get("name")]
        except ServiceNowError as e:
            log.warning("Service Catalog API variables failed for %s (%s); trying Table API", item_sys_id, e)
        return self._variables_table(item_sys_id)

    @staticmethod
    def _sc_variable(v: dict) -> Variable:
        name = str(v.get("name"))
        choices = [str(c.get("label") or c.get("value")) for c in (v.get("choices") or [])
                   if (c.get("label") or c.get("value")) and str(c.get("value", "")) != ""]
        return Variable(name=name, question=str(v.get("label") or v.get("question_text") or name),
                        type="choice" if choices else "string", choices=choices,
                        mandatory=str(v.get("mandatory")).lower() == "true", system=name.startswith("ai_"))

    def _variables_table(self, item_sys_id: str) -> list[Variable]:
        rows = self._table("item_option_new", build_query(("cat_item", "=", validate_sys_id(item_sys_id)),
                                                          ("active", "=", "true")) + "^ORDERBYorder",
                           "sys_id,name,question_text,type,mandatory", 50)
        out = []
        for v in rows:
            name, vtype = mapping.val(v["name"]), mapping.val(v["type"])
            choices = []
            if vtype in CHOICE_TYPES:
                choices = [mapping.val(c["text"]) for c in self._table(
                    "question_choice", build_query(("question", "=", mapping.val(v["sys_id"]))) + "^ORDERBYorder",
                    "text,value", 20)]
            out.append(Variable(name=name, question=mapping.disp(v["question_text"]),
                                type="choice" if choices else "string", choices=choices,
                                mandatory=mapping.val(v["mandatory"]) == "true", system=name.startswith("ai_")))
        return out

    AI_VARIABLES = ("ai_eligibility", "ai_confidence", "ai_policy_ref", "ai_decision_id")

    def _variable_names(self) -> list[str]:
        return sorted({v.name for i in self.list_catalog_items() for v in i.variables} | set(self.AI_VARIABLES))

    # ---- Requests -----------------------------------------------------------------------------
    def _ritm_fields(self) -> str:
        return RITM_FIELDS + "," + ",".join(f"variables.{n}" for n in self._variable_names())

    @staticmethod
    def _with_variables(r: dict) -> dict:
        r = dict(r)
        r["variables"] = {k.split(".", 1)[1]: mapping.val(v) for k, v in r.items() if k.startswith("variables.")}
        return r

    def list_ritms_for_user(self, user_sys_id: str) -> list[Ritm]:
        q = build_query(("requested_for", "=", validate_sys_id(user_sys_id))) + "^ORDERBYDESCopened_at"
        return [mapping.to_ritm(self._with_variables(r)) for r in self._table("sc_req_item", q, self._ritm_fields(), 100)]

    def get_approvals(self, ritm_sys_id: str) -> list[Approval]:
        q = build_query(("sysapproval", "=", validate_sys_id(ritm_sys_id)))
        return [mapping.to_approval(r) for r in self._table(
            "sysapproval_approver", q, "sys_id,sysapproval,approver,state,sys_created_on,sys_updated_on")]

    def get_tasks(self, ritm_sys_id: str) -> list[Task]:
        q = build_query(("request_item", "=", validate_sys_id(ritm_sys_id)))
        return [mapping.to_task(r) for r in self._table(
            "sc_task", q, "sys_id,number,request_item,assignment_group,assigned_to,state,sys_created_on")]

    def find_ritm_by_correlation_id(self, correlation_id: str) -> Ritm | None:
        rows = self._table("sc_req_item", build_query(("correlation_id", "=", validate_value(correlation_id))),
                           self._ritm_fields(), 1)
        return mapping.to_ritm(self._with_variables(rows[0])) if rows else None

    def order_now(self, item_sys_id: str, requested_for: str, variables: dict[str, str],
                  correlation_id: str) -> Ritm:
        validate_sys_id(item_sys_id)
        validate_sys_id(requested_for)
        validate_value(correlation_id)
        res = self._request("POST", f"/api/sn_sc/servicecatalog/items/{item_sys_id}/order_now", json={
            "sysparm_quantity": "1", "sysparm_requested_for": requested_for, "variables": variables,
        }).get("result", {})
        request_id = res.get("sys_id") or res.get("request_id")
        if not request_id:
            raise ServiceNowError("order_now returned no request id")
        # The RITM is created by the catalog engine; find it and stamp our correlation id on it.
        ritm = None
        for _ in range(5):
            rows = self._table("sc_req_item", build_query(("request", "=", validate_sys_id(request_id))),
                               "sys_id", 1)
            if rows:
                ritm = rows[0]
                break
            time.sleep(0.5)
        if ritm is None:
            raise ServiceNowUnavailable("RITM not visible yet after order_now")
        ritm_id = mapping.val(ritm["sys_id"])
        self._request("PATCH", f"/api/now/table/sc_req_item/{validate_sys_id(ritm_id)}",
                      json={"correlation_id": correlation_id})
        found = self.find_ritm_by_correlation_id(correlation_id)
        if found is None:
            raise ServiceNowUnavailable("RITM created but not readable yet")
        return found

    def add_work_note(self, ritm_sys_id: str, note: str) -> None:
        self._request("PATCH", f"/api/now/table/sc_req_item/{validate_sys_id(ritm_sys_id)}",
                      json={"work_notes": note})
