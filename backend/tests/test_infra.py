"""Migrations, time helpers, password helpers."""

import sqlite3

import pytest
from starlette.requests import Request

from app import security
from app.timeutil import user_timezone


def _request_with_cookie(value):
    headers = [(b"cookie", f"dq_tz={value}".encode())] if value is not None else []
    return Request({"type": "http", "headers": headers})


@pytest.mark.parametrize(
    "cookie, expected",
    [
        ("Europe/Rome", "Europe/Rome"),
        (None, "UTC"),
        ("Not/AZone", "UTC"),
        ("../../etc/passwd", "UTC"),
        ("x" * 100, "UTC"),
    ],
)
def test_user_timezone(cookie, expected):
    assert str(user_timezone(_request_with_cookie(cookie))) == expected


def test_password_rules():
    assert security.password_problem("short") is not None
    assert security.password_problem("long enough") is None
    assert security.password_problem("é" * 40) is not None  # 80 bytes
    h = security.hash_password("long enough")
    assert security.verify_password("long enough", h)
    assert not security.verify_password("wrong", h)
    assert not security.verify_password("x" * 100, h)
    assert not security.verify_password("anything", None)


def test_legacy_database_is_refused(tmp_path, monkeypatch):
    from sqlalchemy import create_engine

    from app import migrate

    path = tmp_path / "legacy.db"
    sqlite3.connect(path).execute("CREATE TABLE users (id TEXT)").connection.commit()
    monkeypatch.setattr(migrate, "engine", create_engine(f"sqlite:///{path}"))
    with pytest.raises(migrate.LegacyDatabaseError):
        migrate.upgrade_to_head()


def test_migrations_match_models():
    """Fails if a model changed without a new Alembic revision."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from fastapi.testclient import TestClient

    from app.db import Base, engine
    from app.main import app

    with TestClient(app):  # runs migrations
        pass
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def test_rate_limiter_memory_is_bounded(monkeypatch):
    limiter = security.RateLimiter(max_events=5, window_seconds=60)
    monkeypatch.setattr(security.RateLimiter, "MAX_TRACKED_KEYS", 100)
    clock = [0.0]
    monkeypatch.setattr(security.time, "monotonic", lambda: clock[0])
    for i in range(100):
        limiter.hit(f"spray-{i}")
    clock[0] = 120.0  # all of those have expired
    limiter.hit("fresh")
    assert len(limiter._events) == 1
