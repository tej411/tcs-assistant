"""Shared singletons + FastAPI dependencies (auth, adapters)."""
from __future__ import annotations

from functools import lru_cache

from fastapi import Depends, Header, HTTPException

from app.config import settings
from app.domain import User
from app.servicenow.mock import MockServiceNow


@lru_cache
def get_servicenow() -> MockServiceNow:
    if settings.servicenow_mode != "mock":
        raise NotImplementedError("Real ServiceNow adapter: build app/servicenow/real.py (needs the PDI)")
    return MockServiceNow(settings.data_dir)


def current_user(x_demo_user: str = Header(..., description="Demo login, e.g. U01"),
                 sn: MockServiceNow = Depends(get_servicenow)) -> User:
    """DEMO auth: the frontend's login screen picks a synthetic user and sends its key in a header.
    Identity ALWAYS comes from here (R4), never from chat text. Replace with OAuth/JWT for production."""
    user = sn.get_user_by_key(x_demo_user)
    if user is None:
        raise HTTPException(status_code=401, detail="Unknown user")
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Admin role required")   # T19
    return user
