from sqlalchemy import func, select

from app import db


def test_seed_and_idempotency(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    engine = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(engine, expire_on_commit=False))
    db.init_db()
    with db.SessionLocal() as s:
        assert s.scalar(select(func.count()).select_from(db.UsageLog)) == 500
        assert s.scalar(select(func.count()).select_from(db.AlertRule)) == 3
    store = db.SqlIdempotencyStore()
    assert store.reserve("k", "c1") == "c1"
    assert store.reserve("k", "c2") == "c1"          # second click gets the first correlation id
