"""Fixes from the second audit (docs/AUDIT-2026-12-05.md, private): S1, S3, S4,
S5, P1, P4. S7 (the __Host- cookie) is covered in test_auth.py."""

import re
import threading
from datetime import timedelta

from conftest import make_guest, register
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import admin, security
from app.db import SessionLocal
from app.main import app
from app.models.session import Session
from app.models.user import User
from app.security import hash_session_token
from app.session_middleware import ANONYMOUS_SESSION_TTL, GUEST_RETENTION_DAYS
from app.templates_config import STATIC_DIR
from app.timeutil import utcnow


def _together(n: int, work) -> list:
    """Run work(i) in n threads released at the same moment."""
    barrier = threading.Barrier(n)
    results = [None] * n

    def run(i):
        barrier.wait()
        results[i] = work(i)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


# --- S1: rate limits hold under concurrent requests ---------------------------


def test_try_acquire_is_atomic():
    limiter = security.RateLimiter(max_events=5, window_seconds=60)
    results = _together(50, lambda i: limiter.try_acquire("k"))
    assert sum(results) == 5


def test_acquire_all_releases_when_one_limiter_refuses():
    a = security.RateLimiter(max_events=5, window_seconds=60)
    b = security.RateLimiter(max_events=1, window_seconds=60)
    assert security.acquire_all((a, "x"), (b, "y"))
    assert not security.acquire_all((a, "x"), (b, "y"))  # b is full...
    assert len(a._events["x"]) == 1  # ...so a's second slot was given back


def test_concurrent_wrong_passwords_are_limited():
    """The reproduction from the audit: a burst of wrong-password logins used
    to pass the check all at once (30 x 401, 0 x 429)."""
    with make_guest() as c:
        register(c, "victim@example.com", "correct horse")

    def attempt(i):
        client = TestClient(app)  # one client per thread; no lifespan needed
        r = client.post("/login", data={"email": "victim@example.com", "password": f"wrong-{i}"})
        return r.status_code

    statuses = _together(15, attempt)
    assert statuses.count(401) == 5
    assert statuses.count(429) == 10


def test_successful_logins_do_not_use_up_the_ip_limit(monkeypatch):
    monkeypatch.setattr(security, "login_failures_by_ip", security.RateLimiter(max_events=2, window_seconds=900))
    with make_guest() as c:
        register(c, "hero@example.com", "correct horse")
    client = TestClient(app)
    for _ in range(3):
        r = client.post(
            "/login", data={"email": "hero@example.com", "password": "correct horse"}, follow_redirects=False
        )
        assert r.status_code == 303


def test_password_change_counts_only_wrong_current_passwords(monkeypatch):
    monkeypatch.setattr(security, "password_change_failures", security.RateLimiter(max_events=1, window_seconds=900))
    with make_guest() as c:
        register(c, "hero@example.com", "correct horse")
        mismatch = {"current_password": "correct horse", "new_password": "new password 1", "confirm_password": "nope"}
        assert c.post("/settings/change-password", data=mismatch).status_code == 400
        ok = {
            "current_password": "correct horse",
            "new_password": "new password 1",
            "confirm_password": "new password 1",
        }
        assert c.post("/settings/change-password", data=ok).status_code == 200


def test_user_cap_holds_under_concurrent_guest_creation(monkeypatch):
    monkeypatch.setattr(security, "MAX_USERS", 3)

    def attempt(i):
        return TestClient(app).post("/welcome/guest", follow_redirects=False).status_code

    statuses = _together(8, attempt)
    assert statuses.count(303) == 3
    assert statuses.count(503) == 5
    with SessionLocal() as db:
        assert db.scalar(select(func.count(User.id))) == 3


# --- S4: "Add credentials" can't be used to probe registered emails fast -------


def test_add_credentials_email_checks_are_limited():
    with make_guest() as owner:
        register(owner, "taken@example.com", "correct horse")
    with make_guest() as prober:
        # Shape errors reveal nothing and don't count.
        for _ in range(10):
            bad = {"email": "not-an-email", "password": "correct horse", "confirm_password": "correct horse"}
            assert prober.post("/settings/add-credentials", data=bad).status_code == 400
        probe = {"email": "taken@example.com", "password": "correct horse", "confirm_password": "correct horse"}
        for _ in range(5):
            r = prober.post("/settings/add-credentials", data=probe)
            assert r.status_code == 400 and "already in use" in r.text
        r = prober.post("/settings/add-credentials", data=probe)
        assert r.status_code == 429 and "already in use" not in r.text


# --- S5 / P1 / P4: cache policy and versioned static files ---------------------


def test_pages_and_errors_are_not_stored(guest):
    assert guest.get("/").headers["cache-control"] == "no-store"
    assert guest.get("/settings").headers["cache-control"] == "no-store"
    assert guest.get("/no-such-page").headers["cache-control"] == "no-store"
    assert guest.get("/welcome", follow_redirects=False).headers["cache-control"] == "no-store"


def test_static_files_are_versioned_and_cached(client):
    page = client.get("/welcome").text
    urls = re.findall(r'(?:href|src)="(/static/[^"]+)"', page)
    versioned = [u for u in urls if "?v=" in u]
    assert {u.split("?")[0] for u in versioned} >= {"/static/style.css", "/static/app.js", "/static/htmx.min.js"}
    for url in versioned:
        r = client.get(url)
        assert r.status_code == 200
        assert r.headers["cache-control"] == "public, max-age=31536000, immutable"
    # The manifest stays unversioned and is revalidated.
    assert client.get("/static/manifest.json").headers["cache-control"] == "no-cache"
    # A missing file is never cached for a year.
    assert client.get("/static/missing.js?v=abc").headers["cache-control"] == "no-store"


def test_version_changes_with_file_content(tmp_path, monkeypatch):
    from app import templates_config

    monkeypatch.setattr(templates_config, "STATIC_DIR", tmp_path)
    (tmp_path / "x.css").write_text("a")
    first = templates_config.static_url("x.css")
    (tmp_path / "x.css").write_text("b")
    assert templates_config.static_url("x.css") != first
    assert first.startswith("/static/x.css?v=")


def test_htmx_does_not_block_rendering_but_app_js_does(client):
    page = client.get("/welcome").text
    assert re.search(r'<script defer src="/static/htmx\.min\.js\?v=', page)
    assert re.search(r'<script src="/static/app\.js\?v=', page)  # applies the theme before paint
    assert (STATIC_DIR / "htmx.min.js").is_file()


# --- S3: inactive Guests are purged; testers are told how to keep progress ----


def _age_sessions(user_id: str, idle: timedelta):
    """Pretend the user's last visit was `idle` ago."""
    with SessionLocal() as db:
        for s in db.scalars(select(Session).where(Session.user_id == user_id)):
            s.expires_at = utcnow() + ANONYMOUS_SESSION_TTL - idle
        db.commit()


def _user_id(client) -> str:
    with SessionLocal() as db:
        return db.get(Session, hash_session_token(client.cookies.get("dq_session"))).user_id


def test_admin_purge_removes_inactive_guests_only(capsys):
    with make_guest() as idle, make_guest() as active, make_guest() as registered:
        register(registered)
        idle_id, active_id, registered_id = _user_id(idle), _user_id(active), _user_id(registered)
        _age_sessions(idle_id, timedelta(days=GUEST_RETENTION_DAYS, hours=1))
        _age_sessions(active_id, timedelta(days=GUEST_RETENTION_DAYS - 1))
        with SessionLocal() as db:  # a registered user whose sessions all expired
            db.query(Session).filter(Session.user_id == registered_id).update({"expires_at": utcnow()})
            db.commit()

        assert admin.main(["purge"]) == 0
        assert "Purged 2 expired sessions and 1 guests" in capsys.readouterr().out
        with SessionLocal() as db:
            assert db.get(User, idle_id) is None
            assert db.get(User, active_id) is not None
            assert db.get(User, registered_id) is not None


def test_guest_sessions_last_the_retention_period(client):
    r = client.post("/welcome/guest", follow_redirects=False)
    (cookie,) = [h for h in r.headers.get_list("set-cookie") if h.startswith("dq_session=")]
    assert f"Max-Age={GUEST_RETENTION_DAYS * 86400}" in cookie


def test_overlong_old_session_is_shortened_on_visit(guest):
    """Guests created when the lifetime was 365 days fall under the new one."""
    token_hash = hash_session_token(guest.cookies.get("dq_session"))
    with SessionLocal() as db:
        db.get(Session, token_hash).expires_at = utcnow() + timedelta(days=365)
        db.commit()
    guest.get("/")
    with SessionLocal() as db:
        assert db.get(Session, token_hash).expires_at <= utcnow() + ANONYMOUS_SESSION_TTL


def test_guests_are_told_to_add_credentials_before_installing(client):
    assert "home screen" in client.get("/welcome").text
    assert f"after {GUEST_RETENTION_DAYS} days without a visit" in client.get("/privacy").text
    client.post("/welcome/guest")
    home = client.get("/").text
    assert "home screen" in home and f"after {GUEST_RETENTION_DAYS} days" in home
