"""Shared singletons + FastAPI dependencies (auth, adapters, LLM, RAG)."""
from __future__ import annotations

from functools import lru_cache

from fastapi import Depends, Header, HTTPException

from app.config import settings
from app.db import usage_sink
from app.domain import User
from app.services.chat import ChatDeps
from app.services.llm import DemoLLM, OpenAICompatLLM
from app.services.policy_rules import PolicyRule, load_rules
from app.services.rag import PolicyIndex, SentenceTransformerEmbedder, load_policies
from app.services.usage import PriceTable, UsageLogger
from app.servicenow.base import ServiceNowAdapter
from app.servicenow.mock import MockServiceNow


@lru_cache
def get_servicenow() -> ServiceNowAdapter:
    if settings.servicenow_mode == "real":
        from app.servicenow.real import RealServiceNow
        return RealServiceNow.from_settings(settings)
    return MockServiceNow(settings.data_dir)


@lru_cache
def get_usage_logger() -> UsageLogger:
    return UsageLogger(PriceTable.from_json(settings.data_dir / "usage" / "price_table.json"), usage_sink)


@lru_cache
def get_llm():
    if settings.llm_model == "fake":            # LLM_MODEL=fake in .env: click through without Ollama
        return DemoLLM(get_usage_logger())
    return OpenAICompatLLM(settings.llm_base_url, settings.llm_api_key, settings.llm_model,
                           settings.llm_timeout_s, get_usage_logger())


@lru_cache
def _chunks():
    return load_policies(settings.data_dir / "policies")


@lru_cache
def get_index() -> PolicyIndex:
    return PolicyIndex(_chunks(), SentenceTransformerEmbedder(settings.embedding_model), get_usage_logger())


@lru_cache
def get_rules() -> list[PolicyRule]:
    return load_rules(settings.data_dir / "policies" / "rules.json", _chunks())


def get_chat_deps(sn: ServiceNowAdapter = Depends(get_servicenow)) -> ChatDeps:
    return ChatDeps(sn=sn, llm=get_llm(), index=get_index(), rules=get_rules(),
                    intent_threshold=settings.intent_confidence_threshold,
                    auto_threshold=settings.auto_approve_confidence)


def current_user(x_demo_user: str = Header(..., description="Demo login, e.g. U01", max_length=8),
                 sn: ServiceNowAdapter = Depends(get_servicenow)) -> User:
    """DEMO auth: the login screen picks a synthetic user and the frontend sends its key in a header.
    Identity ALWAYS comes from here (R4), never from chat text.
    Production: replace with OAuth/OIDC (e.g. Entra ID) and map the token's email to sys_user."""
    user = sn.get_user_by_key(x_demo_user) if hasattr(sn, "get_user_by_key") else None
    if user is None or not user.active:
        raise HTTPException(status_code=401, detail="Unknown or inactive user")
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Admin role required")   # T19
    return user
