"""Central, safe builder for ServiceNow encoded queries (sysparm_query).

Every value that ends up in a ServiceNow query MUST go through this module.
ServiceNow encoded queries use '^' as the separator ('^OR', '^NQ' start new
conditions), so a value containing '^' could change the meaning of the query
(T9: 'test@x.com^ORactive=true' would return every active user).
"""
from __future__ import annotations

import re

SYS_ID_RE = re.compile(r"^[0-9a-f]{32}$")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
FIELD_RE = re.compile(r"^[a-z_][a-z0-9_.]*$")
NUMBER_RE = re.compile(r"^(REQ|RITM|SCTASK)\d{7}$")
ALLOWED_OPERATORS = {"=", "!=", "IN", ">=", "<="}
MAX_VALUE_LEN = 200


class InvalidQueryValue(ValueError):
    """Raised before any ServiceNow call is made."""


def _reject_control_chars(value: str) -> None:
    if "^" in value:
        raise InvalidQueryValue("Value contains '^' (possible query injection)")
    if any(ch in value for ch in "\r\n\t\x00"):
        raise InvalidQueryValue("Value contains control characters")
    if len(value) > MAX_VALUE_LEN:
        raise InvalidQueryValue("Value too long")


def validate_sys_id(value: str) -> str:
    if not isinstance(value, str) or not SYS_ID_RE.fullmatch(value):
        raise InvalidQueryValue("Invalid sys_id (expected 32 lowercase hex characters)")
    return value


def validate_email(value: str) -> str:
    if not isinstance(value, str):
        raise InvalidQueryValue("Invalid email")
    _reject_control_chars(value)
    if not EMAIL_RE.fullmatch(value):
        raise InvalidQueryValue("Invalid email format")
    return value


def validate_number(value: str) -> str:
    value = value.strip().upper()
    if not NUMBER_RE.fullmatch(value):
        raise InvalidQueryValue("Invalid record number")
    return value


def validate_value(value: str) -> str:
    if not isinstance(value, str):
        raise InvalidQueryValue("Value must be a string")
    _reject_control_chars(value)
    return value


def build_query(*conditions: tuple[str, str, str]) -> str:
    """build_query(("requested_for", "=", sys_id), ("active", "=", "true"))
    -> 'requested_for=<sys_id>^active=true'
    """
    parts = []
    for field, op, value in conditions:
        if not FIELD_RE.fullmatch(field):
            raise InvalidQueryValue(f"Invalid field name: {field!r}")
        if op not in ALLOWED_OPERATORS:
            raise InvalidQueryValue(f"Operator not allowed: {op!r}")
        parts.append(f"{field}{op}{validate_value(value)}")
    return "^".join(parts)
