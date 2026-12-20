"""Shared fixtures. DATABASE_URL must be set before anything imports app.db."""

import itertools
import logging
import os
import re
import tempfile
from datetime import date, timedelta

_DB_DIR = tempfile.mkdtemp(prefix="dq-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{_DB_DIR}/test.db"

# Tests only: cheap password hashes (bcrypt cost 4 instead of 12), so the many
# accounts the tests create don't take seconds each. Must run before the app
# is imported (security.py hashes a dummy password at import).
import bcrypt  # noqa: E402

_real_gensalt = bcrypt.gensalt
bcrypt.gensalt = lambda rounds=4, prefix=b"2b": _real_gensalt(4, prefix)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import security  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _schema():
    """Create the test database schema once, even for test modules that never
    start the app (its startup would otherwise do it)."""
    from app.migrate import upgrade_to_head

    upgrade_to_head()


@pytest.fixture(autouse=True)
def _isolate():
    """Each test starts with empty tables and fresh rate limits."""
    from app.db import Base, engine

    for limiter in security.ALL_LIMITERS:
        limiter.clear()
    yield
    with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())


class Clock:
    """Controls the user's 'today' for the dated pages."""

    def __init__(self):
        self.today = date(2026, 1, 1)

    def __call__(self, request):
        return self.today

    def advance(self, days: int = 1):
        self.today += timedelta(days=days)


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr("app.routes.main_quest.local_today", c)
    monkeypatch.setattr("app.routes.daily_quest.local_today", c)
    return c


def make_client(**kwargs) -> TestClient:
    return TestClient(app, **kwargs)


@pytest.fixture
def client():
    with make_client() as c:
        yield c


PASSWORD = "correct horse"
_emails = itertools.count(1)


def sign_up(client, email=None, password=PASSWORD):
    """Create an account through the real sign-up form, with a fresh invite
    code; the client ends up signed in. Returns (email, password). Gives the
    per-IP sign-up slot back: test setup isn't what that limit is about."""
    from app.db import SessionLocal
    from app.models.invite import Invite

    email = email or f"player{next(_emails)}@example.com"
    code = security.new_invite_code()
    with SessionLocal() as db:
        db.add(Invite(code_hash=security.hash_invite_code(code), note="test"))
        db.commit()
    form = {"email": email, "password": password, "confirm_password": password, "invite_code": code}
    r = client.post("/signup", data=form, follow_redirects=False)
    assert r.status_code == 303, r.text
    security.signups_by_ip.clear()
    return email, password


@pytest.fixture
def player(client):
    """A client signed in to a fresh account: hero@example.com / PASSWORD."""
    sign_up(client, "hero@example.com")
    return client


def make_player(email=None, **kwargs) -> TestClient:
    """Another signed-in client (entered; usable as a context manager)."""
    c = make_client(**kwargs)
    c.__enter__()
    sign_up(c, email)
    return c


def start_quest(client, **overrides):
    data = {"character_name": "Dunyar", "objective": "Save Minas Pang", "major_award": "Wyvern", "minor_award": "Wolf"}
    data.update(overrides)
    r = client.post("/quest/new", data=data, follow_redirects=False)
    assert r.status_code == 303, r.text


def quest_ids(client):
    """(daily_quest_id, [task ids]) of the current open day."""
    page = client.get("/quest").text
    dq = re.search(r"/daily-quests/([0-9a-f-]+)/close", page)
    tasks = list(dict.fromkeys(re.findall(r'hx-patch="/tasks/([0-9a-f-]+)"', page)))
    return (dq.group(1) if dq else None), tasks


def play_day(client, clock, completed: int = 10):
    """Check `completed` tasks, close the day, advance the clock. Returns the close response."""
    page = client.get("/quest").text
    dq_id = re.search(r'hx-patch="/daily-quests/([0-9a-f-]+)"', page).group(1)
    tasks = list(dict.fromkeys(re.findall(r'hx-patch="/tasks/([0-9a-f-]+)"', page)))
    for task_id in tasks[:completed]:
        assert client.patch(f"/tasks/{task_id}", data={"completed": "on", "text": "t"}).status_code == 204
    r = client.post(f"/daily-quests/{dq_id}/close")
    clock.advance()
    return r


def text_of(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


@pytest.fixture
def seclog(caplog):
    logger = logging.getLogger("dailyquest")
    logger.addHandler(caplog.handler)
    caplog.set_level(logging.INFO, logger="dailyquest")
    yield caplog
    logger.removeHandler(caplog.handler)
