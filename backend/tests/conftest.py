import hashlib
import re
from datetime import datetime, timezone

import numpy as np
import pytest

from app.config import REPO_ROOT
from app.services.policy_rules import load_rules
from app.services.rag import PolicyIndex, load_policies
from app.servicenow.mock import MockServiceNow

DATA = REPO_ROOT / "data"


class HashEmbedder:
    """Tiny deterministic bag-of-words embedder: tests never need the real model."""
    model_name = "hash-embedder"

    def embed(self, texts):
        out = np.zeros((len(texts), 512), dtype=np.float32)
        for i, t in enumerate(texts):
            for w in re.findall(r"[a-z0-9]+", t.lower()):
                out[i, int(hashlib.sha256(w.encode()).hexdigest(), 16) % 512] += 1
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(norms == 0, 1, norms)

    def count_tokens(self, texts):
        return sum(len(t.split()) for t in texts)


@pytest.fixture
def sn():
    return MockServiceNow(DATA)


@pytest.fixture
def now():
    return datetime.now(timezone.utc)


@pytest.fixture(scope="session")
def index():
    return PolicyIndex(load_policies(DATA / "policies"), HashEmbedder())


@pytest.fixture
def user(sn):
    return lambda key: sn.get_user_by_key(key)


@pytest.fixture
def item(sn):
    items = {i.key: i for i in sn.list_catalog_items()}
    return lambda key: items[key]


@pytest.fixture(scope="session")
def rules():
    return load_rules(DATA / "policies" / "rules.json", load_policies(DATA / "policies"))


@pytest.fixture
def client(tmp_path, monkeypatch, index, rules):
    """TestClient with: temp SQLite DB (seeded), fresh mock ServiceNow, DemoLLM, hash embedder,
    rate limiting off. Returns (client, sn)."""
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app import db
    from app.deps import get_chat_deps, get_servicenow
    from app.main import app, limiter
    from app.services.chat import SESSIONS, ChatDeps
    from app.services.llm import DemoLLM
    from app.services.usage import PriceTable, UsageLogger

    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(engine, expire_on_commit=False))
    db.init_db()

    sn = MockServiceNow(DATA)
    usage = UsageLogger(PriceTable.from_json(DATA / "usage" / "price_table.json"), db.usage_sink)
    deps = ChatDeps(sn=sn, llm=DemoLLM(usage), index=index, rules=rules)
    app.dependency_overrides[get_servicenow] = lambda: sn
    app.dependency_overrides[get_chat_deps] = lambda: deps
    limiter.enabled = False
    SESSIONS.clear()
    yield TestClient(app), sn, deps
    app.dependency_overrides.clear()
    limiter.enabled = True
    SESSIONS.clear()
