"""Sessions, login/logout, credentials. Audit findings A1-A13."""

from datetime import timedelta

import pytest
from conftest import PASSWORD, make_client, make_player, sign_up

from app.db import SessionLocal
from app.models.session import Session
from app.models.user import User
from app.security import hash_session_token
from app.session_middleware import REFRESH_INTERVAL, SESSION_TTL, purge_expired_sessions
from app.timeutil import utcnow


def _session_cookies(response, name="dq_session"):
    return [h for h in response.headers.get_list("set-cookie") if h.startswith(name + "=")]


def _login(client, email="hero@example.com", password=PASSWORD):
    return client.post("/login", data={"email": email, "password": password}, follow_redirects=False)


def test_anonymous_visitor_is_sent_to_welcome(client):
    r = client.get("/quest", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/welcome"


def test_htmx_request_without_session_gets_full_page_redirect(client):
    r = client.patch("/tasks/x", headers={"HX-Request": "true"}, follow_redirects=False)
    assert r.headers.get("hx-redirect") == "/welcome"


@pytest.mark.parametrize("path", ["/welcome/guest", "/settings/add-credentials"])
def test_guest_routes_are_gone(player, path):
    """Guests were abandoned on 2026-12-20: no way to create an account
    without an invite, nor to replace an account's credentials (A4)."""
    data = {"email": "thief@example.com", "password": "x" * 8, "confirm_password": "x" * 8}
    assert player.post(path, data=data, follow_redirects=False).status_code == 404


def test_session_cookie_flags_over_http(client):
    make_player("flags@example.com").__exit__(None, None, None)  # an account made elsewhere
    (cookie,) = _session_cookies(_login(client, "flags@example.com"))
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Secure" not in cookie


def test_cookie_is_secure_over_https(player):
    """S7: over HTTPS the cookie uses the __Host- prefix (Secure, Path=/, no
    Domain), so a sibling subdomain can't plant or overwrite it."""
    with make_client(base_url="https://testserver") as c:
        r = _login(c)
        assert _session_cookies(r) == []
        (cookie,) = _session_cookies(r, "__Host-dq_session")
        assert "Secure" in cookie and "Path=/" in cookie and "Domain" not in cookie
        assert "strict-transport-security" in r.headers
        # The prefixed cookie is the one that's read back.
        assert c.get("/", follow_redirects=False).status_code == 200
        # A plain dq_session cookie (e.g. tossed by a subdomain) is ignored.
        token = c.cookies.get("__Host-dq_session")
        c.cookies.clear()
        c.cookies.set("dq_session", token)
        assert c.get("/", follow_redirects=False).status_code == 303


def test_only_token_hash_is_stored(player):
    token = player.cookies.get("dq_session")
    with SessionLocal() as db:
        assert db.get(Session, token) is None
        assert db.get(Session, hash_session_token(token)) is not None


def test_login_while_signed_in_switches_account():
    """A1: the old session cookie used to be re-set after login, silently undoing it."""
    make_player("owner@example.com").__exit__(None, None, None)
    other = make_player()
    old_token = other.cookies.get("dq_session")
    r = _login(other, "owner@example.com")
    assert r.status_code == 303
    assert len(_session_cookies(r)) == 1
    assert other.cookies.get("dq_session") != old_token
    assert "Logged in as owner@example.com" in other.get("/").text
    with SessionLocal() as db:  # the replaced session is gone
        assert db.get(Session, hash_session_token(old_token)) is None


def test_logout_revokes_session(player):
    token = player.cookies.get("dq_session")
    r = player.post("/logout", follow_redirects=False)
    assert r.headers["location"] == "/welcome"
    (cookie,) = _session_cookies(r)
    assert "Max-Age=0" in cookie or 'dq_session=""' in cookie
    c = make_client()
    c.cookies.set("dq_session", token)
    assert c.get("/", follow_redirects=False).status_code == 303


def test_signing_up_gives_a_30_day_session(client):
    sign_up(client)
    token = client.cookies.get("dq_session")
    with SessionLocal() as db:
        expires = db.get(Session, hash_session_token(token)).expires_at
        assert utcnow() + timedelta(days=29) < expires < utcnow() + timedelta(days=31)


def test_session_expiry_slides_in_db(player):
    """A5: expires_at is renewed (throttled) and the cookie re-sent."""
    token_hash = hash_session_token(player.cookies.get("dq_session"))
    with SessionLocal() as db:
        s = db.get(Session, token_hash)
        s.expires_at = utcnow() + timedelta(days=10)
        db.commit()
    r = player.get("/")
    assert len(_session_cookies(r)) == 1
    with SessionLocal() as db:
        assert db.get(Session, token_hash).expires_at > utcnow() + SESSION_TTL - REFRESH_INTERVAL
    assert _session_cookies(player.get("/")) == []  # no write/cookie on every request


def test_expired_session_redirects(player):
    with SessionLocal() as db:
        s = db.get(Session, hash_session_token(player.cookies.get("dq_session")))
        s.expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    assert player.get("/", follow_redirects=False).status_code == 303


def test_overlong_password_is_a_clean_error_not_a_crash(client):
    """A2: bcrypt>=5 raises on >72 bytes."""
    pw = "a" * 80
    form = {"email": "a@b.co", "password": pw, "confirm_password": pw, "invite_code": "x"}
    r = client.post("/signup", data=form)
    assert r.status_code == 400 and "72 bytes" in r.text
    sign_up(client, "a@b.co")
    assert make_client().post("/login", data={"email": "a@b.co", "password": pw}).status_code == 401


def test_email_is_normalized(client):
    sign_up(client, "  Hero@Example.COM ")
    with SessionLocal() as db:
        assert db.query(User).filter(User.email == "hero@example.com").count() == 1
    assert _login(make_client(), "HERO@example.com").status_code == 303


def test_change_password_requires_current_and_revokes_other_sessions(player):
    other_device = make_client()
    _login(other_device)

    r = player.post(
        "/settings/change-password",
        data={"current_password": "wrong pass", "new_password": "n" * 10, "confirm_password": "n" * 10},
    )
    assert r.status_code == 400

    r = player.post(
        "/settings/change-password",
        data={"current_password": PASSWORD, "new_password": "n" * 10, "confirm_password": "n" * 10},
    )
    assert r.status_code == 200
    assert player.get("/", follow_redirects=False).status_code == 200
    assert other_device.get("/", follow_redirects=False).status_code == 303
    assert _login(make_client(), password="n" * 10).status_code == 303


def test_logout_other_devices(player):
    other_device = make_client()
    _login(other_device)
    player.post("/settings/logout-others")
    assert other_device.get("/", follow_redirects=False).status_code == 303
    assert player.get("/", follow_redirects=False).status_code == 200


def test_login_is_rate_limited_per_email(player):
    """A3"""
    attacker = make_client()
    for _ in range(5):
        assert _login(attacker, password="wrong pass").status_code == 401
    assert _login(attacker).status_code == 429


def test_signed_in_player_skips_login_and_welcome(player):
    for path in ("/login", "/welcome", "/signup"):
        r = player.get(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/"


def test_purge_deletes_expired_sessions_never_accounts(player):
    with SessionLocal() as db:
        db.query(Session).update({"expires_at": utcnow() - timedelta(seconds=1)})
        db.commit()
    assert purge_expired_sessions() == 1
    with SessionLocal() as db:
        assert db.query(Session).count() == 0
        assert [u.email for u in db.query(User).all()] == ["hero@example.com"]
