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


# --- Database under load (PERF1) and in error messages (SEC1) ---------------


def test_burst_of_requests_does_not_freeze_the_app(player):
    """100 signed-in page loads at once. With the old shared pool of 15
    connections, requests held a connection while waiting for one of the 40
    worker threads, threads waited for a connection, and everything stalled
    until the 30 s pool timeout (report PERF1)."""
    import asyncio
    import time

    import httpx

    from app.main import app

    cookies = dict(player.cookies)

    async def burst():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver", cookies=cookies) as c:
            return await asyncio.wait_for(asyncio.gather(*(c.get("/quest") for _ in range(100))), timeout=20)

    started = time.monotonic()
    responses = asyncio.run(burst())
    assert [r.status_code for r in responses] == [200] * 100
    assert time.monotonic() - started < 15


def test_database_errors_do_not_contain_saved_values():
    """A failed statement must not carry what the player wrote: uvicorn logs
    the exception text, and that text used to include the parameters (SEC1)."""
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    from app.db import engine

    with pytest.raises(DBAPIError) as info, engine.connect() as conn:
        conn.execute(text("INSERT INTO no_such_table VALUES (:v)"), {"v": "MY SECRET JOURNAL LINE"})
    assert "MY SECRET JOURNAL LINE" not in str(info.value)
